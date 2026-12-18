#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""CLI EWC Hub: EWC Hub interaction utils methods."""

import os
import shutil
import tempfile
from dataclasses import dataclass
from typing import Optional, List, Tuple, Dict
from pathlib import Path
from urllib.parse import quote, urlparse

import rich_click as click
from rich.console import Console

from ewccli.enums import HubItemCLIKeys
from ewccli.enums import HubItemTechnologyAnnotation
from ewccli.logger import get_logger

_LOGGER = get_logger(__name__)


console = Console()


def verify_item_is_deployable(item_info: Dict[str, str]) -> bool:  # noqa: CCR001
    """Verify item is deployable"""
    annotations = item_info.get("annotations")
    check_deployable = 0

    if annotations:
        raw = (
            annotations.get("technology")
            if isinstance(annotations, dict)
            else annotations
        )
        if raw is None:
            technology_annotations: list[str] = []
        else:
            technology_annotations = [x.strip() for x in raw.split(",") if x.strip()]

        for tech_annotation in technology_annotations:
            if tech_annotation in [item.value for item in HubItemTechnologyAnnotation]:
                check_deployable += 1

            if check_deployable:
                break

    if not check_deployable:
        _LOGGER.warning(
            "You selected an item that cannot be deployed. "
            "Only items with the following technology annotations are allowed "
            f"into the EWCCLI: {[item.value for item in HubItemTechnologyAnnotation]}. "
            "Exiting."
        )
        return False

    return True


def prepare_missing_inputs_error_message(missing_inputs: List[str]) -> str:
    """Prepare missing item inputs message."""
    missing_count = len(missing_inputs)
    lines = [f"Missing {missing_count} required item input(s):"]
    lines += [f"- {input_name}" for input_name in missing_inputs]

    return "\n".join(lines)


def extract_annotations(
    annotations: Optional[Dict[str, str]] = None,
) -> Tuple[List[str], List[str]]:
    """Extract annotations from item info."""
    annotations_category: List[str] = []
    annotations_technology: List[str] = []

    if not annotations:
        return annotations_category, annotations_technology

    annotations_category = [
        c.strip() for c in annotations.get("category", "").split(",")
    ]
    annotations_technology = [
        c.strip() for c in annotations.get("technology", "").split(",")
    ]

    return annotations_category, annotations_technology


def classify_source(source: str) -> str:
    """
    Classify a source string as:
      - 'github'     → GitHub HTTPS repo URL compatible with check_github_repo_accessible()
      - 'directory'  → local directory
      - 'unknown'    → neither

    Notes:
    - GitHub URLs must be HTTPS and like:
        https://github.com/user/repo
        https://github.com/user/repo.git
    """
    path = Path(source)

    # 1. GitHub URL (only the HTTPS format supported by your check method)
    if is_github_https_url(source):
        return "github"

    # 2. Local directory
    if path.exists() and path.is_dir() and any(path.iterdir()) and path.is_absolute():
        return "directory"

    # 3. Unknown
    raise click.BadParameter(
        f"Source provided: {source} is not a valid GitHub repo URL"
        " or an absolute path to a local directory with content."
    )


def github_repo_path_parts(source: str) -> Optional[Tuple[str, str]]:
    """Split an HTTPS GitHub repository URL into owner and repository name.

    Trailing slashes and a ``.git`` suffix are ignored, so
    ``https://github.com/org/repo``, ``.../repo.git``, ``.../repo/`` and
    ``.../repo.git/`` all give ``("org", "repo")``.

    :param source: Source URL from the catalogue.
    :returns: Tuple of (owner, repository), or None when the source is not
        an HTTPS GitHub URL of exactly one repository.
    """
    parsed = urlparse(source)
    path = parsed.path.strip("/").removesuffix(".git").strip("/")
    parts = path.split("/")

    if (
        parsed.scheme != "https"
        or parsed.netloc != "github.com"
        or len(parts) != 2  # must be exactly owner/repo
    ):
        return None
    return parts[0], parts[1]


def github_repo_name(source: str) -> str:
    """Return the repository name of an HTTPS GitHub URL.

    :param source: Source URL from the catalogue.
    :returns: The repository name, or an empty string when the source is
        not an HTTPS GitHub repository URL.
    """
    parts = github_repo_path_parts(source)
    return parts[1] if parts else ""


