#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details

"""SEC-03 regression tests: git and subprocess calls use argv, never a shell."""

import sys

import pytest

import ewccli.backends.ansible.backend_ansible as backend_ansible
import ewccli.commands.hub.hub_backends as hub_backends
from ewccli.commands.hub.hub_backends import (
    _checkout_ref,
    _clone_repository,
    git_clone_item,
    validate_git_ref,
    validate_git_source,
)
from ewccli.utils import run_command_from_host


@pytest.fixture(autouse=True)
def skip_http_accessibility_check(monkeypatch):
    """The accessibility check performs an HTTP GET; not needed for these tests."""
    monkeypatch.setattr(hub_backends, "check_github_repo_accessible", lambda s: True)


# ---------------------------------------------------------------------------
# subprocess helper
# ---------------------------------------------------------------------------


def test_run_command_from_host_never_uses_a_shell(monkeypatch):
    """The helper always calls subprocess.run with an argv list and shell=False."""
    captured = {}

    class FakeCompleted:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return FakeCompleted()

    monkeypatch.setattr("ewccli.utils.subprocess.run", fake_run)

    argv = ["git", "status", "$(touch injected); echo $HOME"]
    return_code, _ = run_command_from_host(description="test", command=argv)

    assert return_code == 0
    assert captured["argv"] == argv
    assert captured["kwargs"]["shell"] is False


def test_shell_metacharacters_are_literal_arguments(tmp_path):
    """Payloads containing command substitution are passed through verbatim."""
    marker = tmp_path / "injected"
    payload = f"$(touch {marker})"

    return_code, message = run_command_from_host(
        description="literal argument",
        command=[sys.executable, "-c", "import sys; print(sys.argv[1])", payload],
    )

    assert return_code == 0
    assert payload in message
    assert not marker.exists()


def test_single_string_command_is_rejected():
    """A plain command string is rejected so it cannot be shell-interpreted."""
    with pytest.raises(TypeError, match="sequence of arguments"):
        run_command_from_host(description="bad", command="echo hello")


# ---------------------------------------------------------------------------
# catalogue source / ref validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "source",
    [
        "https://github.com/org/repo.git; touch injected",
        "https://github.com/org/$(touch injected)",
        "https://github.com/org/repo.git' && echo pwned",
        "https://github.com/org/repo.git & touch injected",
        "https://github.com/org/repo.git`touch injected`",
        "https://github.com/org/repo.git\n touch injected",
        "-oProxyCommand=touch injected",
    ],
)
def test_malicious_source_is_rejected(source, tmp_path):
    """Quotes, substitutions and separators in a source are refused."""
    return_code, message = git_clone_item(
        source=source,
        repo_name="repo",
        command_path=str(tmp_path / "out"),
    )

    assert return_code != 0
    assert "Invalid catalogue source or version" in message
    assert "injected" not in message


@pytest.mark.parametrize(
    "ref",
    [
        "v1.0.0; touch injected",
        "$(touch injected)",
        "v1.0.0' && echo pwned",
        "--help",
        "../../v1",
    ],
)
def test_malicious_ref_is_rejected(ref, tmp_path):
    """A ref cannot smuggle a shell command or a git option."""
    return_code, message = git_clone_item(
        source="https://github.com/org/repo",
        repo_name="repo",
        command_path=str(tmp_path / "out"),
        ref=ref,
    )

    assert return_code != 0
    assert "Invalid catalogue source or version" in message
    assert "injected" not in message


def test_valid_catalogue_values_are_accepted():
    """Genuine git URLs and refs used by the catalogue remain valid."""
    assert (
        validate_git_source("https://github.com/ewcloud/ssh-bastion-flavour.git")
        == "https://github.com/ewcloud/ssh-bastion-flavour.git"
    )
    assert validate_git_source("file:///tmp/itemrepo") == "file:///tmp/itemrepo"
    assert validate_git_source("git@github.com:ewcloud/repo.git") == (
        "git@github.com:ewcloud/repo.git"
    )
    assert validate_git_ref("v1.2.3") == "v1.2.3"
    assert validate_git_ref("feature/new-thing") == "feature/new-thing"


# ---------------------------------------------------------------------------
# git commands use argv
# ---------------------------------------------------------------------------


