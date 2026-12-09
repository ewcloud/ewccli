#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details

"""Tests for shared command execution."""

from types import SimpleNamespace

from ewccli.utils import run_command_from_host


def test_missing_executable_returns_127():
    """A missing program returns 127 instead of raising FileNotFoundError."""
    command = ["ewccli-missing-ansible-galaxy", "role", "install"]

    rc, message = run_command_from_host(
        description="missing ansible-galaxy",
        command=command,
    )

    assert rc == 127
    assert command[0] in message


def test_commands_run_without_a_shell(monkeypatch):
    """Arguments are passed literally, with shell execution disabled."""
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["shell"] = kwargs["shell"]
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr("ewccli.utils.subprocess.run", fake_run)

    rc, _ = run_command_from_host(description="git status", command=["git", "status"])

    assert rc == 0
    assert captured["shell"] is False
    assert captured["command"] == ["git", "status"]
