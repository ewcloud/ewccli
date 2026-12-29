#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025, 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Tests for EWC commands common infra methods."""

from unittest.mock import MagicMock
from unittest.mock import patch
import tempfile
import subprocess
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from ewccli.backends.openstack.backend_ostack import OpenstackBackend
from ewccli.tests.ewccli_base_test import SecurityGroup
from ewccli.tests.ewccli_base_test import ServerInfo
from ewccli.enums import Federee
from ewccli.configuration import EWCCLIConfiguration as ewc_hub_config
from ewccli.commands.commons_infra import get_deployed_server_info
from ewccli.commands.commons_infra import resolve_image_and_flavor
from ewccli.commands.commons_infra import normalize_os_image
from ewccli.commands.commons_infra import pre_deploy_server_setup
from ewccli.commands.commons_infra import identify_server_reconfiguration
from ewccli.commands.commons_infra import deploy_server
from ewccli.commands.commons_infra import post_deploy_server_setup
from ewccli.commands.commons_infra import check_server_conflict_with_inputs


# --- Fake OpenstackBackend for testing -------------------------------------
class FakeImage:
    def __init__(self, name: str):
        self.name = name
        self.created_at = datetime.now(timezone.utc)


# --- Mock backend completely -------------------------------------------------
class FakeOpenstackBackend:
    def __init__(self, *args, **kwargs):
        pass  # skip real OpenStack connection

    def find_latest_image(self, conn, prefix: str, federee: str, region: str):
        """
        Fake backend implementation that simulates the real find_latest_image()
        but without calling OpenStack.
        """

        class FakeImage:
            def __init__(self, name):
                self.name = name
                self.created_at = "20250202020202"

        # -------------------------
        # CPU short names
        # -------------------------
        if prefix.startswith("Ubuntu-22.04"):
            return FakeImage("Ubuntu-22.04-20250202020202")

        if prefix.startswith("Ubuntu-24.04"):
            return FakeImage("Ubuntu-24.04-20250202020202")

        if prefix.startswith("Rocky-9"):
            return FakeImage("Rocky-9-20250202020202")

        if prefix.startswith("Rocky-8"):
            return FakeImage("Rocky-8-20250202020202")

        # -------------------------
        # GPU short names
        # -------------------------
        if prefix.startswith("Rocky-9-GGPU") or prefix.startswith("Rocky-9-GPU"):
            return FakeImage("Rocky-9.6-GPU-20250202020202")

        if prefix.startswith("Ubuntu-24.04-GPU"):
            return FakeImage("Ubuntu 24.04 NV_GRID_Open")

        # -------------------------
        # GPU long names (OpenStack)
        # -------------------------
        if prefix == "Ubuntu 24.04 NV_GRID_Open":
            return FakeImage("Ubuntu 24.04 NV_GRID_Open")

        if prefix == "Rocky-9.6-GPU":
            return FakeImage("Rocky-9.6-GPU-20250202020202")

        # -------------------------
        # No match
        # -------------------------
        return None


# --- Fixtures ---------------------------------------------------------------
@pytest.fixture
def backend():
    return FakeOpenstackBackend()


@pytest.fixture
def conn():
    return MagicMock()  # mock OpenStack connection


# ---------------------------------------------------------------------------
# PARAMETRIC MATRIX FOR ALL FEDEREE + REGION GPU DEFAULTS
# ---------------------------------------------------------------------------

GPU_DEFAULT_MATRIX = [
    # federee, region, short_gpu_name, os_gpu_name, default_gpu_flavour
    (
        "ECMWF",
        "CCI1",
        ewc_hub_config.EWC_CLI_GPU_IMAGES_SITE_MAP["ECMWF"]["CCI1"],
        ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["ECMWF"]["CCI1"],
        ewc_hub_config.DEFAULT_GPU_FLAVOURS_MAP["ECMWF"]["CCI1"],
    ),
    (
        "ECMWF",
        "CCI2",
        ewc_hub_config.EWC_CLI_GPU_IMAGES_SITE_MAP["ECMWF"]["CCI2"],
        ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["ECMWF"]["CCI2"],
        ewc_hub_config.DEFAULT_GPU_FLAVOURS_MAP["ECMWF"]["CCI2"],
    ),
    (
        "EUMETSAT",
        "ECIS-R1",
        ewc_hub_config.EWC_CLI_GPU_IMAGES_SITE_MAP["EUMETSAT"]["ECIS-R1"],
        ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["EUMETSAT"]["ECIS-R1"],
        ewc_hub_config.DEFAULT_GPU_FLAVOURS_MAP["EUMETSAT"]["ECIS-R1"],
    ),
    (
        "EUMETSAT",
        "ECIS-R2",
        ewc_hub_config.EWC_CLI_GPU_IMAGES_SITE_MAP["EUMETSAT"]["ECIS-R2"],
        ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["EUMETSAT"]["ECIS-R2"],
        ewc_hub_config.DEFAULT_GPU_FLAVOURS_MAP["EUMETSAT"]["ECIS-R2"],
    ),
]


@pytest.mark.parametrize(
    "federee, region, short_gpu, os_gpu, default_flavour", GPU_DEFAULT_MATRIX
)
def test_gpu_defaults_all_regions(
    conn, backend, federee, region, short_gpu, os_gpu, default_flavour
):
    with patch(
        "ewccli.commands.commons_infra.normalize_os_image", return_value=(os_gpu, True)
    ):
        code, msg, result = resolve_image_and_flavor(
            conn,
            backend,
            federee=federee,
            region=region,
            flavour_name=None,
            image_name=None,
            is_gpu=True,
        )


