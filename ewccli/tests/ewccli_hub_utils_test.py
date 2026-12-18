#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details

"""Tests for the hub item cache path helpers."""

from pathlib import Path

import pytest
from click import ClickException

from ewccli.commands.hub.hub_utils import ensure_inside
from ewccli.commands.hub.hub_utils import github_repo_name
from ewccli.commands.hub.hub_utils import is_github_https_url
from ewccli.commands.hub.hub_utils import is_valid_path_component
from ewccli.commands.hub.hub_utils import replace_directory
from ewccli.commands.hub.hub_utils import resolve_ansible_item_files
from ewccli.commands.hub.hub_utils import resolve_item_cache_paths
from ewccli.commands.hub.hub_utils import resolve_item_file

SOURCE = "https://github.com/org/repo"


@pytest.mark.parametrize(
    "name,expected",
    [
        ("repo", True),
        ("repo.v1", True),
        ("..repo", True),
        ("", False),
        (".", False),
        ("..", False),
        ("a/b", False),
        ("a\\b", False),
        ("a\0b", False),
    ],
)
def test_is_valid_path_component(name, expected):
    assert is_valid_path_component(name) is expected


def _dir_with(path: Path, content: str) -> Path:
    path.mkdir(parents=True)
    (path / "f.txt").write_text(content)
    return path


def _entries(parent: Path) -> list:
    return sorted(p.name for p in parent.iterdir())


def test_replace_directory_swaps_and_cleans_up(tmp_path):
    target = _dir_with(tmp_path / "repo", "old")
    new_dir = _dir_with(tmp_path / ".repo.tmp-1", "new")
    replace_directory(new_dir, target)
    assert (target / "f.txt").read_text() == "new"
    assert _entries(tmp_path) == ["repo"]


def test_replace_directory_missing_target(tmp_path):
    new_dir = _dir_with(tmp_path / ".repo.tmp-1", "new")
    replace_directory(new_dir, tmp_path / "repo")
    assert (tmp_path / "repo" / "f.txt").read_text() == "new"
    assert _entries(tmp_path) == ["repo"]


def test_replace_directory_restores_target_when_move_in_fails(tmp_path, monkeypatch):
    import ewccli.commands.hub.hub_utils as hub_utils

    target = _dir_with(tmp_path / "repo", "old")
    new_dir = _dir_with(tmp_path / ".repo.tmp-1", "new")
    real_replace = hub_utils.os.replace

    def fail_on_new_dir(src, dst):
        if Path(src) == new_dir:
            raise OSError("rename failed")
        real_replace(src, dst)

    monkeypatch.setattr(hub_utils.os, "replace", fail_on_new_dir)
    with pytest.raises(OSError, match="rename failed"):
        replace_directory(new_dir, target)
    assert (target / "f.txt").read_text() == "old"
    assert _entries(tmp_path) == [".repo.tmp-1", "repo"]


def test_replace_directory_keeps_backup_when_restore_fails(tmp_path, monkeypatch):
    """If even the restore fails, the old copy is kept, never deleted."""
    import ewccli.commands.hub.hub_utils as hub_utils

    target = _dir_with(tmp_path / "repo", "old")
    new_dir = _dir_with(tmp_path / ".repo.tmp-1", "new")
    real_replace = hub_utils.os.replace

    def only_first_move_works(src, dst):
        if Path(src) != target:
            raise OSError("rename failed")
        real_replace(src, dst)

    monkeypatch.setattr(hub_utils.os, "replace", only_first_move_works)
    with pytest.raises(OSError):
        replace_directory(new_dir, target)
    backups = list(tmp_path.glob(".repo.old-*/repo/f.txt"))
    assert [b.read_text() for b in backups] == ["old"]


def test_replace_directory_rejects_non_sibling_and_symlink(tmp_path):
    new_dir = _dir_with(tmp_path / "elsewhere" / ".repo.tmp-1", "new")
    with pytest.raises(ValueError):
        replace_directory(new_dir, tmp_path / "repo")

    victim = _dir_with(tmp_path / "victim", "keep")
    (tmp_path / "repo").symlink_to(victim, target_is_directory=True)
    sibling = _dir_with(tmp_path / ".repo.tmp-2", "new")
    with pytest.raises(ValueError):
        replace_directory(sibling, tmp_path / "repo")
    assert (victim / "f.txt").read_text() == "keep"


