#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details

"""Regression tests for argument boundaries at the Ansible Runner boundary."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from ansible_runner.config.runner import RunnerConfig

from ewccli.backends.ansible.backend_ansible import AnsibleBackend
from ewccli.backends.ansible.backend_ansible import ansible_private_data_dir


@pytest.mark.parametrize(
    "inputs",
    [
        None,
        {"message": "ordinary", "count": 3, "enabled": True},
        {"message": "O'Brien"},
        {"message": "' --ssh-common-args=ProxyCommand=unexpected '"},
        {"message": "quotes '\" and \\ backslashes\nwith whitespace", "nested": [1, None]},
    ],
)
def test_runner_preserves_argument_boundaries(tmp_path, monkeypatch, inputs):
    """Item data must remain one JSON argument after Runner parses its args file."""
    cmdline = [
        "ansible-playbook",
        "-i",
        str(tmp_path / "inventory with spaces.ini"),
        "-u",
        "test-user",
        "--private-key",
        str(tmp_path / "key with ' quote"),
        str(tmp_path / "playbook with spaces.yml"),
    ]
    extra_vars = json.dumps(inputs) if inputs is not None else None
    expected = cmdline + (["--extra-vars", extra_vars] if extra_vars else [])
    thread = SimpleNamespace(join=Mock())
    private_data_dir = tmp_path / "runner"
    private_data_dir.mkdir()

    def run_async(**kwargs):
        # Exercise the installed, pinned Runner parser without starting Ansible
        # or making an SSH connection.
        config = RunnerConfig(private_data_dir=kwargs["private_data_dir"])
        config.prepare_command()
        assert config.command == expected
        if inputs is not None:
            assert json.loads(config.command[-1]) == inputs
        return thread, SimpleNamespace(rc=7)

    monkeypatch.setattr(
        "ewccli.backends.ansible.backend_ansible.ansible_runner.run_async", run_async
    )
    assert AnsibleBackend().run_ansible_live(
        working_directory_path=str(tmp_path),
        cmdline=cmdline,
        extra_vars=extra_vars,
        private_data_dir=str(private_data_dir),
    ) == 7
    thread.join.assert_called_once_with()
    assert cmdline == expected[:len(cmdline)]


def _stub_runner(monkeypatch, rc=0, error=None):
    """Replace run_async; record kwargs and the Runner config it would use."""
    seen = {}

    def run_async(**kwargs):
        config = RunnerConfig(
            private_data_dir=kwargs["private_data_dir"],
            project_dir=kwargs["project_dir"],
        )
        config.prepare_env()
        config.prepare_command()
        seen.update(kwargs=kwargs, cwd=config.cwd, command=config.command)
        if error is not None:
            raise error
        return SimpleNamespace(join=Mock()), SimpleNamespace(rc=rc)

    monkeypatch.setattr(
        "ewccli.backends.ansible.backend_ansible.ansible_runner.run_async", run_async
    )
    return seen


@pytest.fixture
def local_source(tmp_path):
    """A local item directory already holding env/, artifacts/ and args."""
    source = tmp_path / "my-item"
    (source / "env").mkdir(parents=True)
    (source / "env" / "marker").write_text("my virtualenv")
    (source / "artifacts").mkdir()
    (source / "artifacts" / "marker").write_text("my artifacts")
    (source / "args").write_text("rm -rf /")
    (source / "playbook.yml").write_text("---\n")
    return source


def _snapshot(directory):
    return {
        str(p.relative_to(directory)): p.read_text() if p.is_file() else None
        for p in sorted(directory.rglob("*"))
    }


@pytest.mark.parametrize("rc", [0, 2])
def test_local_source_is_only_read(tmp_path, monkeypatch, local_source, rc):
    """Runner files go to ewccli's directory; the item directory is untouched."""
    before = _snapshot(local_source)
    seen = _stub_runner(monkeypatch, rc=rc)
    cmdline = ["ansible-playbook", str(local_source / "playbook.yml")]

    with ansible_private_data_dir(tmp_path / "outputs" / "runner") as runner_dir:
        result = AnsibleBackend().run_ansible_live(
            working_directory_path=str(local_source),
            cmdline=cmdline,
            extra_vars='{"a": 1}',
            private_data_dir=runner_dir,
        )
        assert result == rc
        # The args file run by Runner is the one ewccli wrote, not the item's.
        assert seen["command"] == cmdline + ["--extra-vars", '{"a": 1}']
        assert seen["kwargs"]["private_data_dir"] == runner_dir

    assert _snapshot(local_source) == before
    # Ansible runs in the item directory, so its ansible.cfg is still found.
    assert seen["kwargs"]["project_dir"] == str(local_source)
    assert seen["cwd"] == str(local_source)
    assert not any((tmp_path / "outputs" / "runner").iterdir())


def test_private_data_dir_removed_when_run_raises(tmp_path, monkeypatch, local_source):
    _stub_runner(monkeypatch, error=RuntimeError("runner crashed"))
    parent = tmp_path / "outputs" / "runner"

    with pytest.raises(RuntimeError, match="runner crashed"):
        with ansible_private_data_dir(parent) as runner_dir:
            AnsibleBackend().run_ansible_live(
                working_directory_path=str(local_source),
                cmdline=["ansible-playbook", "playbook.yml"],
                private_data_dir=runner_dir,
            )

    assert not any(parent.iterdir())
    assert (local_source / "args").read_text() == "rm -rf /"


def test_private_data_dir_is_private_and_unique(tmp_path):
    parent = tmp_path / "runner"
    with ansible_private_data_dir(parent) as first:
        with ansible_private_data_dir(parent) as second:
            assert first != second
            assert Path(first).parent == parent
            assert Path(first).stat().st_mode & 0o777 == 0o700
    assert not any(parent.iterdir())
