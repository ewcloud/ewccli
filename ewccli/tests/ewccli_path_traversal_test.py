#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""SEC-04 regression tests: item/version-derived paths stay confined."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from ewccli.commands.hub import hub_backends
from ewccli.commands.hub.path_security import (
    UnsafePathComponentError,
    build_item_output_path,
    confined_path,
    confined_relative_path,
    validate_path_component,
)
from ewccli.configuration import config as ewc_hub_config
from ewccli.ewccli import cli


# ---------------------------------------------------------------------------
# validators
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "",
        None,
        ".",
        "..",
        "../evil",
        "item/../evil",
        "item/evil",
        "/absolute/path",
        "..\\evil",
        "item\x00evil",
        "-ooption",
        "$(touch injected)",
        "item;touch injected",
    ],
)
def test_validate_path_component_rejects_traversal_and_injection(value):
    """No separator, dot-component, absolute path or null byte is accepted."""
    with pytest.raises(UnsafePathComponentError):
        validate_path_component(value, "item name")


@pytest.mark.parametrize(
    "value",
    [
        "ssh-bastion-flavour",
        "1.0.0",
        "v1.2.3-rc1+build",
        "repo.git",
        "A_b-9",
    ],
)
def test_validate_path_component_accepts_realistic_names(value):
    """Names used by the community hub remain valid."""
    assert validate_path_component(value, "item name") == value


def test_confined_path_stays_inside_base(tmp_path):
    """A valid component resolves to a path directly below the base."""
    result = confined_path(tmp_path, "item-1.0.0")

    assert result.is_relative_to(tmp_path.resolve())
    assert result.name == "item-1.0.0"


def test_confined_path_rejects_symlink_escape(tmp_path):
    """Containment is checked after resolution, so symlinks cannot escape."""
    outside = tmp_path.parent / "outside"
    outside.mkdir()
    (outside / "escape").mkdir()
    (tmp_path / "link").symlink_to(outside / "escape", target_is_directory=True)

    with pytest.raises(UnsafePathComponentError):
        confined_path(tmp_path, "link")


def test_build_item_output_path_is_confined(tmp_path):
    """The generated clone directory stays under the configured outputs dir."""
    result = build_item_output_path(tmp_path, "ssh-bastion-flavour", "1.0.0")

    assert result.is_relative_to(tmp_path.resolve())
    assert result.name == "ssh-bastion-flavour-1.0.0"


@pytest.mark.parametrize(
    ("item", "version"),
    [
        ("../evil", "1.0.0"),
        ("item", "../evil"),
        ("item", "/absolute"),
        ("item", "v1\x00evil"),
        ("item/evil", "1.0.0"),
    ],
)
def test_build_item_output_path_rejects_traversal(tmp_path, item, version):
    """Either component can smuggle a path escape; both are rejected."""
    with pytest.raises(UnsafePathComponentError):
        build_item_output_path(tmp_path, item, version)


def test_confined_relative_path_accepts_nested_catalog_paths(tmp_path):
    """Playbook paths such as ``playbooks/item/main.yml`` are legitimate."""
    result = confined_relative_path(tmp_path, "playbooks/item/main.yml")

    assert result.is_relative_to(tmp_path.resolve())
    assert result == tmp_path.resolve() / "playbooks/item/main.yml"


@pytest.mark.parametrize(
    "relative",
    ["../../etc/passwd", "/etc/passwd", "playbooks/../main.yml", "main\x00.yml"],
)
def test_confined_relative_path_rejects_escape(tmp_path, relative):
    """Catalog playbook paths cannot climb out of the item directory."""
    with pytest.raises(UnsafePathComponentError):
        confined_relative_path(tmp_path, relative)


# ---------------------------------------------------------------------------
# backend helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def skip_http_accessibility_check(monkeypatch):
    """SEC-03 already covers argv handling; no network is needed here."""
    monkeypatch.setattr(
        hub_backends, "check_github_repo_accessible", lambda _source: True
    )


def test_git_clone_rejects_traversal_repository_name(tmp_path, monkeypatch):
    """A repository name from the source URL cannot escape command_path."""
    monkeypatch.setattr(
        hub_backends, "run_command_from_host", lambda **_kwargs: (0, "")
    )
    outside = tmp_path.parent

    return_code, message = hub_backends.git_clone_item(
        source="https://github.com/org/repo",
        repo_name="../outside",
        command_path=str(tmp_path / "outputs"),
    )

    assert return_code != 0
    assert "repository name" in message
    assert "outside" not in message.split(":", 1)[-1]
    assert not list(outside.glob("outputs"))


