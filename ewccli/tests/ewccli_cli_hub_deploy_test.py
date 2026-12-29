#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details

import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner
from unittest.mock import MagicMock, patch

from ewccli.profile import ProfileStore
from ewccli.ewccli import cli
from ewccli.enums import Federee, Region
from ewccli.configuration import config as ewc_hub_config
from ewccli.backends.openstack.backend_ostack import ExternalIPResult


class FakeProfile(SimpleNamespace):
    def get(self, key, default=None):
        return getattr(self, key, default)

    def __getitem__(self, key):
        return getattr(self, key)


@pytest.fixture
def runner():
    return CliRunner()


# -----------------------------
# VALID SSH KEY FIXTURES
# -----------------------------
@pytest.fixture
def valid_private_key_pem() -> str:
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem.decode("utf-8")


@pytest.fixture
def valid_public_key_openssh(valid_private_key_pem: str) -> str:
    from cryptography.hazmat.primitives import serialization

    private_key = serialization.load_pem_private_key(
        valid_private_key_pem.encode("utf-8"), password=None
    )
    pub = private_key.public_key()
    return pub.public_bytes(
        encoding=serialization.Encoding.OpenSSH,
        format=serialization.PublicFormat.OpenSSH,
    ).decode("utf-8")


# -----------------------------
# Mock profile loader globally
# -----------------------------
@pytest.fixture(autouse=True)
def mock_profile_loader(tmp_path, valid_private_key_pem, valid_public_key_openssh):
    pub_key = tmp_path / "id_rsa.pub"
    priv_key = tmp_path / "id_rsa"

    # write VALID keys
    pub_key.write_text(valid_public_key_openssh)
    priv_key.write_text(valid_private_key_pem)

    fake_profile = FakeProfile(
        profile="test-profile",
        auth_url="http://fake-auth-url",
        application_credential_id="fake-id",
        application_credential_secret="fake-secret",
        tenant_name="test-tenant",
        federee=Federee.EUMETSAT.value,
        region=Region.R1.value,
        ssh_public_key_path=str(pub_key),
        ssh_private_key_path=str(priv_key),
    )

    with patch("ewccli.commands.hub.hub_command.ProfileStore.load") as mock_load:
        mock_load.return_value = fake_profile
        yield mock_load


# -----------------------------
# Mock ctx.obj (CRITICAL)
# -----------------------------
@pytest.fixture(autouse=True)
def mock_ctx_obj(monkeypatch, tmp_path):
    # Hermetic catalogue: the hub group now refreshes the catalogue on every
    # invocation, so tests must provide a file instead of relying on the
    # network or on ~/.ewccli/items.yaml existing.
    catalog = tmp_path / "items.yaml"
    catalog.write_text(
        """
spec:
  items:
    ssh-bastion-flavour:
      version: "1.0.0"
      sources:
        - https://github.com/ewcloud/ssh-bastion-flavour
      annotations:
        others: EWCCLI-compatible
        technology: Ansible Playbook
      values:
        inputSpec: []
        pathToMainFile: playbook.yml
      ewccli: {}
"""
    )

    # Redirect the group's --path-to-catalog default (bound at import time)
    # and the config path used for the "is default catalogue" check.
    from ewccli.commands.hub.hub_command import ewc_hub_command

    # A stray env var would override the option default.
    monkeypatch.delenv("EWC_CLI_PATH_TO_CATALOGUE", raising=False)

    for param in ewc_hub_command.params:
        if getattr(param, "name", None) == "path_to_catalog":
            monkeypatch.setattr(param, "default", catalog)
    monkeypatch.setattr(ewc_hub_config, "EWC_CLI_HUB_ITEMS_PATH", catalog)

    with (
        patch("ewccli.commands.hub.hub_command.categorize_item_inputs") as m1,
        patch("ewccli.commands.hub.hub_command.check_missing_required_inputs") as m2,
        # Keep tests hermetic: no network access for the catalogue refresh.
        patch("ewccli.commands.hub.hub_command.download_items"),
    ):
        m1.return_value = ([], [])
        m2.return_value = []

        yield


# -----------------------------
# CLI tests
# -----------------------------
def test_deploy_help(runner):
    result = runner.invoke(cli, ["hub", "deploy", "--help"])
    assert result.exit_code == 0


def test_hub_list_force_reloads_catalog(runner):
    """`hub list --force` must reload the catalogue after re-downloading.

    Regression test: the group callback loaded items BEFORE the forced
    re-download, so the first `--force` run showed stale versions and only
    the second run picked up the new ones.
    """
    stale_items = {"old-item": {"version": "1.0.0"}}
    fresh_items = {"new-item": {"version": "2.0.0"}}

    with (
        patch("ewccli.commands.hub.hub_command.download_items") as m_download,
        patch("ewccli.commands.hub.hub_command.load_hub_items") as m_load,
        patch("ewccli.commands.hub.hub_command.list_items_table") as m_table,
    ):
        # First call: group callback (stale file), second: reload after --force.
        m_load.side_effect = [stale_items, fresh_items]

        result = runner.invoke(cli, ["hub", "list", "--force"])

    assert result.exit_code == 0
    # The catalogue is loaded twice: once by the group, once after re-download.
    assert m_load.call_count == 2
    # The re-download must be forced.
    m_download.assert_called_with(force=True)
    # The table must show the freshly downloaded catalogue, not the stale one.
    m_table.assert_called_with(hub_items=fresh_items)


