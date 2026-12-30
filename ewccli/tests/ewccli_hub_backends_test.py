#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details

"""Tests for EWC Hub backends (git_clone_item ref checkout)."""

import subprocess

from pathlib import Path

import pytest

import ewccli.commands.hub.hub_backends as hub_backends
from ewccli.commands.hub.hub_backends import git_clone_item

# Captured before the autouse fixture below replaces it.
REAL_CHECK_GITHUB_REPO_ACCESSIBLE = hub_backends.check_github_repo_accessible


@pytest.fixture
def local_repo(tmp_path):
    """Create a local git repo with a tag and a later commit on main.

    Layout:
        tag 1.0.0 -> f.txt contains "v1"
        HEAD (main) -> f.txt contains "v2-later-commit"
    """
    repo = tmp_path / "itemrepo"
    repo.mkdir()

    def sh(cmd: str) -> None:
        result = subprocess.run(
            cmd, shell=True, cwd=repo, capture_output=True, text=True
        )
        assert result.returncode == 0, f"{cmd} failed: {result.stderr}"

    sh("git init -q -b main .")
    sh("git config user.email test@example.com")
    sh("git config user.name test")

    (repo / "f.txt").write_text("v1")
    sh("git add .")
    sh('git commit -qm "v1"')
    sh("git tag 1.0.0")

    (repo / "f.txt").write_text("v2-later-commit")
    sh("git add .")
    sh('git commit -qm "v2"')

    return repo


@pytest.fixture(autouse=True)
def skip_http_accessibility_check(monkeypatch):
    """The accessibility check performs an HTTP GET; not applicable to local repos."""
    monkeypatch.setattr(hub_backends, "check_github_repo_accessible", lambda s: True)


def _content(out_dir: Path) -> str:
    return (out_dir / "itemrepo" / "f.txt").read_text()


def test_fresh_clone_checks_out_ref(local_repo, tmp_path):
    """A fresh clone must be checked out at the requested ref, not HEAD."""
    out = tmp_path / "out"

    rc, msg = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        ref="1.0.0",
    )

    assert rc == 0, msg
    assert _content(out) == "v1"


def test_existing_clone_still_checks_out_ref(local_repo, tmp_path):
    """Even when the clone is skipped, the repo must be brought to the ref.

    This is the core of the issue: without --force the clone is skipped, but
    different users deploying the same item version must run the same code.
    """
    out = tmp_path / "out"

    # First run: clone at ref
    rc, _ = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        ref="1.0.0",
    )
    assert rc == 0

    # Simulate new commits landing on main after the clone.
    # The clone does not inherit the source repo's local git config, and CI
    # runners may have no global identity, so pass it inline.
    repo = out / "itemrepo"
    (repo / "f.txt").write_text("v3-even-later")
    subprocess.run(
        "git add . && git -c user.email=test@example.com"
        " -c user.name=test commit -qm 'v3'",
        shell=True,
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )

    # Second run without force: clone is skipped, but ref is re-checked-out
    rc, msg = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        ref="1.0.0",
    )

    assert rc == 0, msg
    assert _content(out) == "v1"


def test_unknown_ref_fails_with_clear_message(local_repo, tmp_path):
    """A ref that matches no tag/branch/commit must fail with a clear error."""
    out = tmp_path / "out"

    rc, msg = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        ref="9.9.9",
    )

    assert rc != 0
    assert "9.9.9" in msg
    assert "tag, branch or commit" in msg


def test_no_ref_keeps_previous_behaviour(local_repo, tmp_path):
    """Without a ref, the function only clones (backwards compatible)."""
    out = tmp_path / "out"

    rc, _ = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
    )

    assert rc == 0
    # HEAD of main is the latest commit
    assert _content(out) == "v2-later-commit"


def test_force_reclones_and_checks_out_ref(local_repo, tmp_path):
    """--force deletes the clone, re-clones and still checks out the ref."""
    out = tmp_path / "out"

    rc, _ = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        ref="1.0.0",
    )
    assert rc == 0

    rc, msg = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        force=True,
        ref="1.0.0",
    )

    assert rc == 0, msg
    assert _content(out) == "v1"