def is_github_https_url(source: str) -> bool:
    """
    Detect ONLY HTTPS GitHub URLs that your check_github_repo_accessible()
    implementation can handle.
    """
    return github_repo_path_parts(source) is not None


@dataclass(frozen=True)
class ItemCachePaths:
    """Validated locations of an item clone inside the deployment output root.

    :param command_path: Cache directory of one item version.
    :param repo_name: Name of the repository directory inside command_path.
    :param repo_path: Repository working copy (command_path / repo_name).
    """

    command_path: Path
    repo_name: str
    repo_path: Path


def is_valid_path_component(name: str) -> bool:
    """Check that a name is exactly one directory entry below its parent.

    :param name: Candidate file or directory name.
    :returns: False for empty names, ``.``, ``..`` and names containing a
        path separator or a NUL byte.
    """
    if not name or name in (".", ".."):
        return False
    return not any(separator in name for separator in ("/", "\\", "\0"))


def ensure_inside(path: Path, root: Path) -> Path:
    """Resolve a path and require it to be strictly inside a root directory.

    Symlinks are resolved on both sides, so a link pointing outside of the
    root is rejected, and so is the root itself.

    :param path: Path to check (does not need to exist).
    :param root: Directory the path must stay inside.
    :returns: The resolved path.
    :raises ValueError: If the resolved path is the root or outside of it.
    """
    resolved_root = root.resolve()
    target = path.resolve()
    if target == resolved_root or not target.is_relative_to(resolved_root):
        raise ValueError(f"'{path}' must remain inside '{root}'.")
    return target


def validated_repo_path(command_path: Path, repo_name: str, output_root: Path) -> Path:
    """Build the repository path and check it cannot escape the output root.

    :param command_path: Cache directory the repository is cloned into.
    :param repo_name: Name of the repository directory inside command_path.
    :param output_root: Trusted directory everything must stay inside.
    :returns: The (unresolved) repository path.
    :raises ValueError: If the name is not a single path component, or the
        path resolves to or outside the root, or is a symlink.
    """
    if not is_valid_path_component(repo_name):
        raise ValueError(f"Invalid repository directory name '{repo_name}'.")

    repo_path = command_path / repo_name
    ensure_inside(repo_path, output_root)
    if repo_path.is_symlink():
        raise ValueError(f"Repository path '{repo_path}' must not be a symlink.")
    return repo_path


def replace_directory(new_dir: Path, target: Path) -> None:
    """Move a prepared directory onto a target, keeping the target on failure.

    Both directories must be in the same parent directory, so every move is a
    rename on one filesystem. The existing target is first moved aside into a
    temporary directory next to it; if the new directory cannot take its
    place, the target is moved back. The old copy is only deleted once the
    new one is in place.

    :param new_dir: Prepared directory, a sibling of the target.
    :param target: Directory to replace (it may be missing).
    :raises ValueError: If the directories are not siblings or the target is
        a symlink.
    :raises OSError: If a move fails. The target is then left as it was; if
        even moving it back fails, it is kept in the ``.<name>.old-*``
        directory instead of being deleted.
    """
    parent = target.parent
    if new_dir.parent != parent:
        raise ValueError(f"'{new_dir}' must be in the same directory as '{target}'.")
    if target.is_symlink():
        raise ValueError(f"'{target}' must not be a symlink.")

    backup_dir = Path(tempfile.mkdtemp(prefix=f".{target.name}.old-", dir=parent))
    old_copy = backup_dir / target.name
    try:
        if target.exists():
            os.replace(target, old_copy)
        os.replace(new_dir, target)
    except OSError:
        if old_copy.exists():
            # Restore the old copy. Should this fail too, it stays in
            # backup_dir: never delete the only remaining working copy.
            os.replace(old_copy, target)
        backup_dir.rmdir()
        raise
    # The new copy is in place: only now is the old one deleted.
    shutil.rmtree(backup_dir, ignore_errors=True)