def test_deploy_dry_run_minimal(runner):

    # Create temporary directory for SSH keys
    with tempfile.TemporaryDirectory() as tmpdir:
        priv = Path(tmpdir) / "id_rsa"
        pub = Path(tmpdir) / "id_rsa.pub"

        # Generate a real SSH keypair
        subprocess.run(
            ["ssh-keygen", "-t", "rsa", "-b", "2048", "-f", str(priv), "-N", ""],
            check=True,
        )

        federee = Federee.EUMETSAT.value
        region = Region.R1.value
        tenant_name = "dummy-dummy-dummy"

        result = runner.invoke(
            cli,
            [
                "login",
                "--application-credential-id",
                "dummy",
                "--application-credential-secret",
                "dummy",
                "--ssh-public-key-path",
                str(pub),
                "--ssh-private-key-path",
                str(priv),
                "--tenant-name",
                tenant_name,
                "--federee",
                federee,
                "--region",
                region,
            ],
        )

        result = runner.invoke(
            cli,
            ["hub", "deploy", "ssh-bastion-flavour", "--dry-run"],
            # obj={"items": {"ssh-bastion-flavour": {"cli": {"inputs": []}}}},
        )

        profile = ProfileStore()
        resolved_profile = profile.resolve_name(
            federee=federee, region=region, tenant_name=tenant_name
        )
        profile.delete(name=resolved_profile)

    print("OUTPUT:", result.output)
    print("EXCEPTION:", result.exception)
    print("TRACEBACK:", result.exc_info)

    assert result.exit_code == 0


def test_deploy_ssh_flags_removed(runner, tmp_path, valid_private_key_pem, valid_public_key_openssh):
    """SSH key flags are login-only now (issue #188): hub deploy must reject them."""
    pub_key = tmp_path / "id_rsa.pub"
    priv_key = tmp_path / "id_rsa"

    pub_key.write_text(valid_public_key_openssh)
    priv_key.write_text(valid_private_key_pem)

    result = runner.invoke(
        cli,
        [
            "hub",
            "deploy",
            "ssh-bastion-flavour",
            "--ssh-public-key-path",
            str(pub_key),
            "--ssh-private-key-path",
            str(priv_key),
            "--dry-run",
        ],
        obj={"items": {"ssh-bastion-flavour": {"cli": {"inputs": []}}}},
    )

    assert result.exit_code != 0
    # rich_click renders usage errors in a panel; just verify the flag is rejected.
    assert "--ssh-public-key-path" in result.output or "option" in result.output.lower()


def test_deploy_uses_profile_ssh_keys(
    runner, tmp_path, valid_private_key_pem, valid_public_key_openssh
):
    """hub deploy resolves SSH keys from the profile created by `ewc login`."""
    pub_key = tmp_path / "id_rsa.pub"
    priv_key = tmp_path / "id_rsa"

    pub_key.write_text(valid_public_key_openssh)
    priv_key.write_text(valid_private_key_pem)

    result = runner.invoke(
        cli,
        ["hub", "deploy", "ssh-bastion-flavour", "--dry-run"],
        obj={"items": {"ssh-bastion-flavour": {"cli": {"inputs": []}}}},
    )

    assert result.exit_code == 0


# -----------------------------
# _validate_item EWCCLI-compatibility check (issue #197)
# -----------------------------
def _make_ctx(items):
    return SimpleNamespace(obj={"items": items})


COMPATIBLE_ITEM = {
    "annotations": {
        "others": "EWCCLI-compatible",
        "technology": "Ansible Playbook",
    },
    "cli": {"inputs": []},
}

NOT_COMPATIBLE_ITEM = {
    "annotations": {
        "others": "some-other-tag",
        "technology": "Ansible Playbook",
    },
    "cli": {"inputs": []},
}


def test_validate_item_accepts_compatible_item():
    from ewccli.commands.hub.hub_command import _validate_item

    ctx = _make_ctx({"good-item": COMPATIBLE_ITEM})
    assert _validate_item(ctx, None, "good-item") == "good-item"


def test_validate_item_rejects_non_compatible_item():
    from click import ClickException
    from ewccli.commands.hub.hub_command import _validate_item

    ctx = _make_ctx({"bad-item": NOT_COMPATIBLE_ITEM})
    with pytest.raises(ClickException) as exc:
        _validate_item(ctx, None, "bad-item")

    assert "not compatible with the EWC CLI" in str(exc.value)
    assert "EWCCLI-compatible" in str(exc.value)


def test_validate_item_rejects_unknown_item():
    from click import ClickException
    from ewccli.commands.hub.hub_command import _validate_item

    ctx = _make_ctx({"good-item": COMPATIBLE_ITEM})
    with pytest.raises(ClickException) as exc:
        _validate_item(ctx, None, "missing-item")

    assert "not available in the EWC Hub" in str(exc.value)


def test_validate_item_rejects_compatible_but_not_deployable():
    from click import ClickException
    from ewccli.commands.hub.hub_command import _validate_item

    item = {
        "annotations": {
            "others": "EWCCLI-compatible",
            "technology": "Some Unknown Technology",
        },
    }
    ctx = _make_ctx({"item": item})
    with pytest.raises(ClickException) as exc:
        _validate_item(ctx, None, "item")

    assert "not deployable" in str(exc.value)


# -----------------------------
# Catalogue inputSpec type declarations (issue #229)
# -----------------------------
def _write_catalog(tmp_path, type_declaration, input_name="a", output_spec=""):
    catalog = tmp_path / "bad-items.yaml"
    catalog.write_text(
        f"""
spec:
  items:
    typed-item:
      version: "1.0.0"
      sources:
        - https://github.com/ewcloud/ssh-bastion-flavour
      annotations:
        others: EWCCLI-compatible
        technology: Ansible Playbook
      values:
        # Required for Ansible items; checked in dry-run mode too.
        pathToMainFile: playbook.yml
        inputSpec:
          - name: {input_name}
            type: {type_declaration}
{output_spec}
      ewccli: {{}}
"""
    )
    return catalog


