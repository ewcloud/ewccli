#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


import pytest
from types import SimpleNamespace
from unittest.mock import MagicMock
from unittest.mock import ANY

import openstack

import ewccli.backends.openstack.backend_ostack as backend_module
from ewccli.backends.openstack.backend_ostack import OpenstackBackend
from ewccli.backends.openstack.backend_ostack import ExtraVolumesResult
from ewccli.enums import Federee


@pytest.fixture
def backend():
    """Create OpenstackBackend instance without running __init__."""
    return OpenstackBackend.__new__(OpenstackBackend)


@pytest.fixture
def fake_conn():
    """Mocked OpenStack connection."""
    conn = SimpleNamespace()
    conn.block_storage = MagicMock()
    return conn


def make_volume(name="vol1", status="available", metadata=None):
    return SimpleNamespace(
        name=name,
        status=status,
        metadata=metadata or {},
    )


def test_list_volumes_default_metadata(backend, fake_conn):
    vol1 = make_volume("v1", metadata={"ewccli": "true"})
    vol2 = make_volume("v2", metadata={"ewccli": "false"})

    fake_conn.block_storage.volumes.return_value = [vol1]

    result = backend.list_volumes(fake_conn)

    fake_conn.block_storage.volumes.assert_called_once_with(
        details=True,
        metadata={"ewccli": "true"},
    )

    assert result == [vol1]


def test_create_volumes_dry_run(backend, fake_conn):
    res, vols, msg = backend.create_volumes(
        conn=fake_conn,
        base_name="server1",
        volume_sizes=(10, 20),
        dry_run=True,
    )

    assert isinstance(res, ExtraVolumesResult)
    assert res.success is True
    assert res.changed is False
    assert vols == []
    assert "Dry Run" in msg


def test_create_volumes_success(backend, fake_conn):
    # Mock create_volume → returns fake volume objects
    created = [
        make_volume("vol1", status="creating"),
        make_volume("vol2", status="creating"),
    ]
    fake_conn.block_storage.create_volume.side_effect = created

    # Mock wait_for_status → returns ready volumes
    ready = [
        make_volume("vol1", status="available"),
        make_volume("vol2", status="available"),
    ]
    fake_conn.block_storage.wait_for_status.side_effect = ready

    res, vols, msg = backend.create_volumes(
        conn=fake_conn,
        base_name="server1",
        volume_sizes=(10, 20),
        metadata={"custom": "yes"},
    )

    assert res.success is True
    assert res.changed is True
    assert len(vols) == 2
    assert vols[0].status == "available"
    assert "Successfully created" in msg

    # Metadata merged correctly
    fake_conn.block_storage.create_volume.assert_any_call(
        size=10,
        name=ANY,
        volume_type=None,
        metadata={
            "ewccli": "true",
            "server_name": "server1",
            "custom": "yes",
        },
    )


def test_delete_volumes_dry_run(backend, fake_conn):
    vol = make_volume("vol1", metadata={"ewccli": "true"})
    fake_conn.block_storage.volumes.return_value = [vol]

    res, deleted, msg = backend.delete_volumes(
        conn=fake_conn,
        dry_run=True,
    )

    assert res.success is True
    assert res.changed is False
    assert deleted == []
    assert "Dry Run" in msg


def test_delete_volumes_success(backend, fake_conn):
    vol = make_volume("vol1", metadata={"ewccli": "true"})
    fake_conn.block_storage.volumes.return_value = [vol]

    res, deleted, msg = backend.delete_volumes(
        conn=fake_conn,
        base_name="server1",
    )

    fake_conn.block_storage.delete_volume.assert_called_once_with(
        vol, ignore_missing=True
    )
    fake_conn.block_storage.wait_for_delete.assert_called_once()

    assert res.success is True
    assert res.changed is True
    assert deleted == [vol]
    assert "Deleted 1 volumes" in msg


def test_delete_volumes_failure(backend, fake_conn):
    vol = make_volume("vol1", metadata={"ewccli": "true"})
    fake_conn.block_storage.volumes.return_value = [vol]

    # First attempt fails, second attempt fails → error recorded
    fake_conn.block_storage.delete_volume.side_effect = Exception("boom")

    res, deleted, msg = backend.delete_volumes(
        conn=fake_conn,
        attempts=2,
        retry_delay_s=0,
    )

    assert res.success is False
    assert res.changed is False
    assert deleted == []
    assert "failed" in msg


