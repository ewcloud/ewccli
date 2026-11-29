#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""SEC-04: confine filesystem paths derived from catalog/CLI values.

Item names, item versions and repository names end up in paths under
``~/.ewccli/outputs`` and in Ansible inventory filenames.  They are validated
with a strict allowlist and every generated path is resolved and checked to
still live inside its base directory.  Error messages are deliberately static
so an untrusted value is never reflected back to the user or into the logs.
"""

import re
from pathlib import Path

# A single path component: no separators, no leading dot, no shell or URL
# metacharacters.  Dot, underscore, plus and hyphen cover the names and
# semantic versions used by the community hub (e.g. ``1.2.3-rc1+build``).
_SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")


class UnsafePathComponentError(ValueError):
    """Raised when a value cannot safely be used in a generated path."""


def validate_path_component(value: str, label: str = "path component") -> str:
    """Validate a single path component and return it unchanged.

    Values containing path separators, ``..``, absolute paths or null bytes
    are rejected before the value is used to build any filesystem path.
    """
    if not isinstance(value, str) or not value:
        raise UnsafePathComponentError(f"{label} must be a non-empty string")
    if "\x00" in value:
        raise UnsafePathComponentError(f"{label} must not contain null bytes")
    if value in (".", ".."):
        raise UnsafePathComponentError(f"{label} must not be '.' or '..'")
    if not _SAFE_COMPONENT.fullmatch(value):
        raise UnsafePathComponentError(
            f"{label} may only contain letters, digits and '.', '_', '+', '-'"
        )
    # Defence in depth: a validated component must be exactly one path name.
    if Path(value).is_absolute() or Path(value).name != value:
        raise UnsafePathComponentError(f"{label} must be a single path component")
    return value


def confined_path(base: str | Path, *components: str) -> Path:
    """Join validated components to ``base`` and require containment.

    The base and the result are resolved (following symlinks) and the result
    must be inside the resolved base directory, so even an unexpected value
    cannot escape via ``..`` or a symlink.
    """
    base_path = Path(base).resolve()
    candidate = base_path
    for component in components:
        candidate = candidate / validate_path_component(component)
    resolved = candidate.resolve()
    if not resolved.is_relative_to(base_path):
        raise UnsafePathComponentError("path escapes its base directory")
    return resolved


def confined_relative_path(base: str | Path, relative: str) -> Path:
    """Resolve a catalog-provided relative path and confine it to ``base``.

    Unlike :func:`confined_path`, this helper accepts nested paths such as
    ``playbooks/item/main.yml`` while still refusing ``..`` segments,
    absolute paths and null bytes.
    """
    if not isinstance(relative, str) or not relative:
        raise UnsafePathComponentError("catalog path must be a non-empty string")
    if "\x00" in relative:
        raise UnsafePathComponentError("catalog path must not contain null bytes")
    if Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise UnsafePathComponentError("catalog path must be relative without '..'")

    base_path = Path(base).resolve()
    resolved = (base_path / relative).resolve()
    if not resolved.is_relative_to(base_path):
        raise UnsafePathComponentError("path escapes its base directory")
    return resolved


def build_item_output_path(base: str | Path, item: str, version: str) -> Path:
    """Build ``base/{item}-{version}`` after validating both components."""
    safe_item = validate_path_component(item, "item name")
    safe_version = validate_path_component(version, "item version")
    return confined_path(base, f"{safe_item}-{safe_version}")