# ---------------------------------------------------------------------------
# PARAMETRIC MATRIX FOR ALL CPU DEFAULTS
# ---------------------------------------------------------------------------

CPU_DEFAULT_MATRIX = [
    ("ECMWF", "CCI1", ewc_hub_config.DEFAULT_CPU_FLAVOURS_MAP["ECMWF"]["CCI1"]),
    ("ECMWF", "CCI2", ewc_hub_config.DEFAULT_CPU_FLAVOURS_MAP["ECMWF"]["CCI2"]),
    (
        "EUMETSAT",
        "ECIS-R1",
        ewc_hub_config.DEFAULT_CPU_FLAVOURS_MAP["EUMETSAT"]["ECIS-R1"],
    ),
    (
        "EUMETSAT",
        "ECIS-R2",
        ewc_hub_config.DEFAULT_CPU_FLAVOURS_MAP["EUMETSAT"]["ECIS-R2"],
    ),
]


@pytest.mark.parametrize("federee, region, default_flavour", CPU_DEFAULT_MATRIX)
def test_cpu_defaults_all_regions(conn, backend, federee, region, default_flavour):
    with patch(
        "ewccli.commands.commons_infra.normalize_os_image",
        return_value=("Ubuntu-22.04", True),
    ):
        code, msg, result = resolve_image_and_flavor(
            conn,
            backend,
            federee=federee,
            region=region,
            flavour_name=None,
            image_name=None,
            is_gpu=False,
        )

    assert code == 0
    assert result["flavour_name"] == default_flavour


def test_resolve_eumetsat_gpu_defaults(conn, backend):
    code, msg, result = resolve_image_and_flavor(
        conn,
        backend,
        federee="EUMETSAT",
        region="ECIS-R1",
        is_gpu=True,
    )
    assert code == 0
    assert (
        result["normalized_image_name"]
        == ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["EUMETSAT"]["ECIS-R1"]
    )
    assert (
        result["flavour_name"]
        == ewc_hub_config.DEFAULT_GPU_FLAVOURS_MAP["EUMETSAT"]["ECIS-R1"]
    )


def test_resolve_ecmwf_gpu_defaults(conn, backend):
    code, msg, result = resolve_image_and_flavor(
        conn,
        backend,
        federee="ECMWF",
        region="CCI1",
        is_gpu=True,
    )
    assert code == 0
    assert (
        result["normalized_image_name"]
        == ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["ECMWF"]["CCI1"]
    )
    assert (
        result["flavour_name"]
        == ewc_hub_config.DEFAULT_GPU_FLAVOURS_MAP["ECMWF"]["CCI1"]
    )


def test_resolve_specific_image(conn, backend):
    code, msg, result = resolve_image_and_flavor(
        conn,
        backend,
        federee="EUMETSAT",
        region="ECIS-R1",
        flavour_name="6cpu-32gbmem-h200.1g.18gb",
        is_gpu=True,
    )
    print(msg)
    assert code == 0

    from ewccli.commands.commons_infra import normalize_os_image

    normalized, _ = normalize_os_image(
        image_name="Ubuntu 24.04 NV_GRID_Open",
        federee="EUMETSAT",
        region="ECIS-R1",
    )
    assert result["normalized_image_name"] == normalized
    assert result["flavour_name"] == "6cpu-32gbmem-h200.1g.18gb"


# ---------------------------------------------------------------------------
# GPU FLAVOUR MISMATCH FOR ALL REGIONS
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "federee, region",
    [
        (f, r)
        for f in ewc_hub_config.GPU_FLAVOURS_MAP
        for r in ewc_hub_config.GPU_FLAVOURS_MAP[f]
    ],
)
def test_gpu_flavour_mismatch_all_regions(conn, backend, federee, region):
    with patch(
        "ewccli.commands.commons_infra.normalize_os_image",
        return_value=(
            ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP[federee][region],
            True,
        ),
    ):
        code, msg, result = resolve_image_and_flavor(
            conn,
            backend,
            federee=federee,
            region=region,
            flavour_name=ewc_hub_config.DEFAULT_CPU_FLAVOURS_MAP.get(federee, {}).get(
                region, "cpu-flavour"
            ),
            image_name=None,
            is_gpu=True,
        )

    assert code == 1
    assert "Invalid flavour" in msg


# ---------------------------------------------------------------------------
# GPU IMAGE MISMATCH FOR ALL REGIONS
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "federee, region",
    [
        (f, r)
        for f in ewc_hub_config.GPU_FLAVOURS_MAP
        for r in ewc_hub_config.GPU_FLAVOURS_MAP[f]
    ],
)
def test_gpu_image_mismatch_all_regions(conn, backend, federee, region):
    with patch(
        "ewccli.commands.commons_infra.normalize_os_image",
        return_value=("Ubuntu-22.04", False),
    ):  # CPU image
        code, msg, result = resolve_image_and_flavor(
            conn,
            backend,
            federee=federee,
            region=region,
            flavour_name=ewc_hub_config.DEFAULT_GPU_FLAVOURS_MAP[federee][region],
            image_name="Ubuntu-22.04",
            is_gpu=True,
        )

    assert code == 1
    assert "Invalid image" in msg


# ---------------------------------------------------------------------------
# GPU IMAGE REQUIRES GPU FLAVOUR FOR ALL REGIONS
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "federee, region",
    [
        (f, r)
        for f in ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP
        for r in ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP[f]
    ],
)
def test_gpu_image_requires_gpu_flavour_all_regions(conn, backend, federee, region):
    gpu_os_image = ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP[federee][region]

    with patch(
        "ewccli.commands.commons_infra.normalize_os_image",
        return_value=(gpu_os_image, False),
    ):
        code, msg, result = resolve_image_and_flavor(
            conn,
            backend,
            federee=federee,
            region=region,
            flavour_name=ewc_hub_config.DEFAULT_CPU_FLAVOURS_MAP.get(federee, {}).get(
                region, "cpu-flavour"
            ),
            image_name=gpu_os_image,
            is_gpu=False,
        )

    assert code == 1
    assert "Invalid flavour" in msg