#############################################################
# External IP (issue #194)
#############################################################


def make_network(name, network_id, is_router_external=False):
    return SimpleNamespace(
        name=name,
        id=network_id,
        is_router_external=is_router_external,
    )


def make_fip(fip_id, address, network_id, status="DOWN", port_id=None):
    return SimpleNamespace(
        id=fip_id,
        floating_ip_address=address,
        floating_network_id=network_id,
        status=status,
        port_id=port_id,
    )


def make_port(port_id, network_id):
    return SimpleNamespace(id=port_id, network_id=network_id)


class FakeServer(SimpleNamespace):
    """Mimic openstack Server (a dict subclass) for attribute + item access."""

    def __contains__(self, key):
        return key in self.__dict__

    def __getitem__(self, key):
        return self.__dict__[key]


def make_server(name="vm1", server_id="server-id", addresses=None):
    return FakeServer(
        name=name,
        id=server_id,
        addresses=addresses or {},
    )


def test_resolve_external_network_configured_name(backend, fake_conn):
    external = make_network("external", "ext-id", is_router_external=True)
    fake_conn.network = MagicMock()
    fake_conn.network.find_network.return_value = external

    result = backend._resolve_external_network(fake_conn, "EUMETSAT")

    assert result.name == "external"
    fake_conn.network.find_network.assert_called_once_with("external")
    fake_conn.network.networks.assert_not_called()


def test_resolve_external_network_skips_manila(backend, fake_conn):
    # Configured network not visible in the tenant project.
    manila = make_network("manila", "manila-id", is_router_external=True)
    external = make_network("external", "ext-id", is_router_external=True)
    fake_conn.network = MagicMock()
    fake_conn.network.find_network.return_value = None
    fake_conn.network.networks.return_value = iter([manila, external])

    result = backend._resolve_external_network(fake_conn, "EUMETSAT")

    # The manila network is external-marked but must never be selected.
    assert result.name == "external"


def test_resolve_external_network_not_found(backend, fake_conn):
    manila = make_network("manila", "manila-id", is_router_external=True)
    fake_conn.network = MagicMock()
    fake_conn.network.find_network.return_value = None
    fake_conn.network.networks.return_value = iter([manila])

    with pytest.raises(openstack.exceptions.NotFoundException):
        backend._resolve_external_network(fake_conn, "EUMETSAT")


def test_get_server_port_selects_private_network(backend, fake_conn):
    private_net = make_network("private", "private-id")
    manila_net = make_network("manila-network", "manila-id")
    private_port = make_port("port-private", "private-id")
    manila_port = make_port("port-manila", "manila-id")

    fake_conn.network = MagicMock()
    fake_conn.network.find_network.side_effect = [private_net, manila_net]
    fake_conn.network.ports.return_value = iter([manila_port, private_port])

    server = SimpleNamespace(name="vm1", id="server-id")

    result = backend._get_server_port(
        conn=fake_conn, server=server, network_name="private"
    )

    # The port of the private network must be selected, not the first one.
    assert result.id == "port-private"


def test_add_external_ip_reuses_fip_from_external_network_only(backend, fake_conn):
    external = make_network("external", "ext-id", is_router_external=True)
    private_net = make_network("private", "private-id")
    fip = make_fip("fip-1", "199.195.57.96", "ext-id")
    private_port = make_port("port-private", "private-id")

    fake_conn.network = MagicMock()
    # find_network: first for the external network, then for the private one.
    fake_conn.network.find_network.side_effect = [external, private_net]
    fake_conn.network.ips.return_value = iter([fip])
    fake_conn.network.ports.return_value = iter([private_port])
    fake_conn.network.update_ip.return_value = make_fip(
        "fip-1", "199.195.57.96", "ext-id", status="ACTIVE", port_id="port-private"
    )

    server = make_server(
        addresses={"private": [{"OS-EXT-IPS:type": "fixed", "addr": "10.0.0.5"}]}
    )

    result, message, ip = backend.add_external_ip(
        conn=fake_conn, server=server, federee="EUMETSAT"
    )

    assert result.success is True
    assert ip is fip

    # The DOWN floating IPs must be filtered by the external network id.
    fake_conn.network.ips.assert_called_once_with(
        status="DOWN", floating_network_id="ext-id"
    )
    # The FIP must be attached to the private network port.
    fake_conn.network.update_ip.assert_called_once_with(fip, port_id="port-private")