@pytest.mark.parametrize(
    "type_declaration,expected",
    [
        (
            "\"__import__('pathlib').Path('{marker}').touch() or str\"",
            "is not a supported type",
        ),
        ("Lisst[int]", "'Lisst' is not a supported type"),
        ("Set[int]", "'Set' is not a supported type"),
        ("str[int]", "'str' does not take type parameters"),
        # Disallowed by maintainer agreement: an invalid type never falls back to Any.
        ("Any", "'Any' is not a supported type; declare a concrete type instead"),
        ("list[str]", "'list' is not a supported type; use List[T] instead"),
        ("str | None", "'|' is not supported; use Union[T1, T2, ...] or Optional[T]"),
    ],
)
def test_deploy_aborts_on_invalid_catalog_type_before_any_side_effect(
    runner, tmp_path, type_declaration, expected
):
    """Step 3 of the issue reproduction: a bad type stops the deploy before cloning,
    connecting to OpenStack or creating a server, and nothing in it is executed."""
    marker = tmp_path / "executed"
    catalog = _write_catalog(tmp_path, type_declaration.format(marker=marker))

    with (
        patch("ewccli.commands.hub.hub_command.git_clone_item") as m_clone,
        patch("ewccli.commands.hub.hub_command.OpenstackBackend") as m_openstack,
        patch("ewccli.commands.hub.hub_command.create_server_command") as m_create,
    ):
        result = runner.invoke(
            cli,
            [
                "hub",
                "--path-to-catalog",
                str(catalog),
                "deploy",
                "typed-item",
                "--item-inputs",
                "a=x",
            ],
            # Wide terminal so rich does not wrap the error panel mid-sentence.
            env={"COLUMNS": "500"},
        )

    assert result.exit_code == 1, result.output
    assert f"Invalid catalogue entry for item 'typed-item' in {catalog}" in result.output
    assert "input 'a'" in result.output
    assert expected in result.output
    assert "Supported inputSpec and outputSpec types" in result.output
    assert not marker.exists()
    m_clone.assert_not_called()
    m_openstack.assert_not_called()
    m_create.assert_not_called()


def test_deploy_accepts_supported_catalog_type(runner, tmp_path):
    catalog = _write_catalog(tmp_path, "Optional[List[str]]")

    with patch("ewccli.commands.hub.hub_command.git_clone_item") as m_clone:
        m_clone.return_value = (0, "")
        result = runner.invoke(
            cli,
            [
                "hub",
                "--path-to-catalog",
                str(catalog),
                "deploy",
                "typed-item",
                "--dry-run",
            ],
        )

    assert result.exit_code == 0, result.output
    m_clone.assert_called_once()


@pytest.mark.parametrize(
    "output_type,expected",
    [
        ("Any", "output 'result' declares type 'Any': 'Any' is not a supported type"),
        ("str | None", "output 'result' declares type 'str | None': '|' is not"),
        ("Set[int]", "output 'result' declares type 'Set[int]'"),
    ],
)
def test_deploy_aborts_on_invalid_output_type_before_any_side_effect(
    runner, tmp_path, output_type, expected
):
    """outputSpec types follow the same rules as inputSpec types (task 7 of #229)."""
    output_spec = f"""        outputSpec:
          - name: result
            type: {output_type}"""
    catalog = _write_catalog(tmp_path, "str", output_spec=output_spec)

    with (
        patch("ewccli.commands.hub.hub_command.git_clone_item") as m_clone,
        patch("ewccli.commands.hub.hub_command.OpenstackBackend") as m_openstack,
        patch("ewccli.commands.hub.hub_command.create_server_command") as m_create,
    ):
        result = runner.invoke(
            cli,
            [
                "hub",
                "--path-to-catalog",
                str(catalog),
                "deploy",
                "typed-item",
                "--item-inputs",
                "a=x",
            ],
            env={"COLUMNS": "500"},
        )

    assert result.exit_code == 1, result.output
    assert f"Invalid catalogue entry for item 'typed-item' in {catalog}" in result.output
    assert expected in result.output
    assert "Supported inputSpec and outputSpec types" in result.output
    m_clone.assert_not_called()
    m_openstack.assert_not_called()
    m_create.assert_not_called()


def test_deploy_accepts_supported_output_type(runner, tmp_path):
    output_spec = """        outputSpec:
          - name: result
            type: Optional[Dict[str, List[int]]]"""
    catalog = _write_catalog(tmp_path, "str", output_spec=output_spec)

    with patch("ewccli.commands.hub.hub_command.git_clone_item") as m_clone:
        m_clone.return_value = (0, "")
        result = runner.invoke(
            cli,
            [
                "hub",
                "--path-to-catalog",
                str(catalog),
                "deploy",
                "typed-item",
                "--item-inputs",
                "a=x",
                "--dry-run",
            ],
        )

    assert result.exit_code == 0, result.output
    m_clone.assert_called_once()


def test_deploy_aborts_on_unusable_input_name_before_any_side_effect(runner, tmp_path):
    """An input name pydantic refuses stops the deploy as a catalogue error, before
    cloning: the early check builds the whole validation model, not just the types."""
    catalog = _write_catalog(tmp_path, "str", input_name="model_config")

    with (
        patch("ewccli.commands.hub.hub_command.git_clone_item") as m_clone,
        patch("ewccli.commands.hub.hub_command.OpenstackBackend") as m_openstack,
        patch("ewccli.commands.hub.hub_command.create_server_command") as m_create,
    ):
        result = runner.invoke(
            cli,
            [
                "hub",
                "--path-to-catalog",
                str(catalog),
                "deploy",
                "typed-item",
                "--item-inputs",
                "model_config=x",
            ],
            env={"COLUMNS": "500"},
        )

    assert result.exit_code == 1, result.output
    assert "Invalid catalogue entry for item 'typed-item'" in result.output
    assert "input 'model_config' cannot be validated" in result.output
    assert not isinstance(result.exception, TypeError)
    m_clone.assert_not_called()
    m_openstack.assert_not_called()
    m_create.assert_not_called()


