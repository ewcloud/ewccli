#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Tests for safe handling of sensitive hub item inputs."""

import shlex

import pytest

from ewccli.backends.ansible.backend_ansible import AnsibleBackend
from ewccli.commands.hub import hub_backends
from ewccli.secrets import SensitiveInputError
from ewccli.secrets import build_safe_extra_vars
from ewccli.secrets import infer_secret_env_names
from ewccli.secrets import is_sensitive_item_input
from ewccli.secrets import mask_secrets
from ewccli.secrets import resolve_sensitive_item_inputs
from ewccli.secrets import secret_values_from_environ
from ewccli.secrets import sensitive_input_env_name


@pytest.mark.parametrize(
    "entry,expected",
    [
        ({"name": "a", "type": "str"}, False),
        ({"name": "a", "type": "str", "sensitive": True}, True),
        ({"name": "a", "type": "str", "secret": True}, True),
        ({"name": "a", "type": "str", "no_log": True}, True),
        ({"name": "a", "type": "str", "sensitive": False}, False),
    ],
)
def test_is_sensitive_item_input(entry, expected):
    assert is_sensitive_item_input(entry) is expected


def test_sensitive_input_env_name_normalizes_name():
    assert (
        sensitive_input_env_name("bucket-logs-secret-key")
        == "EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY"
    )


def test_resolve_sensitive_inputs_reads_masked_environment(monkeypatch):
    monkeypatch.setenv("EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY", "a-long-secret")
    spec = [
        {"name": "bucket_logs_secret_key", "type": "str", "sensitive": True},
        {"name": "tenancy_name", "type": "str"},
    ]

    resolved, declared = resolve_sensitive_item_inputs(
        {"tenancy_name": "my-tenancy"}, spec
    )

    assert resolved == {
        "tenancy_name": "my-tenancy",
        "bucket_logs_secret_key": "a-long-secret",
    }
    assert declared == {
        "bucket_logs_secret_key": "EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY"
    }


def test_resolve_sensitive_inputs_rejects_command_line_value():
    spec = [{"name": "vmauth_admin_password", "type": "str", "sensitive": True}]

    with pytest.raises(SensitiveInputError) as excinfo:
        resolve_sensitive_item_inputs(
            {"vmauth_admin_password": "leaked-on-cli"}, spec, environ={}
        )

    message = str(excinfo.value)
    assert "--item-inputs" in message
    assert "EWC_CLI_SECRET_VMAUTH_ADMIN_PASSWORD" in message
    assert "leaked-on-cli" not in message


def test_resolve_sensitive_inputs_reports_missing_even_with_default():
    spec = [
        {
            "name": "grafana_admin_password",
            "type": "str",
            "sensitive": True,
            "default": "insecure-default",
        }
    ]

    resolved, declared = resolve_sensitive_item_inputs({}, spec, environ={})

    assert resolved == {}
    assert declared == {
        "grafana_admin_password": "EWC_CLI_SECRET_GRAFANA_ADMIN_PASSWORD"
    }


def test_build_safe_extra_vars_uses_env_lookup_for_secrets():
    inputs = {
        "tenancy_name": "my-tenancy",
        "bucket_logs_secret_key": "super-secret-value",
    }
    secret_env_names = {
        "bucket_logs_secret_key": "EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY"
    }

    extra_vars = build_safe_extra_vars(inputs, secret_env_names)

    assert "super-secret-value" not in extra_vars
    assert "{{ lookup('env', 'EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY') }}" in extra_vars
    assert '"tenancy_name": "my-tenancy"' in extra_vars


def test_secret_values_from_environ_only_returns_declared_secrets(monkeypatch):
    monkeypatch.setenv("EWC_CLI_SECRET_TOKEN", "token-value")
    monkeypatch.setenv("UNRELATED_SECRET", "other-value")

    assert secret_values_from_environ({"token": "EWC_CLI_SECRET_TOKEN"}) == [
        "token-value"
    ]


