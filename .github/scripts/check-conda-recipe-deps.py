#!/usr/bin/env python3
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details

"""Check that conda/recipe.yaml declares the same requirements as pyproject.toml.

The conda recipe repeats the dependency list of pyproject.toml using conda
package names. If the two drift apart, the conda build in CI no longer tests
what gets released, which has lead to failed conda-forge builds in the past.
"""

import re
import sys
import tomllib
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = REPO_ROOT / "pyproject.toml"
RECIPE = REPO_ROOT / "conda" / "recipe.yaml"

# PyPI distributions whose conda-forge package has a different name.
PYPI_TO_CONDA = {"kubernetes": "python-kubernetes"}

# Recipe entries without a PyPI counterpart.
CONDA_ONLY = {"python", "pip", "__unix"}

_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9_][A-Za-z0-9._-]*)\s*([^;]*?)\s*$")


def parse_requirement(requirement: str, rename: bool) -> tuple[str, str]:
    match = _REQUIREMENT.match(requirement)
    if match is None:
        raise ValueError(f"Unsupported requirement: {requirement!r}")
    name = re.sub(r"[-_.]+", "-", match.group(1)).lower()
    if rename:
        name = PYPI_TO_CONDA.get(name, name)
    return name, match.group(2).replace(" ", "")


def conda_requirements(entries: list[object]) -> dict[str, str]:
    requirements = {}
    for entry in entries:
        if not isinstance(entry, str):
            raise ValueError(f"Unsupported recipe entry: {entry!r}")
        if entry.split(maxsplit=1)[0] in CONDA_ONLY:
            continue
        name, spec = parse_requirement(entry, rename=False)
        requirements[name] = spec
    return requirements


def compare(section: str, pypi: list[str], conda: list[object]) -> list[str]:
    expected = dict(parse_requirement(req, rename=True) for req in pypi)
    actual = conda_requirements(conda)
    return [
        f"requirements.{section}: {name}: pyproject.toml has {expected.get(name)!r}, "
        f"conda/recipe.yaml has {actual.get(name)!r}"
        for name in sorted(expected.keys() | actual.keys())
        if expected.get(name) != actual.get(name)
    ]


def main() -> int:
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    recipe = yaml.safe_load(RECIPE.read_text(encoding="utf-8"))
    errors = compare(
        "run", project["project"]["dependencies"], recipe["requirements"]["run"]
    )
    errors += compare(
        "host", project["build-system"]["requires"], recipe["requirements"]["host"]
    )
    for error in errors:
        print(f"::error file=conda/recipe.yaml::{error}")
    if errors:
        return 1
    print("conda/recipe.yaml requirements match pyproject.toml")
    return 0


if __name__ == "__main__":
    sys.exit(main())