def resolve_item_cache_paths(
    item: str, version: Optional[str], source: str, output_root: Path
) -> ItemCachePaths:
    """Compute and validate where a GitHub item is cloned, before any disk change.

    Catalogue values are percent-encoded into a single cache directory
    component, so ``item`` and ``version`` can never add path levels. The
    original version is still used as Git ref by the caller.

    :param item: Item key from the catalogue.
    :param version: Item version from the catalogue.
    :param source: Item source URL from the catalogue.
    :param output_root: Trusted deployment output root.
    :returns: The validated cache paths.
    :raises click.ClickException: If the paths would escape the output root.
    """
    cache_name = f"{quote(str(item), safe='')}-{quote(str(version), safe='')}"
    command_path = output_root / cache_name
    repo_name = github_repo_name(source)

    try:
        repo_path = validated_repo_path(command_path, repo_name, output_root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise click.ClickException(
            f"Invalid repository deployment path for source '{source}': {exc}"
        ) from exc

    return ItemCachePaths(
        command_path=command_path, repo_name=repo_name, repo_path=repo_path
    )


def _check_item_relative_path(
    base: Path, relative_path: object, must_exist: bool
) -> None:
    """Check that a catalogue path points to a file inside the item directory.

    :param base: Item directory.
    :param relative_path: Path taken from the catalogue.
    :param must_exist: When True, the path must be an existing file.
    :raises ValueError: If the path is empty, absolute, contains a NUL byte,
        resolves to or outside the item directory, or does not exist when
        required.
    """
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("expected a non-empty path relative to the item directory.")
    if "\0" in relative_path:
        raise ValueError("the path must not contain NUL bytes.")
    if Path(relative_path).is_absolute():
        raise ValueError("expected a path relative to the item directory.")

    target = base / relative_path
    try:
        ensure_inside(target, base)
    except ValueError:
        raise ValueError(
            "the path must stay inside the item directory"
            " (through '..' or a symlink it leads outside of it)."
        ) from None
    if must_exist and not target.is_file():
        raise ValueError("no such file in the item directory.")


def resolve_item_file(
    working_directory: str, relative_path: object, key: str, must_exist: bool = False
) -> str:
    """Resolve a catalogue file path, confined to the item directory.

    :param working_directory: Item directory (clone or local source).
    :param relative_path: Path taken from the catalogue.
    :param key: Catalogue key the path comes from, used in error messages.
    :param must_exist: When True, the path must be an existing file.
    :returns: The path joined to the item directory.
    :raises click.ClickException: If the path is not confined to the item.
    """
    base = Path(working_directory)
    try:
        _check_item_relative_path(base.resolve(), relative_path, must_exist)
    except (OSError, RuntimeError, ValueError) as exc:
        raise click.ClickException(f"Invalid {key} {relative_path!r}: {exc}") from exc
    return str(base / str(relative_path))


def resolve_ansible_item_files(
    item: str, item_info_values: Dict[str, object], working_directory_path: str
) -> Tuple[str, str]:
    """Resolve the playbook and role requirements files of an Ansible item.

    :param item: Item key from the catalogue.
    :param item_info_values: ``values`` section of the item metadata.
    :param working_directory_path: Item directory (clone or local source).
    :returns: Tuple of (playbook path, requirements file path).
    :raises click.ClickException: If the playbook is not set, or a path is
        not confined to the item directory.
    """
    main_key = HubItemCLIKeys.PATH_TO_MAIN_FILE.value
    requirements_key = HubItemCLIKeys.PATH_TO_REQUIREMENTS_FILE.value

    main_file_relative_path = item_info_values.get(main_key)
    if not main_file_relative_path:
        raise click.ClickException(
            f"{main_key} key for {item} is not set."
            " The Ansible playbook item cannot be installed."
        )

    requirements_file_relative_path = item_info_values.get(requirements_key)
    if requirements_file_relative_path is None:
        requirements_file_relative_path = "requirements.yml"

    # The clone is skipped in dry-run mode: the playbook can only be required
    # to exist when the item directory is there.
    main_file_path = resolve_item_file(
        working_directory_path,
        main_file_relative_path,
        key=main_key,
        must_exist=Path(working_directory_path).is_dir(),
    )
    requirements_file_path = resolve_item_file(
        working_directory_path, requirements_file_relative_path, key=requirements_key
    )
    return main_file_path, requirements_file_path