def test_add_external_ip_fails_when_not_associated(backend, fake_conn):
    external = make_network("external", "ext-id", is_router_external=True)
    private_net = make_network("private", "private-id")
    fip = make_fip("fip-1", "199.195.57.96", "ext-id")
    private_port = make_port("port-private", "private-id")

    fake_conn.network = MagicMock()
    fake_conn.network.find_network.side_effect = [external, private_net]
    fake_conn.network.ips.return_value = iter([fip])
    fake_conn.network.ports.return_value = iter([private_port])
    # update_ip returns a FIP still not associated to any port.
    fake_conn.network.update_ip.return_value = make_fip(
        "fip-1", "199.195.57.96", "ext-id", status="DOWN", port_id=None
    )

    server = make_server(
        addresses={"private": [{"OS-EXT-IPS:type": "fixed", "addr": "10.0.0.5"}]}
    )

    result, message, ip = backend.add_external_ip(
        conn=fake_conn, server=server, federee="EUMETSAT"
    )

    assert result.success is False
    assert ip is None
    assert "not associated" in message


#############################################################
#############################################################


def test_ssh_key_matches_openstack_true(tmp_path, backend):
    """
    Test that matching keys return True.
    """

    key = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDtestkey user@test"

    pub_file = tmp_path / "id_rsa.pub"
    pub_file.write_text(key)

    keypair = SimpleNamespace(public_key=key)

    result = backend.ssh_key_matches_openstack(
        public_key_path=str(pub_file),
        keypair=keypair,
    )

    assert result is True


def test_ssh_key_matches_openstack_false(tmp_path, backend):
    """
    Test that different keys return False.
    """

    local_key = "ssh-rsa AAAAB3NzaLOCALKEY user@test"
    cloud_key = "ssh-rsa AAAAB3NzaCLOUDKEY user@test"

    pub_file = tmp_path / "id_rsa.pub"
    pub_file.write_text(local_key)

    keypair = SimpleNamespace(public_key=cloud_key)

    result = backend.ssh_key_matches_openstack(
        public_key_path=str(pub_file),
        keypair=keypair,
    )

    assert result is False


def test_ssh_key_matches_openstack_missing_file(tmp_path, backend):
    """
    Test that missing public key file raises ValueError.
    """

    missing_path = tmp_path / "missing.pub"

    keypair = SimpleNamespace(public_key="ssh-rsa AAAATESTKEY")

    with pytest.raises(ValueError):
        backend.ssh_key_matches_openstack(
            public_key_path=str(missing_path),
            keypair=keypair,
        )


def test_ssh_key_comment_ignored(tmp_path, backend):
    """
    Test that comments at the end of the key are ignored.
    """

    local_key = "ssh-rsa AAAATESTKEY local@machine"
    cloud_key = "ssh-rsa AAAATESTKEY cloud@server"

    pub_file = tmp_path / "id_rsa.pub"
    pub_file.write_text(local_key)

    keypair = SimpleNamespace(public_key=cloud_key)

    result = backend.ssh_key_matches_openstack(
        public_key_path=str(pub_file),
        keypair=keypair,
    )

    assert result is True


#############################################################
# Hardened OpenStack operations (BUG-02)
#############################################################


def test_delete_server_waits_with_bounded_timeout(backend, monkeypatch):
    conn = MagicMock()
    server = SimpleNamespace(
        name="vm1", id="server-id", metadata={"deployed": "ewccli"}
    )
    conn.get_server.return_value = server
    monkeypatch.setattr(
        backend_module.time,
        "sleep",
        lambda *_: pytest.fail("delete_server must not use a fixed sleep"),
    )

    result, message = backend.delete_server(conn, "vm1", wait_time_s=42)

    assert result.success is True
    assert "deleted successfully" in message
    conn.compute.delete_server.assert_called_once_with(server)
    conn.compute.wait_for_delete.assert_called_once_with(server, wait=42)


def test_delete_server_reports_timeout(backend):
    conn = MagicMock()
    conn.get_server.return_value = SimpleNamespace(
        name="vm1", id="server-id", metadata={"deployed": "ewccli"}
    )
    conn.compute.wait_for_delete.side_effect = openstack.exceptions.ResourceTimeout(
        "timeout"
    )

    result, message = backend.delete_server(conn, "vm1")

    assert result.success is False
    assert result.failures == 1
    assert "ResourceTimeout/delete (vm1)" in message