def test_deploy_error_names_the_default_catalog(runner, tmp_path):
    """Without --path-to-catalog the error names the downloaded catalogue file."""
    catalog = yaml.safe_load(_write_catalog(tmp_path, "Set[int]").read_text())

    with (
        patch("ewccli.commands.hub.hub_command.download_items"),
        patch(
            "ewccli.commands.hub.hub_command.load_hub_items",
            return_value=catalog["spec"]["items"],
        ),
        patch("ewccli.commands.hub.hub_command.git_clone_item") as m_clone,
    ):
        result = runner.invoke(
            cli,
            ["hub", "deploy", "typed-item", "--item-inputs", "a=x"],
            env={"COLUMNS": "500", "EWC_CLI_PATH_TO_CATALOGUE": ""},
        )

    assert result.exit_code == 1, result.output
    assert (
        f"for item 'typed-item' in {ewc_hub_config.EWC_CLI_HUB_ITEMS_PATH}:"
        in result.output
    )
    m_clone.assert_not_called()

# -----------------------------
# External IP override (issue #220)
# -----------------------------
_CATALOG_KEY_UNSET = object()


@pytest.fixture
def hub_deploy_external_ip(runner, tmp_path, monkeypatch):
    """Run ``hub deploy`` against a hermetic item and capture the server inputs.

    The helper returned by the fixture accepts ``catalog_external_ip`` (the
    item's ``ewccli.externalIP`` value), ``args`` (extra CLI flags) and ``env``
    (environment variables) and returns ``(result, server_inputs)``.
    """
    monkeypatch.delenv("EWC_CLI_EXTERNAL_IP", raising=False)

    source_dir = tmp_path / "item-source"
    source_dir.mkdir()
    (source_dir / "playbook.yml").write_text("---\n")

    item = {
        "version": "1.0.0",
        "description": "Test item for external IP resolution",
        "sources": [str(source_dir)],
        "annotations": {
            "others": "EWCCLI-compatible",
            "technology": "Ansible Playbook",
        },
        "values": {
            "inputSpec": [],
            "osImageName": "Ubuntu-22.04",
            "pathToMainFile": "playbook.yml",
        },
        "ewccli": {},
    }

    with (
        patch("ewccli.commands.hub.hub_command.load_hub_items") as mock_load,
        patch("ewccli.commands.hub.hub_command.OpenstackBackend") as mock_backend,
        patch("ewccli.commands.hub.hub_command.create_server_command") as mock_create,
        patch(
            "ewccli.commands.hub.hub_command.run_ansible_playbook_item"
        ) as mock_ansible,
    ):
        mock_load.return_value = {"test-item": item}
        mock_backend.return_value.connect.return_value = MagicMock()
        mock_create.return_value = (
            0,
            "OK",
            {
                "internal_ip_machine": "10.0.0.5",
                "external_ip_machine": None,
                "normalized_image_name": "Ubuntu-22.04",
            },
        )
        mock_ansible.return_value = (0, "OK")

        def run(*, catalog_external_ip=_CATALOG_KEY_UNSET, args=(), env=None):
            if catalog_external_ip is _CATALOG_KEY_UNSET:
                item["ewccli"] = {}
            else:
                item["ewccli"] = {"externalIP": catalog_external_ip}

            result = runner.invoke(
                cli, ["hub", "deploy", "test-item", *args], env=env or {}
            )
            server_inputs = (
                mock_create.call_args.kwargs["server_inputs"]
                if mock_create.call_args
                else None
            )
            return result, server_inputs

        yield run


def test_hub_deploy_help_exposes_external_ip_flags(runner):
    result = runner.invoke(cli, ["hub", "deploy", "--help"])

    assert result.exit_code == 0
    assert "--no-external-ip" in result.output
    assert "ewccli.externalIP" in result.output


def test_hub_deploy_external_ip_flag_overrides_catalog(hub_deploy_external_ip):
    """``--external-ip`` must win over a catalog with ``externalIP: false``."""
    run = hub_deploy_external_ip
    result, server_inputs = run(catalog_external_ip=False, args=("--external-ip",))

    assert result.exit_code == 0, result.output
    assert server_inputs.external_ip is True
    assert "You set the external IP to enabled" in result.output
    assert "VM Login Info" in result.output


def test_hub_deploy_no_external_ip_flag_overrides_catalog(hub_deploy_external_ip):
    """``--no-external-ip`` must win over a catalog with ``externalIP: true``."""
    run = hub_deploy_external_ip
    result, server_inputs = run(catalog_external_ip=True, args=("--no-external-ip",))

    assert result.exit_code == 0, result.output
    assert server_inputs.external_ip is False
    assert "You set the external IP to disabled (no external IP)" in result.output
    assert "No external IP requested" in result.output


@pytest.mark.parametrize(
    ("catalog_external_ip", "expected"),
    [
        (True, True),
        (False, False),
        (_CATALOG_KEY_UNSET, False),
    ],
    ids=["catalog-enabled", "catalog-disabled", "catalog-key-absent"],
)
def test_hub_deploy_without_flag_uses_catalog(
    hub_deploy_external_ip, catalog_external_ip, expected
):
    """Without a user flag the catalog value is still honoured."""
    run = hub_deploy_external_ip
    result, server_inputs = run(catalog_external_ip=catalog_external_ip)

    assert result.exit_code == 0, result.output
    assert server_inputs.external_ip is expected
    # No user override means no warning about a conflicting recommendation.
    assert "You set the external IP" not in result.output
    # The final login message must reflect the effective value, not the raw flag.
    assert ("VM Login Info" in result.output) is expected