# ---------------------------------------------------------------------------
# CPU SHORT NAMES (exact match)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cpu_image", ewc_hub_config.EWC_CLI_CPU_IMAGES)
def test_normalize_cpu_short_names(cpu_image):
    normalized, is_short = normalize_os_image(
        image_name=cpu_image,
        federee="EUMETSAT",
        region="ECIS-R1",
    )
    assert normalized == cpu_image
    assert is_short is True


# ---------------------------------------------------------------------------
# EUMETSAT GPU: exact OS GPU names
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "federee, region, os_gpu",
    [
        (
            "EUMETSAT",
            "ECIS-R1",
            ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["EUMETSAT"]["ECIS-R1"],
        ),
        (
            "EUMETSAT",
            "ECIS-R2",
            ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["EUMETSAT"]["ECIS-R2"],
        ),
    ],
)
def test_normalize_eumetsat_gpu_os_names(federee, region, os_gpu):
    normalized, is_short = normalize_os_image(
        image_name=os_gpu,
        federee=federee,
        region=region,
    )
    assert normalized == os_gpu
    assert is_short is False


# ---------------------------------------------------------------------------
# EUMETSAT GPU: short names → OS GPU names
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "federee, region, short_gpu",
    [
        ("EUMETSAT", "ECIS-R1", "Ubuntu-24.04-GPU"),
        ("EUMETSAT", "ECIS-R2", "Ubuntu-24.04-GPU"),
    ],
)
def test_normalize_eumetsat_gpu_short_names(federee, region, short_gpu):
    expected = ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP[federee][region]
    normalized, is_short = normalize_os_image(
        image_name=short_gpu,
        federee=federee,
        region=region,
    )
    assert normalized == expected
    assert is_short is True


# ---------------------------------------------------------------------------
# ECMWF GPU: short name → OS GPU name
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "region, short_gpu",
    [
        ("CCI1", "Rocky-9-GPU"),
        ("CCI2", "Rocky-9-GPU"),
    ],
)
def test_normalize_ecmwf_gpu_short_names(region, short_gpu):
    expected = ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["ECMWF"][region]
    normalized, is_short = normalize_os_image(
        image_name=short_gpu,
        federee="ECMWF",
        region=region,
    )
    assert normalized == expected
    assert is_short is True


# ---------------------------------------------------------------------------
# ECMWF GPU: Rocky-9.6-GPU-<timestamp> → Rocky-9.6-GPU
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "region, image_name",
    [
        ("CCI1", "Rocky-9.6-GPU-20251107150148"),
        ("CCI2", "Rocky-9.6-GPU-20251107150148"),
    ],
)
def test_normalize_ecmwf_gpu_timestamp(region, image_name):
    expected = ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP["ECMWF"][region]
    normalized, is_short = normalize_os_image(
        image_name=image_name,
        federee="ECMWF",
        region=region,
    )
    assert normalized == expected
    # short name only if identical
    assert is_short == (normalized == image_name)


# ---------------------------------------------------------------------------
# Rocky standard normalization: Rocky-9.6-<timestamp> → Rocky-9
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "image_name, expected",
    [
        ("Rocky-9.6-20251107141503", "Rocky-9"),
        ("Rocky-8.3-20240101120000", "Rocky-8"),
    ],
)
def test_normalize_rocky_standard(image_name, expected):
    normalized, is_short = normalize_os_image(
        image_name=image_name,
        federee="ECMWF",
        region="CCI1",
    )
    assert normalized == expected
    assert is_short == (expected == image_name)


# ---------------------------------------------------------------------------
# Ubuntu standard normalization: Ubuntu-24.04-<timestamp> → Ubuntu-24.04
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "image_name, expected",
    [
        ("Ubuntu-24.04-20251107141503", "Ubuntu-24.04"),
        ("Ubuntu-22.04-20240101120000", "Ubuntu-22.04"),
    ],
)
def test_normalize_ubuntu_standard(image_name, expected):
    normalized, is_short = normalize_os_image(
        image_name=image_name,
        federee="EUMETSAT",
        region="ECIS-R1",
    )
    assert normalized == expected
    assert is_short == (expected == image_name)


# ---------------------------------------------------------------------------
# Invalid images → None
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "image_name",
    [
        "InvalidOS",
        "SomethingElse",
        "Rocky-XYZ",
        "Ubuntu-XYZ",
        "GPU-Unknown",
        "",
        "   ",
    ],
)
def test_normalize_invalid_images(image_name):
    normalized, is_short = normalize_os_image(
        image_name=image_name,
        federee="EUMETSAT",
        region="ECIS-R1",
    )
    assert normalized is None
    assert is_short is False