def test_clone_passes_remote_as_single_argv_argument(monkeypatch, tmp_path):
    """git clone receives the remote as one literal argument after '--'."""
    captured = []
    monkeypatch.setattr(
        hub_backends,
        "run_command_from_host",
        lambda **kwargs: captured.append(kwargs) or (0, ""),
    )
    command_path = tmp_path / "out"

    return_code, _ = _clone_repository(
        source="https://github.com/org/repo.git",
        repo_name="repo",
        command_path=str(command_path),
        repo_path=command_path / "repo",
        force=False,
        dry_run=False,
    )

    assert return_code == 0
    command = captured[0]["command"]
    # The remote arrives as one literal argument after '--'; main() renames
    # the destination explicitly instead of relying on the remote basename.
    assert command[:4] == [
        "git",
        "clone",
        "--",
        "https://github.com/org/repo.git",
    ]
    assert command[4] == str((command_path / "repo").resolve())


def test_clone_skips_existing_checkout_without_spawning_git(monkeypatch, tmp_path):
    """The old basename-based skip check still works, without a shell."""
    captured = []
    monkeypatch.setattr(
        hub_backends,
        "run_command_from_host",
        lambda **kwargs: captured.append(kwargs) or (0, ""),
    )
    command_path = tmp_path / "out"
    (command_path / "repo" / ".git").mkdir(parents=True)

    return_code, _ = _clone_repository(
        source="https://github.com/org/repo.git",
        repo_name="repo",
        command_path=str(command_path),
        repo_path=command_path / "repo",
        force=False,
        dry_run=False,
    )

    assert return_code == 0
    assert captured == []


def test_checkout_uses_two_argv_commands(monkeypatch, tmp_path):
    """fetch and checkout are separate argv calls, not a shell '&&' string."""
    captured = []
    monkeypatch.setattr(
        hub_backends,
        "run_command_from_host",
        lambda **kwargs: captured.append(kwargs) or (0, ""),
    )
    command_path = tmp_path / "out"
    repo_path = command_path / "repo"

    return_code, _ = _checkout_ref(
        repo_path=repo_path,
        repo_name="repo",
        ref="v1.0.0",
        command_path=str(command_path),
        dry_run=False,
    )

    assert return_code == 0
    assert captured[0]["command"] == [
        "git",
        "-C",
        str(repo_path.resolve()),
        "fetch",
        "--tags",
        "--force",
        "origin",
    ]
    assert captured[1]["command"] == [
        "git",
        "-C",
        str(repo_path.resolve()),
        "checkout",
        "--force",
        "v1.0.0",
        "--",
    ]


def test_checkout_keeps_ref_as_a_literal_argument(monkeypatch, tmp_path):
    """Even an unexpected ref is one argv element, never a shell fragment."""
    captured = []
    monkeypatch.setattr(
        hub_backends,
        "run_command_from_host",
        lambda **kwargs: captured.append(kwargs) or (0, ""),
    )
    command_path = tmp_path / "out"
    ref = "v1.0.0; touch injected"

    _checkout_ref(
        repo_path=command_path / "repo",
        repo_name="repo",
        ref=ref,
        command_path=str(command_path),
        dry_run=False,
    )

    command = captured[1]["command"]
    # The payload must travel as one single argv element: nothing is split on
    # ';' or whitespace, and no shell is involved.
    assert [arg for arg in command if ";" in arg] == [ref]
    assert command[command.index(ref)] == ref
    assert command[:4] == [
        "git",
        "-C",
        str((command_path / "repo").resolve()),
        "checkout",
    ]


# ---------------------------------------------------------------------------
# ansible-galaxy
# ---------------------------------------------------------------------------


def test_ansible_galaxy_uses_argv(monkeypatch):
    """A requirements path with spaces stays a single argument."""
    captured = []
    monkeypatch.setattr(
        backend_ansible,
        "run_command_from_host",
        lambda **kwargs: captured.append(kwargs) or (0, ""),
    )
    requirements_path = "/tmp/dir with spaces/requirements.yml"

    return_code, _ = backend_ansible.AnsibleBackend().install_ansible_roles(
        requirements_path=requirements_path
    )

    assert return_code == 0
    assert captured[0]["command"] == [
        "ansible-galaxy",
        "role",
        "install",
        "-r",
        requirements_path,
        "--force",
    ]