def test_force_on_missing_clone_does_not_crash(local_repo, tmp_path):
    """--force with no existing clone must not raise (rmtree guard)."""
    out = tmp_path / "out"

    rc, msg = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        force=True,
        ref="1.0.0",
    )

    assert rc == 0, msg
    assert _content(out) == "v1"


def test_dry_run_skips_everything(local_repo, tmp_path):
    """Dry run must not clone or checkout."""
    out = tmp_path / "out"

    rc, msg = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        dry_run=True,
        ref="1.0.0",
    )

    assert rc == 0
    assert "Dry run" in msg
    assert not (out / "itemrepo").exists()


@pytest.mark.parametrize("field", ["source", "ref", "output"])
def test_catalog_values_are_not_shell_commands(local_repo, tmp_path, field):
    """Exercise real Git with shell metacharacters in catalog values and paths."""
    payload = "itemrepo';touch INJECTED;echo '"
    source = local_repo
    ref = "1.0.0"
    out = tmp_path / "out"
    if field == "source":
        source = local_repo.rename(tmp_path / payload)
    elif field == "ref":
        ref = payload
    else:
        out = tmp_path / payload

    rc, msg = git_clone_item(
        source=f"file://{source}",
        repo_path=out / "itemrepo",
        ref=ref,
    )

    assert not list(tmp_path.rglob("INJECTED"))
    if field == "ref":
        assert rc != 0
    else:
        assert rc == 0, msg
        assert _content(out) == "v1"


def test_option_ref_rejected_before_force_delete(local_repo, tmp_path):
    """A revision cannot become a Git option or trigger deletion first."""
    out = tmp_path / "out"
    repo = out / "itemrepo"
    repo.mkdir(parents=True)
    marker = repo / "keep"
    marker.touch()
    rc, _ = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        ref="--output=INJECTED",
        force=True,
    )
    assert rc != 0
    assert marker.exists()


def test_requirements_path_is_one_literal_argument(tmp_path, monkeypatch):
    """Run a stand-in Galaxy executable to observe the actual process arguments."""
    import json
    import os
    import sys

    from ewccli.backends.ansible.backend_ansible import AnsibleBackend

    galaxy = tmp_path / "ansible-galaxy"
    galaxy.write_text(
        f"#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n"
    )
    galaxy.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.chdir(tmp_path)
    requirements = "requirements with spaces;touch INJECTED;#.yml"
    rc, message = AnsibleBackend().install_ansible_roles(requirements)
    assert rc == 0, message
    assert json.loads(message.split("\n", 1)[1]) == [
        "role",
        "install",
        "-r",
        requirements,
        "--force",
    ]
    assert not (tmp_path / "INJECTED").exists()


@pytest.mark.parametrize(
    "ref,expected",
    [
        (None, True),
        ("", True),
        ("1.0.0", True),
        ("v2.3.1", True),
        ("feature/some-branch", True),
        ("0123456789abcdef0123456789abcdef01234567", True),
        ("-1.0.0", False),
        ("--output=INJECTED", False),
        ("1.0\x00.0", False),
        ("1.0.0/../../../victim", False),
        ("..\\victim", False),
        ("v1..v2", False),
        ("1.0.0.", True),
    ],
)
def test_is_safe_git_ref(ref, expected):
    """Missing refs are safe; refs starting with a dash, containing NUL or ".." are not."""
    assert hub_backends._is_safe_git_ref(ref) is expected

@pytest.mark.parametrize("repo_name", ["..", "../victim", "a/../../victim"])
def test_invalid_repo_name_has_no_side_effects(tmp_path, monkeypatch, repo_name):
    """Defence in depth: git_clone_item re-checks the path it receives."""
    out = tmp_path / "out"
    monkeypatch.setattr(
        hub_backends, "_clone_repository", lambda **kwargs: pytest.fail("clone called")
    )
    rc, _ = git_clone_item("unused", out / "item-1" / repo_name, force=True)
    assert rc != 0
    assert not out.exists()