#################################################################################################
# --- Tests ---
def test_get_deployed_server_info_eumetsat_private_and_manila():
    """Test EUMETSAT federee with private and manila-network addresses."""
    server = ServerInfo(
        id="02406c28-a84a-4829-bd6b-5562cd6eae8c",
        name="test-vm",
        flavor={"original_name": "m1.small"},
        key_name="my-key",
        status="ACTIVE",
        addresses={
            "private": [{"addr": "10.0.0.5", "OS-EXT-IPS:type": "fixed"}],
            "manila-network": [{"addr": "192.168.1.5"}],
        },
        security_groups=[SecurityGroup(name="ssh")],
    )

    vm_info = get_deployed_server_info(
        Federee.EUMETSAT.value,
        server.model_dump(by_alias=True),
        image_name="ubuntu-20.04",
    )

    assert vm_info["id"] == "02406c28-a84a-4829-bd6b-5562cd6eae8c"
    assert vm_info["flavor"] == "m1.small"
    assert vm_info["networks"]["network-private-fixed"] == "10.0.0.5"
    assert vm_info["networks"]["sfs-manila-network"] == "192.168.1.5"
    assert vm_info["security-groups"] == ["ssh"]
    assert vm_info["image"] == "ubuntu-20.04"


def test_get_deployed_server_info_ecmwf_multiple_networks():
    """Test ECMWF federee with multiple networks."""
    server = ServerInfo(
        id="02406c28-b84a-4829-bd6b-5562cd6eae8c",
        name="ecmwf-vm",
        flavor={"original_name": "m2.medium"},
        key_name="ecmwf-key",
        status="BUILD",
        addresses={
            "net1": [{"addr": "172.16.0.10"}, {"addr": "172.16.0.11"}],
            "net2": [{"addr": "10.10.10.5"}],
        },
        security_groups=[SecurityGroup(name="sec1"), SecurityGroup(name="sec2")],
    )

    vm_info = get_deployed_server_info(Federee.ECMWF.value, server.model_dump())

    assert vm_info["id"] == "02406c28-b84a-4829-bd6b-5562cd6eae8c"
    assert vm_info["flavor"] == "m2.medium"
    assert vm_info["networks"]["network-net1"] == ["172.16.0.10", "172.16.0.11"]
    assert vm_info["networks"]["network-net2"] == ["10.10.10.5"]
    assert set(vm_info["security-groups"]) == {"sec1", "sec2"}


def test_get_deployed_server_info_no_addresses():
    """Test server with no addresses."""
    server = ServerInfo(
        id="02406c28-a84a-4829-bd6b-5562cd6eae8c",
        name="no-address-vm",
        flavor={"original_name": "tiny"},
        key_name="none",
        status="SHUTOFF",
        addresses=None,
        security_groups=[],
    )

    vm_info = get_deployed_server_info(Federee.EUMETSAT.value, server.model_dump())

    assert vm_info["networks"] == {}
    assert vm_info["security-groups"] == []


def test_pre_deploy_server_setup_invalid_encoded_keys(conn):
    backend = MagicMock()
    backend.check_server_inputs.return_value = (True, "")
    backend.create_keypair.return_value = ((True,), "keypair created")

    server_inputs = {
        "keypair_name": "mykey",
        "root_volume": 30,
        "is_gpu": False,
        "image_name": None,
        "flavour_name": None,
        "security_groups": (),
        "networks": ("private",),
    }

    with (
        patch("ewccli.ssh_keys_manager.SSHKeyManager.keys_exist", return_value=True),
        patch(
            "ewccli.commands.commons_infra.resolve_image_and_flavor",
            return_value=(
                0,
                "ok",
                {
                    "image_name": "Ubuntu-22.04",
                    "normalized_image_name": "Ubuntu-22.04",
                    "flavour_name": "m1.small",
                },
            ),
        ),
        patch(
            "ewccli.ssh_keys_manager.SSHKeyManager.save_encoded_keys",
            return_value=(False, False),
        ),
    ):
        code, msg, outputs = pre_deploy_server_setup(
            openstack_backend=backend,
            openstack_api=conn,
            federee="EUMETSAT",
            region="ECIS-R1",
            server_inputs=server_inputs,
            ssh_public_key_path="/tmp/id.pub",
            ssh_private_key_path="/tmp/id",
            ssh_private_encoded="AAA",
            ssh_public_encoded="BBB",
        )

    assert code == 1
    assert "Both encoded SSH keys are invalid" in msg


def test_pre_deploy_server_setup_success(conn):

   # Create temporary directory for SSH keys
    with tempfile.TemporaryDirectory() as tmpdir:
        priv = Path(tmpdir) / "id_rsa"
        pub = Path(tmpdir) / "id_rsa.pub"

        # Generate a real SSH keypair
        subprocess.run(
            ["ssh-keygen", "-t", "rsa", "-b", "2048", "-f", str(priv), "-N", ""],
            check=True,
        )
        backend = MagicMock()
        backend.check_server_inputs.return_value = (True, "")
        backend.create_keypair.return_value = ((True,), "keypair created")

        server_inputs = {
            "keypair_name": "mykey",
            "root_volume": 30,
            "is_gpu": False,
            "image_name": None,
            "flavour_name": None,
            "security_groups": (),
            "networks": ("private",),
        }

        with (
            patch("ewccli.ssh_keys_manager.SSHKeyManager.keys_exist"),
            patch(
                "ewccli.commands.commons_infra.resolve_image_and_flavor",
                return_value=(
                    0,
                    "ok",
                    {
                        "image_name": "Ubuntu-22.04",
                        "normalized_image_name": "Ubuntu-22.04",
                        "flavour_name": "m1.small",
                    },
                ),
            ),
        ):
            code, msg, outputs = pre_deploy_server_setup(
                openstack_backend=backend,
                openstack_api=conn,
                federee="EUMETSAT",
                region="ECIS-R1",
                server_inputs=server_inputs,
                ssh_public_key_path=str(pub),
                ssh_private_key_path=str(priv),
            )

    print("OUTPUT:", outputs)
    print("MESSAGE:", msg)
    print("EXIT CODE:", code)

    assert code == 0
    assert "successfully" in msg
    assert outputs["resolved_image_name"] == "Ubuntu-22.04"
    assert outputs["resolved_flavour_name"] == "m1.small"