def test_run_ansible_item_rejects_traversal_item(tmp_path, monkeypatch):
    """The inventory filename is not allowed to escape the working dir."""
    monkeypatch.setattr(
        hub_backends.ansible_backend,
        "install_ansible_roles",
        lambda **_kwargs: (0, ""),
    )
    monkeypatch.setattr(
        hub_backends.ansible_backend,
        "run_ansible_live",
        lambda **_kwargs: 0,
    )
    outside = tmp_path.parent
    before = set(outside.glob("hosts-*.ini"))

    return_code = hub_backends.run_ansible_item(
        item="../outside",
        item_inputs=None,
        server_name="server",
        ip_machine="",
        username="cloud-user",
        main_file_path=str(tmp_path / "main.yml"),
        requirements_file_path=str(tmp_path / "requirements.yml"),
        working_directory_path=str(tmp_path / "work"),
        ssh_private_key_path=str(tmp_path / "key"),
    )

    assert return_code == 1
    assert set(outside.glob("hosts-*.ini")) == before


def test_run_post_ansible_operations_rejects_traversal_item(tmp_path):
    """The post-run inventory helper fails closed on a malicious item name."""
    with pytest.raises(UnsafePathComponentError):
        hub_backends.run_post_ansible_operations(
            item="../outside",
            command_path=str(tmp_path / "outputs"),
            repo_name="repo",
            server_name="server",
            internal_ip_machine="10.0.0.1",
        )


# ---------------------------------------------------------------------------
# CLI level
# ---------------------------------------------------------------------------


@pytest.fixture
def hermetic_hub(monkeypatch, tmp_path):
    """Run ``hub deploy`` against an isolated catalogue and capture git calls."""
    monkeypatch.delenv("EWC_CLI_HUB_ITEM", raising=False)
    monkeypatch.delenv("EWC_CLI_PATH_TO_CATALOGUE", raising=False)

    profile = SimpleNamespace(
        profile="test-profile",
        tenant_name="test-tenant",
        federee="EUMETSAT",
        region="ECIS-R1",
        application_credential_id="fake-id",
        application_credential_secret="fake-secret",
        ssh_public_key_path="/tmp/id_rsa.pub",
        ssh_private_key_path="/tmp/id_rsa",
    )
    catalog = tmp_path / "items.yaml"

    def write_catalog(item_name, version):
        catalog.write_text(
            "spec:\n"
            "  items:\n"
            f"    '{item_name}':\n"
            f'      version: "{version}"\n'
            "      sources:\n"
            "        - https://github.com/ewcloud/repo\n"
            "      annotations:\n"
            "        others: EWCCLI-compatible\n"
            "        technology: Ansible Playbook\n"
            "      values:\n"
            "        inputSpec: []\n"
            "      ewccli: {}\n"
        )

    with (
        patch(
            "ewccli.commands.hub.hub_command.ProfileStore.load",
            return_value=profile,
        ),
        patch("ewccli.commands.hub.hub_command.check_user_ssh_keys"),
        patch("ewccli.commands.commons.download_items"),
        patch("ewccli.commands.hub.hub_command.download_items"),
        patch(
            "ewccli.commands.hub.hub_command.OpenstackBackend"
        ) as openstack_backend,
        patch("ewccli.commands.hub.hub_command.git_clone_item") as clone,
    ):
        openstack_backend.return_value.connect.return_value = MagicMock()
        clone.return_value = (0, "dry run")
        yield CliRunner(), catalog, clone, write_catalog


def test_cli_rejects_traversal_item_before_building_any_path(hermetic_hub):
    """A malicious item name is refused before git_clone_item is reached."""
    runner, catalog, clone, write_catalog = hermetic_hub
    write_catalog("../evil", "1.0.0")

    result = runner.invoke(
        cli,
        [
            "hub",
            "--path-to-catalog",
            str(catalog),
            "deploy",
            "../evil",
            "--dry-run",
        ],
    )

    assert result.exit_code != 0
    assert "item name" in result.output
    assert not clone.called


def test_cli_rejects_traversal_version_before_building_any_path(hermetic_hub):
    """A malicious catalog version is refused before any path is generated."""
    runner, catalog, clone, write_catalog = hermetic_hub
    write_catalog("safe-item", "../../pwned")

    result = runner.invoke(
        cli,
        [
            "hub",
            "--path-to-catalog",
            str(catalog),
            "deploy",
            "safe-item",
            "--dry-run",
        ],
    )

    assert result.exit_code != 0
    assert "item version" in result.output
    assert not clone.called


def test_cli_generated_clone_path_stays_inside_outputs(hermetic_hub, tmp_path):
    """For a valid item the clone directory is confined to the outputs dir."""
    runner, catalog, clone, write_catalog = hermetic_hub
    write_catalog("safe-item", "1.0.0")
    outputs = tmp_path / "outputs"
    with patch.object(ewc_hub_config, "EWC_CLI_DEFAULT_PATH_OUTPUTS", outputs):
        result = runner.invoke(
            cli,
            [
                "hub",
                "--path-to-catalog",
                str(catalog),
                "deploy",
                "safe-item",
                "--dry-run",
            ],
        )

    assert result.exit_code == 0, result.output
    clone.assert_called_once()
    command_path = Path(clone.call_args.kwargs["command_path"]).resolve()
    assert command_path.is_relative_to(outputs.resolve())
    assert command_path.name == "safe-item-1.0.0"