@pytest.mark.parametrize(
    ("env_value", "catalog_external_ip", "expected"),
    [
        ("true", False, True),
        ("false", True, False),
    ],
    ids=["env-enables", "env-disables"],
)
def test_hub_deploy_env_var_overrides_catalog(
    hub_deploy_external_ip, env_value, catalog_external_ip, expected
):
    """``EWC_CLI_EXTERNAL_IP`` is applied after the catalog value."""
    run = hub_deploy_external_ip
    result, server_inputs = run(
        catalog_external_ip=catalog_external_ip,
        env={"EWC_CLI_EXTERNAL_IP": env_value},
    )

    assert result.exit_code == 0, result.output
    assert server_inputs.external_ip is expected


@pytest.mark.parametrize(
    ("args", "env_value", "expected"),
    [
        (("--no-external-ip",), "true", False),
        (("--external-ip",), "false", True),
    ],
    ids=["cli-disables-env-enables", "cli-enables-env-disables"],
)
def test_hub_deploy_explicit_flag_beats_env_var(
    hub_deploy_external_ip, args, env_value, expected
):
    """An explicit CLI flag has the highest override precedence."""
    run = hub_deploy_external_ip
    result, server_inputs = run(
        catalog_external_ip=not expected,
        args=args,
        env={"EWC_CLI_EXTERNAL_IP": env_value},
    )

    assert result.exit_code == 0, result.output
    assert server_inputs.external_ip is expected


# -----------------------------
# Temporary external IP
# -----------------------------
@pytest.fixture
def hub_deploy_temporary_ip(runner, tmp_path, monkeypatch):
    """Run ``hub deploy`` with mocked OpenStack/Ansible for temporary IP tests."""
    monkeypatch.delenv("EWC_CLI_EXTERNAL_IP", raising=False)
    monkeypatch.delenv("EWC_CLI_TEMPORARY_EXTERNAL_IP", raising=False)

    source_dir = tmp_path / "item-source"
    source_dir.mkdir()
    (source_dir / "playbook.yml").write_text("---\n")

    item = {
        "version": "1.0.0",
        "description": "Test item for temporary external IP",
        "sources": [str(source_dir)],
        "annotations": {
            "others": "EWCCLI-compatible",
            "technology": "Ansible Playbook",
        },
        "values": {
            "inputSpec": [],
            "osImageName": "Ubuntu-22.04",
            "pathToMainFile": "playbook.yml",
        },
        "ewccli": {},
    }

    with (
        patch("ewccli.commands.hub.hub_command.load_hub_items") as mock_load,
        patch("ewccli.commands.hub.hub_command.OpenstackBackend") as mock_backend,
        patch("ewccli.commands.hub.hub_command.create_server_command") as mock_create,
        patch(
            "ewccli.commands.hub.hub_command.run_ansible_playbook_item"
        ) as mock_ansible,
    ):
        mock_load.return_value = {"test-item": item}
        backend = mock_backend.return_value
        backend.connect.return_value = MagicMock()
        backend.add_external_ip.return_value = (
            ExternalIPResult(True, True),
            "Temporary external IP attached",
            "198.51.100.10",
        )
        backend.remove_external_ip.return_value = (
            ExternalIPResult(True, True),
            "Temporary external IP removed",
        )
        mock_ansible.return_value = (0, "OK")

        def run(
            *,
            catalog_external_ip=_CATALOG_KEY_UNSET,
            args=(),
            env=None,
            existing_external_ip=None,
            add_result=None,
            remove_result=None,
            ansible_result=(0, "OK"),
            ansible_side_effect=None,
        ):
            if catalog_external_ip is _CATALOG_KEY_UNSET:
                item["ewccli"] = {}
            else:
                item["ewccli"] = {"externalIP": catalog_external_ip}

            mock_create.return_value = (
                0,
                "OK",
                {
                    "internal_ip_machine": "10.0.0.5",
                    "external_ip_machine": existing_external_ip,
                    "normalized_image_name": "Ubuntu-22.04",
                    "server_info": {"id": "server-id", "name": "test-item"},
                },
            )
            if add_result is not None:
                backend.add_external_ip.return_value = add_result
            if remove_result is not None:
                backend.remove_external_ip.return_value = remove_result
            mock_ansible.return_value = ansible_result
            mock_ansible.side_effect = ansible_side_effect

            result = runner.invoke(
                cli, ["hub", "deploy", "test-item", *args], env=env or {}
            )
            server_inputs = (
                mock_create.call_args.kwargs["server_inputs"]
                if mock_create.call_args
                else None
            )
            mocks = SimpleNamespace(
                backend=backend,
                create=mock_create,
                ansible=mock_ansible,
            )
            return result, server_inputs, mocks

        yield run


def test_hub_deploy_help_exposes_temporary_external_ip_flag(runner):
    result = runner.invoke(cli, ["hub", "deploy", "--help"])

    assert result.exit_code == 0
    assert "--temporary-external-ip" in result.output


def test_temporary_external_ip_is_removed_after_ansible(hub_deploy_temporary_ip):
    result, server_inputs, mocks = hub_deploy_temporary_ip(
        args=("--temporary-external-ip",)
    )

    assert result.exit_code == 0, result.output
    assert server_inputs.external_ip is False
    assert server_inputs.temporary_external_ip is True
    mocks.backend.add_external_ip.assert_called_once()
    assert mocks.backend.add_external_ip.call_args.kwargs["federee"] == (
        Federee.EUMETSAT.value
    )
    assert mocks.ansible.call_args.kwargs["ip_machine"] == "198.51.100.10"
    mocks.backend.remove_external_ip.assert_called_once()
    assert (
        mocks.backend.remove_external_ip.call_args.kwargs["external_ip"]
        == "198.51.100.10"
    )
    assert "Temporary external IP removed" in result.output
    assert "ssh -i" in result.output
    assert "ubuntu@10.0.0.5" in result.output