def test_pre_deploy_server_setup_invalid_inputs(conn):

   # Create temporary directory for SSH keys
    with tempfile.TemporaryDirectory() as tmpdir:
        priv = Path(tmpdir) / "id_rsa"
        pub = Path(tmpdir) / "id_rsa.pub"

        # Generate a real SSH keypair
        subprocess.run(
            ["ssh-keygen", "-t", "rsa", "-b", "2048", "-f", str(priv), "-N", ""],
            check=True,
        )
        backend = MagicMock()
        backend.check_server_inputs.return_value = (False, "invalid flavour")

        server_inputs = {
            "root_volume": 30,
            "keypair_name": "mykey",
            "is_gpu": False,
            "image_name": None,
            "flavour_name": None,
            "security_groups": (),
            "networks": ("private",),
        }

        with (
            patch("ewccli.ssh_keys_manager.SSHKeyManager.keys_exist"),
            patch(
                "ewccli.commands.commons_infra.resolve_image_and_flavor",
                return_value=(
                    0,
                    "ok",
                    {
                        "image_name": "Ubuntu-22.04",
                        "normalized_image_name": "Ubuntu-22.04",
                        "flavour_name": "m1.small",
                    },
                ),
            ),
        ):
            code, msg, outputs = pre_deploy_server_setup(
                openstack_backend=backend,
                openstack_api=conn,
                federee="EUMETSAT",
                region="ECIS-R1",
                server_inputs=server_inputs,
                ssh_public_key_path=str(pub),
                ssh_private_key_path=str(priv),
            )

    assert code == 1
    assert "not valid" in msg


def test_identify_server_reconfiguration_existing_server(conn):
    server_inputs = {
        "root_volume": 30,
        "server_name": "vm1",
        "keypair_name": "mykey",
        "flavour_name": "m1.small",
        "networks": ("private",),
        "security_groups": ("ssh",),
    }

    pre_deploy_server_outputs = {
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
    }

    fake_server = MagicMock()
    fake_server.metadata = {"deployed": "ewccli"}
    fake_server.image = MagicMock(id="img123")

    conn.get_server.return_value = fake_server
    conn.compute.find_image.return_value = MagicMock(name="Ubuntu-22.04")

    with patch(
        "ewccli.commands.commons_infra.check_server_conflict_with_inputs",
        return_value={},
    ):
        code, msg, outputs = identify_server_reconfiguration(
            conn, server_inputs, pre_deploy_server_outputs
        )

    assert code == 0
    assert msg == "[Identify Server Reconfiguration] No reconfiguration needed."
    assert outputs == {}


def test_identify_server_reconfiguration_wrong_origin(conn):
    server_inputs = {
        "server_name": "vm1",
        "root_volume": 30,
        "keypair_name": "mykey",
        "flavour_name": "m1.small",
        "networks": ("private",),
        "security_groups": ("ssh",),
    }

    pre_deploy_server_outputs = {
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
    }

    fake_server = MagicMock()
    fake_server.metadata = {"deployed": "manual"}  # NOT ewccli

    conn.get_server.return_value = fake_server

    code, msg, outputs = identify_server_reconfiguration(
        conn, server_inputs, pre_deploy_server_outputs
    )

    assert code == 1
    assert "not been deployed with the EWC CLI" in msg
    assert outputs == {}


def test_identify_server_reconfiguration_missing_metadata(conn):
    server_inputs = {
        "server_name": "vm1",
        "root_volume": 30,
        "keypair_name": "mykey",
        "flavour_name": "m1.small",
        "networks": ("private",),
        "security_groups": ("ssh",),
    }
    pre_deploy_server_outputs = {
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
    }
    fake_server = MagicMock()
    fake_server.metadata = None
    conn.get_server.return_value = fake_server

    code, msg, outputs = identify_server_reconfiguration(
        conn, server_inputs, pre_deploy_server_outputs
    )

    assert code == 1
    assert "not been deployed with the EWC CLI" in msg
    assert outputs == {}


def test_deploy_server_success(conn):
    backend = MagicMock()

    backend.create_server.return_value = (
        (True,),
        "server created",
        {"image": {"id": "img123"}},
    )
    conn.compute.find_image.return_value = MagicMock(name="Ubuntu-22.04")

    server_inputs = {
        "server_name": "vm1",
        "root_volume": 30,
        "keypair_name": "mykey",
        "networks": ("private",),
        "security_groups": ("ssh",),
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
        "extra_volume": None,
    }

    pre_deploy_server_outputs = {
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
    }

    code, msg, outputs = deploy_server(
        backend, conn, "EUMETSAT", server_inputs, pre_deploy_server_outputs
    )

    assert code == 0
    assert "successfully" in msg
    assert "server_info" in outputs


def test_deploy_server_failure(conn):
    backend = MagicMock()
    backend.create_server.return_value = ((False,), "failed to create", None)

    server_inputs = {
        "server_name": "vm1",
        "root_volume": 30,
        "keypair_name": "mykey",
        "networks": ("private",),
        "security_groups": ("ssh",),
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
        "extra_volume": None,
    }

    pre_deploy_server_outputs = {
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
    }

    code, msg, outputs = deploy_server(
        backend, conn, "EUMETSAT", server_inputs, pre_deploy_server_outputs
    )

    assert code == 1
    assert "failed" in msg


