#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""CLI EWC Hub: EWC Hub interaction utils methods."""

from typing import Any, Optional, List, Tuple, Dict
from pathlib import Path
from urllib.parse import urlparse

import rich_click as click
from rich.console import Console

from ewccli.enums import HubItemTechnologyAnnotation
from ewccli.logger import get_logger
from ewccli.secrets import is_sensitive_item_input
from ewccli.secrets import sensitive_input_env_name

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


def prepare_missing_inputs_error_message(
    missing_inputs: List[str],
    item_info_input_spec: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Prepare missing item inputs message.

    When the catalog input spec is available, inputs flagged as sensitive are
    reported separately with the exact masked environment variable that must
    provide them. All other missing inputs keep the simple ``key=value``
    guidance.
    """
    missing_count = len(missing_inputs)
    lines = [f"Missing {missing_count} required item input(s):"]

    missing_names = set(missing_inputs)
    sensitive_env_names = {
        str(entry["name"]): sensitive_input_env_name(str(entry["name"]))
        for entry in item_info_input_spec or []
        if entry.get("name") in missing_names and is_sensitive_item_input(entry)
    }

    if not sensitive_env_names:
        lines += [f"- {input_name}" for input_name in missing_inputs]
        return "\n".join(lines)

    sensitive_missing = [
        input_name
        for input_name in missing_inputs
        if input_name in sensitive_env_names
    ]
    regular_missing = [
        input_name
        for input_name in missing_inputs
        if input_name not in sensitive_env_names
    ]

    lines += [
        "",
        "Sensitive inputs (set these masked variables from a secret manager or "
        "CI before running; do NOT pass them with --item-inputs or "
        "EWC_CLI_ITEM_INPUTS):",
    ]
    lines += [
        f"  - {input_name}: export {sensitive_env_names[input_name]}=<secret>"
        for input_name in sensitive_missing
    ]

    if regular_missing:
        lines += [
            "",
            "Non-sensitive inputs (provide as key=value with --item-inputs "
            "or EWC_CLI_ITEM_INPUTS):",
        ]
        lines += [f"  - {input_name}" for input_name in regular_missing]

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


def is_github_https_url(source: str) -> bool:
    """
    Detect ONLY HTTPS GitHub URLs that your check_github_repo_accessible()
    implementation can handle.
    """
    # Strip .git if present
    if source.endswith(".git"):
        source = source[:-4]

    # Normalize slashes
    source = source.rstrip("/")

    parsed = urlparse(source)

    if parsed.scheme != "https":
        return False
    if parsed.netloc != "github.com":
        return False

    parts = parsed.path.strip("/").split("/")
    return len(parts) == 2  # must be exactly owner/repo