def test_symlinked_repo_path_is_not_deleted(tmp_path, monkeypatch):
    """A repository path that is a symlink is refused before rmtree."""
    victim = tmp_path / "victim"
    victim.mkdir()
    marker = victim / "keep.txt"
    marker.write_text("unrelated data")
    cache = tmp_path / "out" / "item-1"
    cache.mkdir(parents=True)
    (cache / "repo").symlink_to(victim, target_is_directory=True)
    monkeypatch.setattr(
        hub_backends,
        "check_github_repo_accessible",
        lambda source: pytest.fail("network check called"),
    )
    rc, _ = git_clone_item("unused", cache / "repo", force=True)
    assert rc != 0
    assert marker.read_text() == "unrelated data"


@pytest.mark.parametrize(
    "source",
    [
        "https://github.com/org/repo",
        "https://github.com/org/repo.git",
        "https://github.com/org/repo/",
        "https://github.com/org/repo.git/",
    ],
)
def test_accessibility_check_uses_normalised_api_url(monkeypatch, source):
    """Trailing slashes and .git never leak into the GitHub API URL."""
    calls = []

    def fake_get(url, timeout):
        calls.append(url)
        return type("Response", (), {"status_code": 200})()

    monkeypatch.setattr(hub_backends.requests, "get", fake_get)
    assert REAL_CHECK_GITHUB_REPO_ACCESSIBLE(source) is True
    assert calls == ["https://api.github.com/repos/org/repo"]


def test_inaccessible_source_keeps_existing_clone(local_repo, tmp_path, monkeypatch):
    """--force must not delete the working copy when the source is unreachable."""
    out = tmp_path / "out"
    rc, msg = git_clone_item(
        source=f"file://{local_repo}", repo_path=out / "itemrepo", ref="1.0.0"
    )
    assert rc == 0, msg
    marker = out / "itemrepo" / "marker"
    marker.write_text("keep me")

    monkeypatch.setattr(hub_backends, "check_github_repo_accessible", lambda s: False)
    monkeypatch.setattr(
        hub_backends, "_clone_repository", lambda **kwargs: pytest.fail("clone called")
    )
    rc, msg = git_clone_item(
        source="https://github.com/org/itemrepo",
        repo_path=out / "itemrepo",
        force=True,
        ref="1.0.0",
    )

    assert rc != 0
    assert "not accessible" in msg
    assert marker.read_text() == "keep me"
    assert _content(out) == "v1"


def test_inaccessible_source_creates_no_directories(tmp_path, monkeypatch):
    """The accessibility check runs before the cache directory is created."""
    out = tmp_path / "out"
    monkeypatch.setattr(hub_backends, "check_github_repo_accessible", lambda s: False)
    rc, _ = git_clone_item(
        source="https://github.com/org/itemrepo", repo_path=out / "item-1" / "repo"
    )
    assert rc != 0
    assert not out.exists()


def _clone_with_marker(local_repo: Path, out: Path) -> Path:
    """Clone the item at 1.0.0 and add an untracked marker to the clone."""
    rc, msg = git_clone_item(
        source=f"file://{local_repo}", repo_path=out / "itemrepo", ref="1.0.0"
    )
    assert rc == 0, msg
    marker = out / "itemrepo" / "marker"
    marker.write_text("keep me")
    return marker


def _leftovers(out: Path) -> list:
    """Temporary clone or backup directories left in the cache directory."""
    return sorted(p.name for p in out.iterdir() if p.name.startswith("."))


def test_force_failed_clone_keeps_existing_clone(local_repo, tmp_path):
    """--force: a clone that fails after the access check keeps the old copy."""
    out = tmp_path / "out"
    marker = _clone_with_marker(local_repo, out)

    rc, _ = git_clone_item(
        source=f"file://{tmp_path / 'missing-repo'}",
        repo_path=out / "itemrepo",
        force=True,
        ref="1.0.0",
    )

    assert rc != 0
    assert marker.read_text() == "keep me"
    assert _content(out) == "v1"
    assert _leftovers(out) == []


def test_force_failed_checkout_keeps_existing_clone(local_repo, tmp_path):
    """--force: a ref that cannot be checked out keeps the old copy."""
    out = tmp_path / "out"
    marker = _clone_with_marker(local_repo, out)

    rc, msg = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        force=True,
        ref="9.9.9",
    )

    assert rc != 0
    assert "9.9.9" in msg
    assert marker.read_text() == "keep me"
    assert _content(out) == "v1"
    assert _leftovers(out) == []