def _redeploy_inputs():
    server_inputs = {
        "server_name": "vm1",
        "root_volume": 30,
        "keypair_name": "mykey",
        "networks": ("private",),
        "security_groups": ("ssh",),
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
        "extra_volume": None,
    }
    pre_deploy_server_outputs = {
        "resolved_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "m1.small",
    }
    return server_inputs, pre_deploy_server_outputs


def _force_redeploy(conn, monkeypatch, server):
    backend = OpenstackBackend.__new__(OpenstackBackend)
    conn.get_server.return_value = server
    monkeypatch.setattr(
        "ewccli.backends.openstack.backend_ostack.time.sleep", lambda _: None
    )
    monkeypatch.setattr("ewccli.commands.commons_infra.time.sleep", lambda _: None)
    backend.create_server = MagicMock(
        return_value=((True,), "server created", {"image": {"id": "img123"}})
    )
    server_inputs, pre_deploy_server_outputs = _redeploy_inputs()
    code, message, outputs = deploy_server(
        backend,
        conn,
        "EUMETSAT",
        server_inputs,
        pre_deploy_server_outputs,
        force=True,
    )
    return backend, code, message, outputs


def test_deploy_server_force_replaces_ewccli_server(conn, monkeypatch):
    server = SimpleNamespace(id="srv-1", metadata={"deployed": "ewccli"})

    backend, code, message, outputs = _force_redeploy(conn, monkeypatch, server)

    assert code == 0
    assert "successfully" in message
    assert "server_info" in outputs
    conn.compute.delete_server.assert_called_once_with(server)
    backend.create_server.assert_called_once()


def test_deploy_server_force_refuses_unmanaged_server(conn, monkeypatch):
    server = SimpleNamespace(id="srv-1", metadata={"deployed": "other"})

    backend, code, message, _outputs = _force_redeploy(conn, monkeypatch, server)

    assert code == 1
    assert "not created with ewccli" in message
    assert "--force" in message
    conn.compute.delete_server.assert_not_called()
    backend.create_server.assert_not_called()


def test_deploy_server_force_creates_when_server_is_missing(conn, monkeypatch):
    backend, code, message, outputs = _force_redeploy(conn, monkeypatch, None)

    assert code == 0
    assert "successfully" in message
    assert "server_info" in outputs
    conn.compute.delete_server.assert_not_called()
    backend.create_server.assert_called_once()


def test_post_deploy_server_setup_success(conn):
    backend = MagicMock()

    # initial server_info passed to the function
    initial_server_info = MagicMock()

    # server returned after refresh
    refreshed_server_info = MagicMock()
    conn.get_server.return_value = refreshed_server_info

    with patch(
        "ewccli.commands.commons_infra.resolve_machine_ip",
        side_effect=[
            # first call (before refresh)
            (0, "ok", {"internal_ip_machine": "10.0.0.5"}),
            # second call (after refresh)
            (
                0,
                "ok",
                {"internal_ip_machine": "10.0.0.5", "external_ip_machine": "1.2.3.4"},
            ),
        ],
    ):
        server_inputs = {
            "root_volume": 30,
            "server_name": "vm1",
            "external_ip": False,
        }

        from ewccli.commands.commons_infra import post_deploy_server_setup

        code, msg, outputs = post_deploy_server_setup(
            openstack_backend=backend,
            openstack_api=conn,
            federee="EUMETSAT",
            server_inputs=server_inputs,
            server_info=initial_server_info,
        )

    assert code == 0
    assert outputs["internal_ip_machine"] == "10.0.0.5"
    assert outputs["external_ip_machine"] == "1.2.3.4"


def test_post_deploy_server_setup_missing_ip(conn):
    backend = MagicMock()
    initial_server_info = MagicMock()

    with patch(
        "ewccli.commands.commons_infra.resolve_machine_ip",
        return_value=(0, "ok", None),
    ):
        server_inputs = {
            "server_name": "vm1",
            "root_volume": 30,
            "internal_ip": "10.0.0.56",
            "external_ip": False,
        }

        code, msg, outputs = post_deploy_server_setup(
            openstack_backend=backend,
            openstack_api=conn,
            federee="EUMETSAT",
            server_inputs=server_inputs,
            server_info=initial_server_info,
        )

    assert code == 1
    assert "No IPs identified" in msg