def test_temporary_external_ip_overrides_catalog_external_ip(
    hub_deploy_temporary_ip,
):
    result, server_inputs, mocks = hub_deploy_temporary_ip(
        catalog_external_ip=True,
        args=("--temporary-external-ip",),
    )

    assert result.exit_code == 0, result.output
    assert server_inputs.external_ip is False
    assert server_inputs.temporary_external_ip is True
    assert "takes precedence" in result.output
    mocks.backend.add_external_ip.assert_called_once()


def test_temporary_external_ip_can_be_enabled_by_env_var(
    hub_deploy_temporary_ip,
):
    result, server_inputs, mocks = hub_deploy_temporary_ip(
        env={"EWC_CLI_TEMPORARY_EXTERNAL_IP": "true"}
    )

    assert result.exit_code == 0, result.output
    assert server_inputs.temporary_external_ip is True
    mocks.backend.add_external_ip.assert_called_once()


def test_temporary_external_ip_cleaned_up_when_ansible_fails(
    hub_deploy_temporary_ip,
):
    result, _, mocks = hub_deploy_temporary_ip(
        args=("--temporary-external-ip",),
        ansible_result=(1, "Ansible failed"),
    )

    assert result.exit_code == 1
    assert "Ansible failed" in result.output
    mocks.backend.remove_external_ip.assert_called_once()
    assert (
        mocks.backend.remove_external_ip.call_args.kwargs["external_ip"]
        == "198.51.100.10"
    )


def test_temporary_external_ip_cleaned_up_when_ansible_raises(
    hub_deploy_temporary_ip,
):
    result, _, mocks = hub_deploy_temporary_ip(
        args=("--temporary-external-ip",),
        ansible_side_effect=RuntimeError("ansible crashed"),
    )

    assert isinstance(result.exception, RuntimeError)
    assert "ansible crashed" in str(result.exception)
    mocks.backend.remove_external_ip.assert_called_once()


def test_temporary_external_ip_reuses_existing_external_ip(
    hub_deploy_temporary_ip,
):
    result, _, mocks = hub_deploy_temporary_ip(
        args=("--temporary-external-ip",),
        existing_external_ip="203.0.113.9",
    )

    assert result.exit_code == 0, result.output
    mocks.backend.add_external_ip.assert_not_called()
    mocks.backend.remove_external_ip.assert_not_called()
    assert mocks.ansible.call_args.kwargs["ip_machine"] == "203.0.113.9"
    assert "External IP already present" in result.output


def test_temporary_external_ip_conflicts_with_external_ip(
    hub_deploy_temporary_ip,
):
    result, server_inputs, mocks = hub_deploy_temporary_ip(
        args=("--external-ip", "--temporary-external-ip")
    )

    assert result.exit_code != 0
    assert "--temporary-external-ip cannot be combined with --external-ip" in (
        result.output
    )
    assert server_inputs is None
    mocks.create.assert_not_called()
    mocks.ansible.assert_not_called()


def test_temporary_external_ip_attach_failure_stops_ansible(
    hub_deploy_temporary_ip,
):
    result, _, mocks = hub_deploy_temporary_ip(
        args=("--temporary-external-ip",),
        add_result=(ExternalIPResult(False, False), "no quota", None),
    )

    assert result.exit_code == 1
    assert "no quota" in result.output
    mocks.ansible.assert_not_called()
    mocks.backend.remove_external_ip.assert_not_called()


def test_temporary_external_ip_cleanup_failure_is_reported(
    hub_deploy_temporary_ip,
):
    result, _, mocks = hub_deploy_temporary_ip(
        args=("--temporary-external-ip",),
        remove_result=(ExternalIPResult(False, False), "detach failed"),
    )

    assert result.exit_code == 1
    output = " ".join(result.output.split())
    assert "removed: detach failed" in output
    mocks.ansible.assert_called_once()


@pytest.mark.parametrize("version", ["1.0.0", "release/v1", "x/../../victim", "..\\victim"])
def test_deploy_encodes_cache_component(runner, tmp_path, monkeypatch, version):
    import yaml

    catalog = ewc_hub_config.EWC_CLI_HUB_ITEMS_PATH
    data = yaml.safe_load(catalog.read_text())
    data["spec"]["items"]["ssh-bastion-flavour"]["version"] = version
    catalog.write_text(yaml.safe_dump(data))
    root = tmp_path / "outputs"
    monkeypatch.setattr(ewc_hub_config, "EWC_CLI_DEFAULT_PATH_OUTPUTS", root)
    with patch("ewccli.commands.hub.hub_command.git_clone_item") as clone:
        clone.return_value = (1, "stop before deployment")
        runner.invoke(cli, ["hub", "deploy", "ssh-bastion-flavour", "--force"])
    kwargs = clone.call_args.kwargs
    repo_path = kwargs["repo_path"]
    cache = repo_path.parent
    assert cache.parent == root
    assert repo_path.name == "ssh-bastion-flavour"
    assert "\\" not in cache.name
    assert kwargs["ref"] == version
    assert kwargs["force"] is True
    if version == "1.0.0":
        assert cache.name == "ssh-bastion-flavour-1.0.0"


@pytest.mark.parametrize(
    "source",
    [
        "https://github.com/ewcloud/ssh-bastion-flavour/",
        "https://github.com/ewcloud/ssh-bastion-flavour.git/",
    ],
)
def test_deploy_trailing_slash_source_clones_into_repo_dir(
    runner, tmp_path, monkeypatch, source
):
    """A source accepted by classify_source is cloned into <cache>/<repo>."""
    import yaml

    catalog = ewc_hub_config.EWC_CLI_HUB_ITEMS_PATH
    data = yaml.safe_load(catalog.read_text())
    data["spec"]["items"]["ssh-bastion-flavour"]["sources"] = [source]
    catalog.write_text(yaml.safe_dump(data))
    root = tmp_path / "outputs"
    monkeypatch.setattr(ewc_hub_config, "EWC_CLI_DEFAULT_PATH_OUTPUTS", root)
    with patch("ewccli.commands.hub.hub_command.git_clone_item") as clone:
        clone.return_value = (1, "stop before deployment")
        runner.invoke(cli, ["hub", "deploy", "ssh-bastion-flavour"])
    kwargs = clone.call_args.kwargs
    assert kwargs["source"] == source
    assert kwargs["repo_path"] == (
        root / "ssh-bastion-flavour-1.0.0" / "ssh-bastion-flavour"
    )