def test_remove_external_ip_without_port_returns_error(backend):
    conn = MagicMock()
    conn.network.ports.return_value = []

    result, message = backend.remove_external_ip(
        conn, make_server(), external_ip="1.2.3.4"
    )

    assert result.success is False
    assert "No port found" in message
    conn.network.update_ip.assert_not_called()


def test_remove_external_ip_without_matching_fip_returns_error(backend):
    conn = MagicMock()
    conn.network.ports.return_value = [make_port("port-id", "network-id")]
    conn.network.ips.return_value = [
        make_fip("fip-id", "9.9.9.9", "ext-id", port_id="port-id")
    ]

    result, message = backend.remove_external_ip(
        conn, make_server(), external_ip="1.2.3.4"
    )

    assert result.success is False
    assert "No floating IP (1.2.3.4)" in message
    conn.network.update_ip.assert_not_called()
    conn.network.delete_ip.assert_not_called()


def test_get_server_port_rejects_unknown_network(backend):
    conn = MagicMock()
    conn.network.find_network.return_value = None
    conn.network.ports.return_value = [make_port("port-id", "network-id")]

    with pytest.raises(openstack.exceptions.NotFoundException, match="private"):
        backend._get_server_port(conn, make_server(), "private")


def test_get_server_port_rejects_port_on_other_network(backend):
    conn = MagicMock()
    conn.network.find_network.return_value = make_network("private", "private-id")
    conn.network.ports.return_value = [make_port("port-id", "other-id")]

    with pytest.raises(openstack.exceptions.NotFoundException, match="No port"):
        backend._get_server_port(conn, make_server(), "private")


def test_add_external_ip_without_private_network_returns_error(backend, monkeypatch):
    monkeypatch.setattr(
        backend,
        "list_networks",
        lambda conn: iter([make_network("public", "public-id")]),
    )
    conn = MagicMock()
    server = make_server(addresses={"public": [{"addr": "10.0.0.5"}]})

    result, message, ip = backend.add_external_ip(conn, server, Federee.ECMWF.value)

    assert result.success is False
    assert "No network matching 'private'" in message
    assert ip is None
    conn.network.create_ip.assert_not_called()


def test_unknown_flavour_lists_available_flavours_in_message(backend):
    conn = MagicMock()
    conn.compute.find_image.return_value = SimpleNamespace(name="Ubuntu")
    conn.compute.find_flavor.return_value = None
    conn.compute.flavors.return_value = [
        SimpleNamespace(name="m1.tiny", id="1", vcpus=1, ram=1024)
    ]

    valid, message = backend.check_server_inputs(
        conn=conn,
        federee=Federee.EUMETSAT.value,
        region="WAW3-1",
        image_name="Ubuntu",
        flavour_name="missing-flavour",
    )

    assert valid is False
    assert "Unknown flavour (missing-flavour)" in message
    assert "m1.tiny" in message
    assert "debug logs" not in message


def test_get_project_id_handles_sdk_exception(backend):
    class BrokenConnection:
        @property
        def current_project_id(self):
            raise openstack.exceptions.SDKException("auth failed")

        authenticator = None

    assert backend.get_project_id(BrokenConnection()) is None


#############################################################
# Keypair helper API (BUG-03)
#############################################################


def test_ssh_key_matches_openstack_can_be_called_on_class(tmp_path):
    """The helper is a static method and needs no backend instance."""
    key = "ssh-rsa AAAATESTKEY user@test"
    pub_file = tmp_path / "id_rsa.pub"
    pub_file.write_text(key)

    result = OpenstackBackend.ssh_key_matches_openstack(
        public_key_path=str(pub_file),
        keypair=SimpleNamespace(public_key=key),
    )

    assert result is True


def test_create_keypair_reuses_matching_existing_key(backend, tmp_path):
    """create_keypair must pass the file path, not the connection, as self."""
    key = "ssh-rsa AAAATESTKEY user@test"
    pub_file = tmp_path / "id_rsa.pub"
    pub_file.write_text(key + "\n")

    conn = MagicMock()
    conn.compute.find_keypair.return_value = SimpleNamespace(public_key=key)

    result, message = backend.create_keypair(conn, "mykey", str(pub_file))

    assert result.success is True
    assert "already exists" in message
    conn.compute.create_keypair.assert_not_called()