def test_create_server_command_success(conn):
    backend = MagicMock()

    server_inputs = {
        "server_name": "vm1",
        "root_volume": 30,
        "keypair_name": "mykey",
        "external_ip": False,
        "networks": ("private",),
        "security_groups": ("ssh",),
        "extra_volume": (10,),
    }

    pre_deploy_outputs = {
        "normalized_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "4cpu-4gbmem",
        "networks": ("private",),
        "security_groups": ("ssh",),
    }

    deploy_outputs = {
        "server_info": {"id": "123", "name": "vm1"},
    }

    # Resources requested by this server creation (as computed by
    # get_requested_resources from the flavour + volumes + FIP flag).
    requested_resources = {
        "flavour": "4cpu-4gbmem",
        "cpu": 4,
        "ram_gb": 4.0,
        "block_gb": 40,
        "floating_ip": 0,
    }

    # Quotas as returned by show_quota_table (already fetched from OpenStack).
    quotas = {
        "cpu": {"limit": 64, "used": 12, "available": 52, "unlimited": False},
        "ram": {"limit": 131072, "used": 8192, "available": 122880, "unlimited": False},
        "block": {"limit": 500, "used": 100, "available": 400, "unlimited": False},
        "fip": {"limit": 10, "used": 2, "available": 8, "unlimited": False},
    }

    from unittest.mock import Mock

    server_info_test = Mock()
    server_info_test = {
        "id": "123",
        "name": "vm1",
            "addresses": {
        "private": [{"addr": "10.0.0.5"}]
        },
        "os-extended-volumes:volumes_attached": [
            {"id": "vol1", "delete_on_termination" : True},
            {"id": "vol2", "delete_on_termination" : True},
        ]
    }

    post_deploy_outputs = {
        "internal_ip_machine": "10.0.0.5",
        "external_ip_machine": "1.2.3.4",
        "server_info": server_info_test
    }

    with (
        patch(
            "ewccli.commands.commons_infra.pre_deploy_server_setup",
            return_value=(0, "ok", pre_deploy_outputs),
        ) as mock_pre,
        patch(
            "ewccli.commands.commons_infra.identify_server_reconfiguration",
            return_value=(
                0,
                "[Identify Server Reconfiguration] No reconfiguration needed.",
                {},
            ),
        ) as mock_identify,
        patch(
            "ewccli.commands.commons_infra.get_requested_resources",
            return_value=requested_resources,
        ) as mock_requested,
        patch(
            "ewccli.commands.commons_infra.show_quota_table",
            return_value=quotas,
        ) as mock_quota_table,
        patch(
            "ewccli.commands.commons_infra.check_requested_resources",
            return_value=True,
        ) as mock_quota_check,
        patch(
            "ewccli.commands.commons_infra.deploy_server",
            return_value=(0, "ok", deploy_outputs),
        ) as mock_deploy,
        patch(
            "ewccli.commands.commons_infra.post_deploy_server_setup",
            return_value=(0, "ok", post_deploy_outputs),
        ) as mock_post,
    ):
        from ewccli.commands.commons_infra import create_server_command

        code, msg, outputs = create_server_command(
            backend,
            conn,
            "EUMETSAT",
            "ECIS-R1",
            server_inputs,
            ssh_public_key_path="/tmp/id.pub",
            ssh_private_key_path="/tmp/id",
        )

    assert code == 0
    assert outputs["normalized_image_name"] == "Ubuntu-22.04"
    assert outputs["internal_ip_machine"] == "10.0.0.5"
    assert outputs["external_ip_machine"] == "1.2.3.4"

    mock_pre.assert_called_once()
    mock_identify.assert_called_once()
    mock_deploy.assert_called_once()

    # Quota steps: resources computed from the resolved flavour, quota table
    # shown once, and the sufficiency check receives the fetched quotas.
    mock_requested.assert_called_once()
    assert mock_requested.call_args.kwargs["flavour_name"] == "4cpu-4gbmem"
    assert mock_requested.call_args.kwargs["root_volume"] == 30
    assert mock_requested.call_args.kwargs["extra_volume"] == (10,)
    assert mock_requested.call_args.kwargs["external_ip"] is False

    mock_quota_table.assert_called_once_with(backend, conn)
    mock_quota_check.assert_called_once_with(
        quotas=quotas, requested=requested_resources
    )


def test_create_server_command_insufficient_quota_exits(conn):
    """When the requested resources exceed the quota, the command must exit
    before deploying anything."""
    backend = MagicMock()

    server_inputs = {
        "server_name": "vm1",
        "root_volume": 30,
        "keypair_name": "mykey",
        "external_ip": False,
        "networks": ("private",),
        "security_groups": ("ssh",),
        "extra_volume": (10,),
    }

    pre_deploy_outputs = {
        "normalized_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "4cpu-4gbmem",
        "networks": ("private",),
        "security_groups": ("ssh",),
    }

    requested_resources = {
        "flavour": "4cpu-4gbmem",
        "cpu": 4,
        "ram_gb": 4.0,
        "block_gb": 40,
        "floating_ip": 0,
    }

    quotas = {
        "cpu": {"limit": 4, "used": 4, "available": 0, "unlimited": False},
        "ram": {"limit": 8192, "used": 8192, "available": 0, "unlimited": False},
        "block": {"limit": 50, "used": 50, "available": 0, "unlimited": False},
        "fip": {"limit": 1, "used": 1, "available": 0, "unlimited": False},
    }

    with (
        patch(
            "ewccli.commands.commons_infra.pre_deploy_server_setup",
            return_value=(0, "ok", pre_deploy_outputs),
        ),
        patch(
            "ewccli.commands.commons_infra.identify_server_reconfiguration",
            return_value=(
                0,
                "[Identify Server Reconfiguration] No reconfiguration needed.",
                {},
            ),
        ),
        patch(
            "ewccli.commands.commons_infra.get_requested_resources",
            return_value=requested_resources,
        ),
        patch(
            "ewccli.commands.commons_infra.show_quota_table",
            return_value=quotas,
        ),
        patch(
            "ewccli.commands.commons_infra.check_requested_resources",
            return_value=False,
        ),
        patch(
            "ewccli.commands.commons_infra.deploy_server",
        ) as mock_deploy,
        patch(
            "ewccli.commands.commons_infra.post_deploy_server_setup",
        ) as mock_post,
        pytest.raises(SystemExit) as exc_info,
    ):
        from ewccli.commands.commons_infra import create_server_command

        create_server_command(
            backend,
            conn,
            "EUMETSAT",
            "ECIS-R1",
            server_inputs,
            ssh_public_key_path="/tmp/id.pub",
            ssh_private_key_path="/tmp/id",
        )

    assert exc_info.value.code == 1
    # Deployment must never start when quota is insufficient.
    mock_deploy.assert_not_called()
    mock_post.assert_not_called()