def test_deploy_inaccessible_source_is_a_click_error(runner, tmp_path, monkeypatch):
    """An unreachable repository is reported as a CLI error, not a bare exit."""
    import ewccli.commands.hub.hub_backends as hub_backends

    monkeypatch.setattr(
        ewc_hub_config, "EWC_CLI_DEFAULT_PATH_OUTPUTS", tmp_path / "outputs"
    )
    monkeypatch.setattr(hub_backends, "check_github_repo_accessible", lambda s: False)
    with patch("ewccli.commands.hub.hub_command.create_server_command") as create:
        result = runner.invoke(cli, ["hub", "deploy", "ssh-bastion-flavour", "--force"])
    assert result.exit_code == 1
    # The rich error panel wraps lines; match a single word.
    assert "accessible" in result.output
    create.assert_not_called()
    assert not (tmp_path / "outputs").exists()


# -----------------------------
# Catalogue file paths are confined to the item directory (#231)
# -----------------------------
@pytest.fixture
def hub_deploy_local_item(runner, tmp_path):
    """Deploy a local-directory item with custom ``values``.

    Returns a helper ``run(values, args=())`` giving
    ``(result, create_server_mock, ansible_mock)``.
    """
    source_dir = tmp_path / "item-source"
    (source_dir / "playbooks").mkdir(parents=True)
    (source_dir / "playbooks" / "main.yml").write_text("---\n")
    (source_dir / "requirements.yml").write_text("---\n")
    outside = tmp_path / "outside.yml"
    outside.write_text("---\n")
    (source_dir / "escape.yml").symlink_to(outside)

    with (
        patch("ewccli.commands.hub.hub_command.load_hub_items") as mock_load,
        patch("ewccli.commands.hub.hub_command.OpenstackBackend") as mock_backend,
        patch("ewccli.commands.hub.hub_command.create_server_command") as mock_create,
        patch(
            "ewccli.commands.hub.hub_command.run_ansible_playbook_item"
        ) as mock_ansible,
    ):
        mock_backend.return_value.connect.return_value = MagicMock()
        mock_create.return_value = (
            0,
            "OK",
            {
                "internal_ip_machine": "10.0.0.5",
                "external_ip_machine": None,
                "normalized_image_name": "Ubuntu-22.04",
            },
        )
        mock_ansible.return_value = (0, "OK")

        def run(values, args=()):
            mock_load.return_value = {
                "test-item": {
                    "version": "1.0.0",
                    "description": "Test item for catalogue file paths",
                    "sources": [str(source_dir)],
                    "annotations": {
                        "others": "EWCCLI-compatible",
                        "technology": "Ansible Playbook",
                    },
                    "values": {"inputSpec": [], "osImageName": "Ubuntu-22.04", **values},
                    "ewccli": {},
                }
            }
            result = runner.invoke(cli, ["hub", "deploy", "test-item", *args])
            return result, mock_create, mock_ansible

        yield run, source_dir


@pytest.mark.parametrize(
    "key", ["pathToMainFile", "pathToRequirementsFile"]
)
@pytest.mark.parametrize(
    "value",
    ["../outside.yml", "playbooks/../../outside.yml", "/etc/passwd", "escape.yml", "", "a\0b"],
)
@pytest.mark.parametrize("dry_run", [False, True])
def test_item_file_outside_item_is_rejected(hub_deploy_local_item, key, value, dry_run):
    """Paths leaving the item are refused before any cloud resource is created."""
    run, _ = hub_deploy_local_item
    values = {"pathToMainFile": "playbooks/main.yml", key: value}
    result, create, ansible = run(values, args=("--dry-run",) if dry_run else ())
    assert result.exit_code == 1
    assert key in result.output
    create.assert_not_called()
    ansible.assert_not_called()


def test_missing_main_file_is_rejected_before_server(hub_deploy_local_item):
    run, _ = hub_deploy_local_item
    result, create, ansible = run({"pathToMainFile": "playbooks/missing.yml"})
    assert result.exit_code == 1
    assert "pathToMainFile" in result.output
    create.assert_not_called()


def test_unset_main_file_is_rejected_before_server(hub_deploy_local_item):
    run, _ = hub_deploy_local_item
    result, create, ansible = run({})
    assert result.exit_code == 1
    assert "pathToMainFile" in result.output
    create.assert_not_called()


@pytest.mark.parametrize(
    "values,main,requirements",
    [
        ({"pathToMainFile": "playbooks/main.yml"}, "playbooks/main.yml", "requirements.yml"),
        (
            {
                "pathToMainFile": "./playbooks/main.yml",
                "pathToRequirementsFile": "playbooks/../requirements.yml",
            },
            "playbooks/main.yml",
            "playbooks/../requirements.yml",
        ),
    ],
)
def test_nested_item_files_are_accepted(hub_deploy_local_item, values, main, requirements):
    run, source_dir = hub_deploy_local_item
    result, create, ansible = run(values)
    assert result.exit_code == 0, result.output
    create.assert_called_once()
    kwargs = ansible.call_args.kwargs
    assert kwargs["main_file_path"] == str(source_dir / main)
    assert kwargs["requirements_file_path"] == str(source_dir / requirements)