def test_force_success_replaces_clone(local_repo, tmp_path):
    """--force: a successful re-clone replaces the old copy and cleans up."""
    out = tmp_path / "out"
    marker = _clone_with_marker(local_repo, out)

    rc, msg = git_clone_item(
        source=f"file://{local_repo}", repo_path=out / "itemrepo", force=True
    )

    assert rc == 0, msg
    assert not marker.exists()
    assert _content(out) == "v2-later-commit"
    assert _leftovers(out) == []


def test_force_clones_into_sibling_temp_dir(local_repo, tmp_path, monkeypatch):
    """--force: the new clone is made next to the old one, not over it."""
    out = tmp_path / "out"
    _clone_with_marker(local_repo, out)
    clone_paths = []
    real_clone = hub_backends._clone_repository

    def spy(**kwargs):
        clone_paths.append(kwargs["repo_path"])
        assert (out / "itemrepo" / "marker").exists(), "old copy deleted before clone"
        return real_clone(**kwargs)

    monkeypatch.setattr(hub_backends, "_clone_repository", spy)
    rc, msg = git_clone_item(
        source=f"file://{local_repo}", repo_path=out / "itemrepo", force=True
    )

    assert rc == 0, msg
    assert len(clone_paths) == 1
    assert clone_paths[0].parent == out
    assert clone_paths[0].name.startswith(".itemrepo.tmp-")
    assert _leftovers(out) == []


def test_force_failed_swap_keeps_existing_clone(local_repo, tmp_path, monkeypatch):
    """--force: if the new clone cannot be moved in, the old copy is kept."""
    out = tmp_path / "out"
    marker = _clone_with_marker(local_repo, out)

    def failing_replace(new_dir, target):
        raise OSError("rename failed")

    monkeypatch.setattr(hub_backends, "replace_directory", failing_replace)
    rc, msg = git_clone_item(
        source=f"file://{local_repo}", repo_path=out / "itemrepo", force=True
    )

    assert rc != 0
    assert "rename failed" in msg
    assert marker.read_text() == "keep me"
    assert _leftovers(out) == []


def test_force_dry_run_creates_no_temp_dir(local_repo, tmp_path):
    """--force --dry-run neither clones nor creates a temporary directory."""
    out = tmp_path / "out"
    marker = _clone_with_marker(local_repo, out)

    rc, _ = git_clone_item(
        source=f"file://{local_repo}",
        repo_path=out / "itemrepo",
        force=True,
        dry_run=True,
        ref="1.0.0",
    )

    assert rc == 0
    assert marker.read_text() == "keep me"
    assert _leftovers(out) == []


@pytest.mark.parametrize("item", ["../../escape", "a/b", ".."])
@pytest.mark.parametrize("outcome", ["success", "failure", "error"])
def test_inventory_and_runner_files_stay_out_of_item(tmp_path, monkeypatch, item, outcome):
    """The inventory lives in a private runner dir, removed after every run."""
    from unittest.mock import MagicMock

    from ewccli.configuration import config as ewc_hub_config

    outputs = tmp_path / "outputs"
    monkeypatch.setattr(ewc_hub_config, "EWC_CLI_DEFAULT_PATH_OUTPUTS", outputs)
    work = tmp_path / "work" / "item"
    work.mkdir(parents=True)
    monkeypatch.setattr(hub_backends, "wait_for_ssh_ready", lambda *_, **__: True)
    monkeypatch.setattr(hub_backends.time, "sleep", lambda *_: None)
    monkeypatch.setattr(
        hub_backends.ansible_backend, "install_ansible_roles", lambda **__: (0, "")
    )
    inventories = []

    def run_live(**kwargs):
        inventory = Path(kwargs["cmdline"][2])
        inventories.append((inventory, inventory.read_text()))
        assert kwargs["working_directory_path"] == str(work)
        assert inventory.parent == Path(kwargs["private_data_dir"])
        if outcome == "error":
            raise RuntimeError("runner crashed")
        return 0 if outcome == "success" else 2

    monkeypatch.setattr(
        hub_backends.ansible_backend, "run_ansible_live", MagicMock(side_effect=run_live)
    )

    def deploy():
        return hub_backends.run_ansible_item(
            item=item,
            item_inputs=None,
            server_name="server",
            ip_machine="10.0.0.5",
            username="cloud-user",
            main_file_path=str(work / "main.yml"),
            requirements_file_path=str(work / "requirements.yml"),
            working_directory_path=str(work),
            ssh_private_key_path=str(tmp_path / "key"),
        )

    if outcome == "error":
        with pytest.raises(RuntimeError):
            deploy()
    else:
        assert deploy() == (0 if outcome == "success" else 1)

    inventory, content = inventories[0]
    assert inventory.parent.parent == outputs / "runner"
    assert content == "[server]\n10.0.0.5\n\n"
    assert not any(work.iterdir())
    assert not any((outputs / "runner").iterdir())
    assert sorted(p.name for p in tmp_path.rglob("*")) == sorted(
        ["outputs", "runner", "work", "item"]
    )


