#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""CLI-level end-to-end tests for sensitive hub item inputs (S-04).

These tests drive the real ``ewc hub deploy`` Click command.  Only the external
systems (catalogue download, OpenStack and ansible-runner) are replaced with
hermetic fakes: the secret resolution, missing-input checks and ``--extra-vars``
construction all run exactly as they do in production.
"""

import json
import shlex
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from ewccli.backends.ansible.backend_ansible import AnsibleBackend
from ewccli.commands.hub import hub_backends
from ewccli.ewccli import cli
from ewccli.enums import Federee, Region
from ewccli.profile import ProfileStore


ITEM_NAME = "secret-test-item"
SECRET_INPUT = "bucket_logs_secret_key"
SECRET_ENV_NAME = "EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY"
SECRET_VALUE = "cli-e2e-secret-value"
CATALOG_SECRET_DEFAULT = "catalog-default-secret"
PLAIN_INPUT = "tenancy_name"
PLAIN_VALUE = "test-tenancy"
SECRET_LOOKUP = "{{ lookup('env', 'EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY') }}"


class FakeProfile(SimpleNamespace):
    def get(self, key, default=None):
        return getattr(self, key, default)

    def __getitem__(self, key):
        return getattr(self, key)


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def secret_deploy(runner, tmp_path, monkeypatch):
    """Return a helper invoking ``hub deploy`` against a hermetic secret item.

    The helper exposes ``invoke()`` and ``captured``; after a successful deploy
    ``captured["backend"]`` holds the kwargs passed to ``AnsibleBackend`` and
    ``captured["args_content"]`` holds the ansible-runner ``args`` file as it was
    written by the CLI.
    """
    for env_name in (
        "EWC_CLI_ITEM_INPUTS",
        "EWC_CLI_DRY_RUN",
        "EWC_CLI_FORCE",
        "EWC_CLI_PATH_TO_CATALOGUE",
        "EWC_CLI_EXTERNAL_IP",
        "EWC_CLI_LOGIN_PROFILE",
        SECRET_ENV_NAME,
    ):
        monkeypatch.delenv(env_name, raising=False)

    fake_profile = FakeProfile(
        profile="test-profile",
        auth_url="http://fake-auth-url",
        application_credential_id="fake-id",
        application_credential_secret="fake-secret",
        tenant_name="test-tenant",
        federee=Federee.EUMETSAT.value,
        region=Region.R1.value,
        ssh_public_key_path="/tmp/fake-id_rsa.pub",
        ssh_private_key_path="/tmp/fake-id_rsa",
    )
    monkeypatch.setattr(ProfileStore, "load", lambda self, name: fake_profile)

    source_dir = tmp_path / "item-source"
    source_dir.mkdir()
    (source_dir / "playbook.yml").write_text("---\n")

    items = {}

    def make_item(*, secret_default=None):
        secret_spec = {"name": SECRET_INPUT, "type": "str", "sensitive": True}
        if secret_default is not None:
            secret_spec["default"] = secret_default
        return {
            "version": "1.0.0",
            "description": "Hermetic item with a declared secret",
            "sources": [str(source_dir)],
            "annotations": {
                "others": "EWCCLI-compatible",
                "technology": "Ansible Playbook",
            },
            "values": {
                "inputSpec": [
                    {"name": PLAIN_INPUT, "type": "str", "default": PLAIN_VALUE},
                    secret_spec,
                ],
                "osImageName": "Ubuntu-22.04",
                "pathToMainFile": "playbook.yml",
            },
            "ewccli": {},
        }

    monkeypatch.setattr(
        "ewccli.commands.hub.hub_command.download_items", lambda **kwargs: None
    )
    monkeypatch.setattr(
        "ewccli.commands.hub.hub_command.load_hub_items",
        lambda **kwargs: items,
    )
    monkeypatch.setattr(
        "ewccli.commands.hub.hub_command.check_user_ssh_keys", lambda **kwargs: None
    )

    openstack_backend = MagicMock()
    openstack_backend.return_value.connect.return_value = MagicMock()
    monkeypatch.setattr(
        "ewccli.commands.hub.hub_command.OpenstackBackend", openstack_backend
    )
    monkeypatch.setattr(
        "ewccli.commands.hub.hub_command.create_server_command",
        lambda **kwargs: (
            0,
            "OK",
            {
                "internal_ip_machine": "10.0.0.5",
                "external_ip_machine": None,
                "normalized_image_name": "Ubuntu-22.04",
            },
        ),
    )
    monkeypatch.setattr(
        hub_backends.ansible_backend,
        "install_ansible_roles",
        lambda **kwargs: (0, ""),
    )
    monkeypatch.setattr(hub_backends, "wait_for_ssh_ready", lambda ip_machine: True)

    captured = {}

    real_run_ansible_item = hub_backends.run_ansible_item

    def capture_ansible_item(**kwargs):
        captured["ansible_item"] = kwargs
        return real_run_ansible_item(**kwargs)

    monkeypatch.setattr(hub_backends, "run_ansible_item", capture_ansible_item)

    real_run_ansible_live = AnsibleBackend.run_ansible_live

    def capture_backend(self, **kwargs):
        captured["backend"] = kwargs
        return real_run_ansible_live(self, **kwargs)

    monkeypatch.setattr(AnsibleBackend, "run_ansible_live", capture_backend)

    class FakeThread:
        @staticmethod
        def join():
            return None

    class FakeRunner:
        rc = 0

    def fake_run_async(**kwargs):
        captured["run_async"] = kwargs
        captured["args_content"] = (source_dir / "args").read_text()
        return FakeThread(), FakeRunner()

    monkeypatch.setattr(
        "ewccli.backends.ansible.backend_ansible.ansible_runner.run_async",
        fake_run_async,
    )

    def invoke(*, args=(), item=None):
        items[ITEM_NAME] = item or make_item()
        return runner.invoke(cli, ["hub", "deploy", ITEM_NAME, *args])

    return SimpleNamespace(
        invoke=invoke, make_item=make_item, captured=captured, source_dir=source_dir
    )


def _assert_usage_error(result, secret_value=None):
    assert result.exit_code == 2, result.output
    # rich_click renders UsageError as a wrapped panel; flatten it so the
    # assertions can match the actionable message regardless of terminal width.
    lines = []
    for line in result.output.splitlines():
        line = " ".join(line.replace("│", " ").split())
        if not line or line.startswith(("╭", "╰", "Usage:", "Try '", "You selected")):
            continue
        lines.append(line)
    message = " ".join(lines)
    if secret_value is not None:
        assert secret_value not in message
        assert secret_value not in result.output
    return message


def test_cli_rejects_inline_secret_from_item_inputs(secret_deploy):
    """A secret in --item-inputs is a usage error that never echoes the value."""
    result = secret_deploy.invoke(
        args=("--item-inputs", f"{SECRET_INPUT}={SECRET_VALUE}")
    )

    message = _assert_usage_error(result, secret_value=SECRET_VALUE)
    assert SECRET_INPUT in message
    assert "--item-inputs" in message
    assert SECRET_ENV_NAME in message


def test_cli_rejects_inline_secret_from_env_item_inputs(secret_deploy, monkeypatch):
    """The EWC_CLI_ITEM_INPUTS channel is rejected just like the CLI flag."""
    monkeypatch.setenv(
        "EWC_CLI_ITEM_INPUTS", f"{PLAIN_INPUT}={PLAIN_VALUE},{SECRET_INPUT}={SECRET_VALUE}"
    )

    result = secret_deploy.invoke()

    message = _assert_usage_error(result, secret_value=SECRET_VALUE)
    assert "--item-inputs" in message
    assert SECRET_ENV_NAME in message


@pytest.mark.parametrize(
    "env_value",
    [None, "", "   "],
    ids=["unset", "empty", "whitespace"],
)
def test_cli_requires_secret_env_var(secret_deploy, monkeypatch, env_value):
    """Unset, empty and blank secret values all produce the same usage error."""
    if env_value is not None:
        monkeypatch.setenv(SECRET_ENV_NAME, env_value)

    result = secret_deploy.invoke()

    message = _assert_usage_error(result)
    assert "Missing 1 required item input(s)" in message
    assert SECRET_INPUT in message
    assert f"export {SECRET_ENV_NAME}=<secret>" in message
    assert "do NOT pass them with --item-inputs" in message
    # A valid secret makes the same command succeed.
    monkeypatch.setenv(SECRET_ENV_NAME, SECRET_VALUE)
    assert secret_deploy.invoke().exit_code == 0


def test_cli_rejects_catalog_default_for_secret(secret_deploy):
    """A catalog default must not silently satisfy a declared secret."""
    result = secret_deploy.invoke(
        item=secret_deploy.make_item(secret_default=CATALOG_SECRET_DEFAULT)
    )

    message = _assert_usage_error(result)
    assert "Missing 1 required item input(s)" in message
    assert f"export {SECRET_ENV_NAME}=<secret>" in message
    assert CATALOG_SECRET_DEFAULT not in message


def test_cli_propagates_secret_env_names_to_ansible_backend(
    secret_deploy, monkeypatch
):
    """The full CLI path forwards the catalogue-derived mapping to Ansible."""
    monkeypatch.setenv(SECRET_ENV_NAME, SECRET_VALUE)

    result = secret_deploy.invoke(
        item=secret_deploy.make_item(secret_default=CATALOG_SECRET_DEFAULT)
    )

    assert result.exit_code == 0, result.output
    ansible_item_kwargs = secret_deploy.captured["ansible_item"]
    assert ansible_item_kwargs["secret_env_names"] == {SECRET_INPUT: SECRET_ENV_NAME}
    assert ansible_item_kwargs["item_inputs"] == {
        PLAIN_INPUT: PLAIN_VALUE,
        SECRET_INPUT: SECRET_VALUE,
    }
    backend_kwargs = secret_deploy.captured["backend"]
    assert backend_kwargs["secret_env_names"] == {SECRET_INPUT: SECRET_ENV_NAME}
    assert SECRET_VALUE not in backend_kwargs["env"].values()


def test_cli_args_file_contains_only_secret_lookup(secret_deploy, monkeypatch):
    """The generated args file holds a lookup expression, never the secret."""
    monkeypatch.setenv(SECRET_ENV_NAME, SECRET_VALUE)

    result = secret_deploy.invoke(
        item=secret_deploy.make_item(secret_default=CATALOG_SECRET_DEFAULT)
    )

    assert result.exit_code == 0, result.output
    backend_kwargs = secret_deploy.captured["backend"]
    extra_vars = json.loads(backend_kwargs["extra_vars"])
    assert extra_vars == {
        PLAIN_INPUT: PLAIN_VALUE,
        SECRET_INPUT: SECRET_LOOKUP,
    }
    args_content = secret_deploy.captured["args_content"]
    argv = shlex.split(args_content)
    args_file_extra_vars = argv[argv.index("--extra-vars") + 1]
    assert json.loads(args_file_extra_vars) == extra_vars
    assert SECRET_LOOKUP in args_file_extra_vars
    assert SECRET_VALUE not in args_content
    assert CATALOG_SECRET_DEFAULT not in args_content
    run_async_kwargs = secret_deploy.captured["run_async"]
    assert run_async_kwargs["extravars"] == backend_kwargs["extra_vars"]
    assert SECRET_VALUE not in (run_async_kwargs["envvars"] or {}).values()
    # The CLI cleans up the transient args file after the run.
    assert not (secret_deploy.source_dir / "args").exists()