def test_create_server_command_counts_temporary_external_ip_in_quota(conn):
    """A temporary external IP consumes a floating IP from the quota too."""
    backend = MagicMock()
    server_inputs = {
        "server_name": "vm1",
        "root_volume": 30,
        "keypair_name": "mykey",
        "external_ip": False,
        "temporary_external_ip": True,
        "networks": ("private",),
        "security_groups": ("ssh",),
        "extra_volume": (),
    }
    pre_deploy_outputs = {
        "normalized_image_name": "Ubuntu-22.04",
        "resolved_flavour_name": "4cpu-4gbmem",
        "networks": ("private",),
        "security_groups": ("ssh",),
    }
    quotas = {
        "cpu": {"limit": 4, "used": 4, "available": 0, "unlimited": False},
        "ram": {"limit": 8192, "used": 8192, "available": 0, "unlimited": False},
        "block": {"limit": 50, "used": 50, "available": 0, "unlimited": False},
        "fip": {"limit": 1, "used": 0, "available": 1, "unlimited": False},
    }

    with (
        patch(
            "ewccli.commands.commons_infra.pre_deploy_server_setup",
            return_value=(0, "ok", pre_deploy_outputs),
        ),
        patch(
            "ewccli.commands.commons_infra.identify_server_reconfiguration",
            return_value=(0, "ok", {}),
        ),
        patch(
            "ewccli.commands.commons_infra.get_requested_resources",
            return_value={
                "flavour": "4cpu-4gbmem",
                "cpu": 4,
                "ram_gb": 4.0,
                "block_gb": 30,
                "floating_ip": 1,
            },
        ) as mock_requested,
        patch(
            "ewccli.commands.commons_infra.show_quota_table",
            return_value=quotas,
        ),
        patch(
            "ewccli.commands.commons_infra.check_requested_resources",
            return_value=False,
        ),
        pytest.raises(SystemExit),
    ):
        from ewccli.commands.commons_infra import create_server_command

        create_server_command(
            backend,
            conn,
            "EUMETSAT",
            "ECIS-R1",
            server_inputs,
            ssh_public_key_path="/tmp/id.pub",
            ssh_private_key_path="/tmp/id",
        )

    assert mock_requested.call_args.kwargs["external_ip"] is True


def check_conflicts(server, **kwargs):
    defaults = {
        "server_info": server,
        "server_info_image": None,
        "image_name": None,
        "keypair_name": None,
        "flavour_name": None,
        "networks": None,
        "security_groups": None,
        "root_volume": None,
        "server_info_root_volume": None,
    }
    defaults.update(kwargs)

    return check_server_conflict_with_inputs(**defaults)

def test_image_conflict():
    server = SimpleNamespace()

    assert check_conflicts(
        server,
        server_info_image="ubuntu-22.04",
        image_name="ubuntu-24.04",
    ) == [
        ("Image", "ubuntu-22.04", "ubuntu-24.04"),
    ]

def test_root_volume_no_conflict():
    server = SimpleNamespace()

    assert check_server_conflict_with_inputs(
        server_info=server,
        root_volume=100,
        server_info_root_volume=100,
    ) == []

def test_root_volume_conflict():
    server = SimpleNamespace()

    assert check_server_conflict_with_inputs(
        server_info=server,
        root_volume=50,
        server_info_root_volume=100,
    ) == [
        ("Root volume [GB]", "100", "50"),
    ]


def test_keypair_conflict():
    server = SimpleNamespace(key_name="old-key")

    assert check_server_conflict_with_inputs(
        server_info=server,
        keypair_name="new-key",
        root_volume=None,
        server_info_root_volume=None,
    ) == [
        ("Keypair", "old-key", "new-key"),
    ]

def test_flavour_conflict():
    server = SimpleNamespace(
        flavor=SimpleNamespace(original_name="small")
    )

    assert check_server_conflict_with_inputs(
        server_info=server,
        root_volume=50,
        server_info_root_volume=50,
        flavour_name="medium",
    ) == [
        ("Flavour", "small", "medium"),
    ]

def test_network_order_is_ignored():
    server = SimpleNamespace(
        addresses={
            "private": [{}],
            "sfs": [{}],
        }
    )

    assert (
        check_server_conflict_with_inputs(
            server_info=server,
            root_volume=50,
            server_info_root_volume=50,
            networks=("sfs", "private"),
        )
        == []
    )

def test_network_conflict():
    server = SimpleNamespace(
        addresses={
            "private": [{}],
            "sfs": [{}],
        }
    )

    assert check_server_conflict_with_inputs(
        server_info=server,
        root_volume=50,
        server_info_root_volume=50,
        networks=("private",),
    ) == [
        (
            "Network",
            "private, sfs",
            "private",
        )
    ]

def test_security_group_order_is_ignored():
    server = SimpleNamespace(
        security_groups=[
            {"name": "default"},
            {"name": "ssh"},
        ]
    )

    assert (
        check_server_conflict_with_inputs(
            server_info=server,
            root_volume=50,
            server_info_root_volume=50,
            security_groups=("ssh", "default"),
        )
        == []
    )

def test_security_group_conflict():
    server = SimpleNamespace(
        security_groups=[
            {"name": "default"},
            {"name": "ssh"},
        ]
    )

    assert check_server_conflict_with_inputs(
        server_info=server,
        root_volume=50,
        server_info_root_volume=50,
        security_groups=("default",),
    ) == [
        (
            "Security Groups",
            "default, ssh",
            "default",
        )
    ]

def test_multiple_conflicts():
    server = SimpleNamespace(
        key_name="old-key",
        flavor=SimpleNamespace(original_name="small"),
    )

    assert check_server_conflict_with_inputs(
        server_info=server,
        root_volume=50,
        server_info_root_volume=50,
        keypair_name="new-key",
        flavour_name="large",
    ) == [
        ("Keypair", "old-key", "new-key"),
        ("Flavour", "small", "large"),
    ]