@pytest.mark.parametrize(
    "ref,repo_name", [("--output=INJECTED", "itemrepo"), ("1.0.0", "..")]
)
def test_dry_run_still_validates(tmp_path, monkeypatch, ref, repo_name):
    """A dry run rejects what a real run rejects, without network or disk use."""
    out = tmp_path / "out"
    monkeypatch.setattr(
        hub_backends,
        "check_github_repo_accessible",
        lambda source: pytest.fail("network check called"),
    )
    rc, msg = git_clone_item(
        source="https://github.com/org/itemrepo",
        repo_path=out / "item-1" / repo_name,
        dry_run=True,
        ref=ref,
    )
    assert rc != 0
    assert "Dry run" not in msg
    assert not out.exists()


def test_dry_run_valid_values_skip_network(tmp_path, monkeypatch):
    monkeypatch.setattr(
        hub_backends,
        "check_github_repo_accessible",
        lambda source: pytest.fail("network check called"),
    )
    rc, msg = git_clone_item(
        source="https://github.com/org/itemrepo",
        repo_path=tmp_path / "out" / "item-1" / "itemrepo",
        dry_run=True,
        ref="1.0.0",
    )
    assert rc == 0
    assert "Dry run" in msg
    assert not (tmp_path / "out").exists()


def _run_ansible_with_jumphost(tmp_path, monkeypatch, jumphost):
    """Run the Ansible item backend with a stubbed Runner."""
    from unittest.mock import MagicMock

    from ewccli.configuration import config as ewc_hub_config

    outputs = tmp_path / "outputs"
    monkeypatch.setattr(ewc_hub_config, "EWC_CLI_DEFAULT_PATH_OUTPUTS", outputs)
    work = tmp_path / "work" / "item"
    work.mkdir(parents=True)
    probed = []
    probed_via_jumphost = []
    inventories = []
    monkeypatch.setattr(
        hub_backends,
        "wait_for_ssh_ready",
        lambda ip, *_, **__: probed.append(ip) or True,
    )
    monkeypatch.setattr(
        hub_backends,
        "wait_for_ssh_ready_via_jumphost",
        lambda *args, **__: probed_via_jumphost.append(args) or True,
    )
    monkeypatch.setattr(
        hub_backends.ansible_backend, "install_ansible_roles", lambda **__: (0, "")
    )
    run_live = MagicMock(side_effect=lambda **kw: inventories.append(
        Path(kw["cmdline"][2]).read_text()
    ) or 0)
    monkeypatch.setattr(hub_backends.ansible_backend, "run_ansible_live", run_live)

    return_code = hub_backends.run_ansible_item(
        item="item",
        item_inputs=None,
        server_name="server",
        ip_machine="10.0.0.5",
        username="cloud-user",
        main_file_path=str(work / "main.yml"),
        requirements_file_path=str(work / "requirements.yml"),
        working_directory_path=str(work),
        ssh_private_key_path=str(tmp_path / "key"),
        jumphost=jumphost,
    )
    return (
        return_code,
        run_live,
        probed,
        probed_via_jumphost,
        inventories,
        str(tmp_path / "key"),
    )