def test_infer_secret_env_names_from_environment(monkeypatch):
    monkeypatch.setenv("EWC_CLI_SECRET_TOKEN", "token-value")

    assert infer_secret_env_names({"token": "token-value", "other": 1}) == {
        "token": "EWC_CLI_SECRET_TOKEN"
    }


def test_mask_secrets_replaces_secret_values():
    assert mask_secrets("password=abc123🧪", ["abc123"]) == "password=********🧪"


def test_run_ansible_item_never_puts_secret_in_extra_vars(monkeypatch, tmp_path):
    """Secret values stay in env; only a lookup expression reaches Ansible."""
    secret = "do-not-leak-this-value"
    monkeypatch.setenv("EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY", secret)
    monkeypatch.setattr(
        hub_backends.ansible_backend, "install_ansible_roles", lambda **__: (0, "")
    )
    captured = {}

    def _capture(**kwargs):
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(hub_backends, "_run_ansible_attempts", _capture)

    return_code = hub_backends.run_ansible_item(
        item="s3-storage-access-monitor",
        item_inputs={
            "tenancy_name": "my-tenancy",
            "bucket_logs_secret_key": secret,
        },
        server_name="s3-monitor",
        ip_machine="",
        username="cloud-user",
        main_file_path=str(tmp_path / "loghub.yaml"),
        requirements_file_path=str(tmp_path / "requirements.yml"),
        working_directory_path=str(tmp_path),
        ssh_private_key_path=str(tmp_path / "key"),
        secret_env_names={
            "bucket_logs_secret_key": "EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY"
        },
    )

    assert return_code == 0
    assert secret not in captured["extra_vars"]
    assert "lookup('env', 'EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY')" in (
        captured["extra_vars"]
    )
    # The secret is never copied into ansible-runner's envvars (which would be
    # written to a plaintext file in the private data directory).
    assert secret not in captured["env"].values()
    assert captured["secret_env_names"] == {
        "bucket_logs_secret_key": "EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY"
    }


def test_run_ansible_live_masks_secret_and_quotes_extra_vars(monkeypatch, tmp_path):
    """The runner sees only a lookup, and echoed secrets never reach logs."""
    secret = "s3cr3t-value"
    lookup = "{{ lookup('env', 'EWC_CLI_SECRET_TOKEN') }}"
    monkeypatch.setenv("EWC_CLI_SECRET_TOKEN", secret)
    captured = {}

    class FakeThread:
        @staticmethod
        def join():
            return None

    class FakeRunner:
        rc = 0

    def fake_run_async(**kwargs):
        captured.update(kwargs)
        captured["args_content"] = (tmp_path / "args").read_text()
        return FakeThread(), FakeRunner()

    monkeypatch.setattr(
        "ewccli.backends.ansible.backend_ansible.ansible_runner.run_async",
        fake_run_async,
    )

    return_code = AnsibleBackend().run_ansible_live(
        working_directory_path=str(tmp_path),
        cmdline=["ansible-playbook", "playbook.yml"],
        extra_vars='{"token": "' + lookup + '"}',
        secret_env_names={"token": "EWC_CLI_SECRET_TOKEN"},
    )

    assert return_code == 0
    assert secret not in captured["args_content"]
    # ansible-runner re-parses the args file with shlex.split(); the quoted
    # lookup expression must survive that round trip exactly.
    argv = shlex.split(captured["args_content"])
    extra_vars_arg = argv[argv.index("--extra-vars") + 1]
    assert lookup in extra_vars_arg
    assert secret not in (captured["envvars"] or {}).values()
    assert not (tmp_path / "args").exists()

    logs = []
    monkeypatch.setattr(
        "ewccli.backends.ansible.backend_ansible._LOGGER.debug", logs.append
    )
    captured["event_handler"](
        {"event": "runner_on_ok", "stdout": f"token={secret}\n"}
    )
    assert logs == [f"token={mask_secrets(secret, [secret])}\n"]