def test_ensure_inside_rejects_root_and_outside(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    assert ensure_inside(root / "a" / "b", root) == (root / "a" / "b").resolve()
    for path in (root, root / "..", root / "a" / ".." / "..", tmp_path / "other"):
        with pytest.raises(ValueError):
            ensure_inside(path, root)


@pytest.mark.parametrize(
    "item,version,expected",
    [
        ("my-item", "1.0.0", "my-item-1.0.0"),
        ("my-item", "release/v1", "my-item-release%2Fv1"),
        ("my-item", "1.0.0/../../../victim", "my-item-1.0.0%2F..%2F..%2F..%2Fvictim"),
        ("../x", "..", "..%2Fx-.."),
        ("my-item", "..\\victim", "my-item-..%5Cvictim"),
        ("my-item", None, "my-item-None"),
    ],
)
def test_cache_name_is_one_component_inside_root(tmp_path, item, version, expected):
    """item and version never add path levels to the cache directory."""
    root = tmp_path / "outputs"
    paths = resolve_item_cache_paths(item, version, SOURCE, root)
    assert paths.command_path == root / expected
    assert paths.repo_name == "repo"
    assert paths.repo_path == root / expected / "repo"
    assert not root.exists()


@pytest.mark.parametrize("escape", ["cache_symlink", "repo_symlink"])
def test_symlink_escape_is_rejected(tmp_path, escape):
    root = tmp_path / "outputs"
    root.mkdir()
    victim = tmp_path / "victim"
    victim.mkdir()
    cache = root / "item-1.0.0"
    if escape == "cache_symlink":
        # outputs/item-1.0.0 -> tmp, so the repo would be tmp/victim
        cache.symlink_to(tmp_path, target_is_directory=True)
        source = "https://github.com/org/victim"
    else:
        cache.mkdir()
        (cache / "repo").symlink_to(victim, target_is_directory=True)
        source = SOURCE
    with pytest.raises(ClickException, match="Invalid repository deployment path"):
        resolve_item_cache_paths("item", "1.0.0", source, root)


def test_symlink_inside_root_is_rejected(tmp_path):
    """A repository symlink is refused even when it points inside the root."""
    root = tmp_path / "outputs"
    cache = root / "item-1.0.0"
    cache.mkdir(parents=True)
    (root / "other").mkdir()
    (cache / "repo").symlink_to(root / "other", target_is_directory=True)
    with pytest.raises(ClickException, match="symlink"):
        resolve_item_cache_paths("item", "1.0.0", SOURCE, root)


def test_symlinked_root_is_accepted(tmp_path):
    """A symlinked home or output root is fine: both sides are resolved."""
    real = tmp_path / "real"
    real.mkdir()
    root = tmp_path / "link"
    root.symlink_to(real, target_is_directory=True)
    paths = resolve_item_cache_paths("item", "1.0.0", SOURCE, root)
    assert paths.repo_path == root / "item-1.0.0" / "repo"
    assert isinstance(paths.repo_path, Path)


@pytest.mark.parametrize(
    "source",
    [
        "https://github.com/org/repo",
        "https://github.com/org/repo.git",
        "https://github.com/org/repo/",
        "https://github.com/org/repo.git/",
        "https://github.com/org/repo//",
    ],
)
def test_repo_name_from_normalised_url(tmp_path, source):
    """Every URL accepted by is_github_https_url maps to the same directory."""
    assert is_github_https_url(source)
    assert github_repo_name(source) == "repo"
    paths = resolve_item_cache_paths("item", "1.0.0", source, tmp_path)
    assert paths.repo_name == "repo"
    assert paths.repo_path == tmp_path / "item-1.0.0" / "repo"


@pytest.mark.parametrize(
    "source",
    [
        "http://github.com/org/repo",
        "https://gitlab.com/org/repo",
        "https://github.com/org",
        "https://github.com/org/repo/tree/main",
        "/local/dir",
    ],
)
def test_non_github_sources_have_no_repo_name(source):
    assert not is_github_https_url(source)
    assert github_repo_name(source) == ""


@pytest.mark.parametrize(
    "source", ["https://github.com/org/..", "https://github.com/org/.git"]
)
def test_invalid_repo_name_from_url_is_rejected(tmp_path, source):
    with pytest.raises(ClickException, match="Invalid repository"):
        resolve_item_cache_paths("item", "1.0.0", source, tmp_path)
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    "value",
    [None, "", "   ", 3, "/abs/main.yml", "../x.yml", "a/../../x.yml", ".", "a\0b"],
)
def test_resolve_item_file_rejects_paths_leaving_the_item(tmp_path, value):
    with pytest.raises(ClickException, match="pathToMainFile"):
        resolve_item_file(str(tmp_path), value, key="pathToMainFile")


def test_resolve_item_file_rejects_symlink_escape(tmp_path):
    item = tmp_path / "item"
    item.mkdir()
    (tmp_path / "outside").mkdir()
    (item / "link").symlink_to(tmp_path / "outside", target_is_directory=True)
    with pytest.raises(ClickException, match="inside the item directory"):
        resolve_item_file(str(item), "link/main.yml", key="pathToMainFile")


def test_resolve_item_file_accepts_nested_and_internal_symlink(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "main.yml").write_text("---\n")
    (tmp_path / "alias.yml").symlink_to(tmp_path / "a" / "main.yml")
    assert resolve_item_file(
        str(tmp_path), "a/main.yml", key="k", must_exist=True
    ) == str(tmp_path / "a" / "main.yml")
    assert resolve_item_file(
        str(tmp_path), "alias.yml", key="k", must_exist=True
    ) == str(tmp_path / "alias.yml")
    with pytest.raises(ClickException, match="no such file"):
        resolve_item_file(str(tmp_path), "a", key="k", must_exist=True)


def test_ansible_item_files_skip_existence_without_clone(tmp_path):
    """In dry-run the clone is skipped; containment is still checked."""
    missing = str(tmp_path / "not-cloned")
    main, requirements = resolve_ansible_item_files(
        "item", {"pathToMainFile": "main.yml"}, missing
    )
    assert main == f"{missing}/main.yml"
    assert requirements == f"{missing}/requirements.yml"
    with pytest.raises(ClickException, match="pathToMainFile"):
        resolve_ansible_item_files("item", {"pathToMainFile": "../x.yml"}, missing)