def test_run_ansible_jumps_through_jumphost(tmp_path, monkeypatch):
    """Ansible reaches the VM through a ProxyCommand that uses the private key."""
    (
        return_code,
        run_live,
        probed,
        probed_via_jumphost,
        inventories,
        key_path,
    ) = _run_ansible_with_jumphost(tmp_path, monkeypatch, "203.0.113.10")

    assert return_code == 0
    assert probed == ["203.0.113.10"]
    assert probed_via_jumphost == [
        ("10.0.0.5", "203.0.113.10", "cloud-user", key_path)
    ]
    kwargs = run_live.call_args.kwargs
    assert "--ssh-common-args" in kwargs["cmdline"]
    common_args = kwargs["cmdline"][kwargs["cmdline"].index("--ssh-common-args") + 1]
    assert "ProxyJump" not in common_args
    assert (
        f"ProxyCommand=ssh -i {key_path}"
        " -o BatchMode=yes -o StrictHostKeyChecking=no"
        " -o UserKnownHostsFile=/dev/null -W %h:%p cloud-user@203.0.113.10"
        in common_args
    )
    assert kwargs["env"]["ANSIBLE_SSH_COMMON_ARGS"] == common_args
    assert inventories == ["[server]\n10.0.0.5\n\n"]


def test_run_ansible_without_jumphost_has_no_proxy_jump(tmp_path, monkeypatch):
    (
        return_code,
        run_live,
        probed,
        probed_via_jumphost,
        _inventories,
        _key_path,
    ) = _run_ansible_with_jumphost(tmp_path, monkeypatch, None)

    assert return_code == 0
    assert probed == ["10.0.0.5"]
    assert probed_via_jumphost == []
    kwargs = run_live.call_args.kwargs
    assert "--ssh-common-args" not in kwargs["cmdline"]
    assert "ANSIBLE_SSH_COMMON_ARGS" not in kwargs["env"]


def test_proxy_jump_destination_brackets_ipv6():
    assert (
        hub_backends._proxy_jump_destination("cloud-user", "2001:db8::10")
        == "cloud-user@[2001:db8::10]"
    )


def test_proxy_jump_destination_accepts_hostname():
    assert (
        hub_backends._proxy_jump_destination("cloud-user", "jumphost.example.org")
        == "cloud-user@jumphost.example.org"
    )
    assert (
        hub_backends._proxy_jump_destination("cloud-user", "jumphost.example.org.")
        == "cloud-user@jumphost.example.org"
    )


def test_ssh_command_via_jumphost_targets_internal_ip():
    command = hub_backends.ssh_command_via_jumphost(
        target_ip="10.0.0.5",
        jumphost="203.0.113.10",
        username="cloud-user",
        ssh_private_key_path="/tmp/key",
    )

    assert "ProxyCommand=" in command
    assert "cloud-user@203.0.113.10" in command
    assert command.endswith(" cloud-user@10.0.0.5")


@pytest.mark.parametrize(
    "jumphost",
    ["not a host", "1.2.3.4; rm -rf /", "-Jevil", "host/path", "bad_host"],
)
def test_proxy_jump_rejects_invalid_jumphost(tmp_path, monkeypatch, jumphost):
    from ewccli.commands.hub import hub_backends as hb

    monkeypatch.setattr(
        hb.ansible_backend, "install_ansible_roles", lambda **__: (0, "")
    )
    monkeypatch.setattr(hb, "wait_for_ssh_ready", lambda *_, **__: True)
    monkeypatch.setattr(hb.ansible_backend, "run_ansible_live", lambda **__: 0)
    with pytest.raises(ValueError):
        hb.run_ansible_item(
            item="item",
            item_inputs=None,
            server_name="server",
            ip_machine="10.0.0.5",
            username="cloud-user",
            main_file_path=str(tmp_path / "main.yml"),
            requirements_file_path=str(tmp_path / "requirements.yml"),
            working_directory_path=str(tmp_path),
            ssh_private_key_path=str(tmp_path / "key"),
            jumphost=jumphost,
        )