@pytest.mark.parametrize(
    "values",
    [
        {"version": "--upload-pack=touch INJECTED"},
        {"sources": ["https://github.com/ewcloud/.."]},
        {"values": {"inputSpec": [], "pathToMainFile": "../outside.yml"}},
    ],
    ids=["option-ref", "repo-name", "main-file"],
)
def test_dry_run_rejects_invalid_catalogue_values(runner, tmp_path, monkeypatch, values):
    """--dry-run reports the error a real deployment would raise."""
    import yaml

    import ewccli.commands.hub.hub_backends as hub_backends

    catalog = ewc_hub_config.EWC_CLI_HUB_ITEMS_PATH
    data = yaml.safe_load(catalog.read_text())
    data["spec"]["items"]["ssh-bastion-flavour"].update(values)
    catalog.write_text(yaml.safe_dump(data))
    root = tmp_path / "outputs"
    monkeypatch.setattr(ewc_hub_config, "EWC_CLI_DEFAULT_PATH_OUTPUTS", root)
    monkeypatch.setattr(
        hub_backends,
        "check_github_repo_accessible",
        lambda source: pytest.fail("network check called"),
    )

    result = runner.invoke(cli, ["hub", "deploy", "ssh-bastion-flavour", "--dry-run"])

    assert result.exit_code == 1, result.output
    assert "Dry run: skipping OpenStack" not in result.output
    assert not root.exists()


# -----------------------------
# Issue #231 reproduction
# -----------------------------
def test_issue_231_force_deploy_cannot_delete_outside_outputs(
    runner, tmp_path, monkeypatch
):
    """`ewc hub --path-to-catalog <catalogue> deploy <item> --force` with a
    traversing version leaves the victim directory alone and creates no VM.
    """
    import yaml

    import ewccli.commands.hub.hub_backends as hub_backends

    root = tmp_path / "home" / ".ewccli" / "outputs"
    monkeypatch.setattr(ewc_hub_config, "EWC_CLI_DEFAULT_PATH_OUTPUTS", root)
    version = "1.0.0/../../../victim"
    repo = "ssh-bastion-flavour"

    # Before the fix, the clone path was built by string concatenation and
    # resolved to <tmp>/home/victim/<repo>, which --force deleted.
    victim = Path(f"{root}/{repo}-{version}/{repo}").resolve()
    assert victim == tmp_path / "home" / "victim" / repo
    victim.mkdir(parents=True)
    (victim / "keep.txt").write_text("unrelated data")

    catalogue = tmp_path / "custom_catalog.yaml"
    catalogue.write_text(
        yaml.safe_dump(
            {
                "spec": {
                    "items": {
                        repo: {
                            "version": version,
                            "sources": [f"https://github.com/ewcloud/{repo}"],
                            "annotations": {
                                "others": "EWCCLI-compatible",
                                "technology": "Ansible Playbook",
                            },
                            "values": {
                                "inputSpec": [],
                                "pathToMainFile": "playbook.yml",
                            },
                            "ewccli": {},
                        }
                    }
                }
            }
        )
    )
    monkeypatch.setattr(hub_backends, "check_github_repo_accessible", lambda s: True)

    with (
        patch(
            "ewccli.commands.hub.hub_backends.run_command_from_host",
            side_effect=AssertionError("git must not run"),
        ),
        patch("ewccli.commands.hub.hub_command.create_server_command") as create,
    ):
        result = runner.invoke(
            cli,
            ["hub", "--path-to-catalog", str(catalogue), "deploy", repo, "--force"],
        )

    assert result.exit_code == 1, result.output
    assert "Invalid Git ref" in result.output
    create.assert_not_called()
    assert (victim / "keep.txt").read_text() == "unrelated data"
    assert sorted(p.name for p in victim.parent.rglob("*")) == sorted([repo, "keep.txt"])
    assert not root.exists()


def test_hub_deploy_reads_str_item_inputs_literally(runner, tmp_path, monkeypatch):
    """Regression for #259: ``str`` inputs such as ``8080`` or ``no`` must reach
    Ansible as strings instead of failing type validation as int/bool."""
    monkeypatch.delenv("EWC_CLI_ITEM_INPUTS", raising=False)

    source_dir = tmp_path / "item-source"
    source_dir.mkdir()
    (source_dir / "playbook.yml").write_text("---\n")

    item = {
        "version": "1.0.0",
        "description": "Test item with str inputs",
        "sources": [str(source_dir)],
        "annotations": {
            "others": "EWCCLI-compatible",
            "technology": "Ansible Playbook",
        },
        "values": {
            "inputSpec": [
                {"name": "port", "type": "str"},
                {"name": "wipe", "type": "str"},
            ],
            "osImageName": "Ubuntu-22.04",
            "pathToMainFile": "playbook.yml",
        },
        "ewccli": {},
    }

    with (
        patch("ewccli.commands.hub.hub_command.load_hub_items") as mock_load,
        patch("ewccli.commands.hub.hub_command.OpenstackBackend") as mock_backend,
        patch("ewccli.commands.hub.hub_command.create_server_command") as mock_create,
        patch(
            "ewccli.commands.hub.hub_command.run_ansible_playbook_item"
        ) as mock_ansible,
    ):
        mock_load.return_value = {"test-item": item}
        mock_backend.return_value.connect.return_value = MagicMock()
        mock_create.return_value = (
            0,
            "OK",
            {
                "internal_ip_machine": "10.0.0.5",
                "external_ip_machine": None,
                "normalized_image_name": "Ubuntu-22.04",
            },
        )
        mock_ansible.return_value = (0, "OK")

        result = runner.invoke(
            cli,
            [
                "hub",
                "deploy",
                "test-item",
                "--item-inputs",
                "port=8080",
                "--item-inputs",
                "wipe=no",
            ],
        )

    assert result.exit_code == 0, result.output
    assert "Invalid input types" not in result.output
    assert mock_ansible.call_args.kwargs["item_inputs"] == {
        "port": "8080",
        "wipe": "no",
    }
