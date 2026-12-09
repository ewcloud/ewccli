#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Tests for the allowlisted catalog type parser."""

import pytest
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

from ewccli.commands.hub.catalog_types import parse_catalog_type
from ewccli.commands.hub.catalog_types import UnsupportedCatalogTypeError


@pytest.mark.parametrize(
    "expression,expected",
    [
        ("str", str),
        ("int", int),
        ("bool", bool),
        ("Any", Any),
        ("List[str]", List[str]),
        ("list[str]", list[str]),
        ("Dict[str, int]", Dict[str, int]),
        ("dict[str, int]", dict[str, int]),
        ("Tuple[str, int]", Tuple[str, int]),
        ("Optional[str]", Optional[str]),
        ("Union[str, int]", Union[str, int]),
        ("typing.List[int]", List[int]),
        ("Literal['a', 'b']", Literal["a", "b"]),
    ],
)
def test_supported_catalog_types_are_parsed(expression, expected):
    """Catalog schemas keep working with common typing expressions."""
    assert parse_catalog_type(expression) == expected


def test_pep604_union_is_parsed_without_evaluation():
    """Modern ``X | Y`` annotations are resolved from the allowlist."""
    parsed = parse_catalog_type("str | None")
    assert getattr(parsed, "__args__", None) == (str, type(None))


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('true')",
        "eval('1')",
        "(lambda: 1)()",
        "os.system('true')",
        "str.__class__",
        "typing.List[str].__class__",
        "List[__import__('os').system]",
        "str[int]",
        "[str]",
        "List[str]; __import__('os')",
        "UnknownType",
        "Literal[str]",
        "Optional[str, int]",
        "List[str | __import__('os')]",
    ],
)
def test_executable_or_unsupported_expressions_are_rejected(expression):
    """Calls, attributes, unknown names and bad arities never reach evaluation."""
    with pytest.raises(UnsupportedCatalogTypeError):
        parse_catalog_type(expression)


@pytest.mark.parametrize("expression", ["", "   ", None, 42, "List[" + "str," * 100 + "]"])
def test_malformed_or_oversized_expressions_are_rejected(expression):
    """Empty, non-string and oversized declarations fail closed."""
    with pytest.raises(UnsupportedCatalogTypeError):
        parse_catalog_type(expression)


def test_error_message_names_the_unsupported_expression():
    """Operators get an actionable message instead of a silent ``Any`` fallback."""
    with pytest.raises(UnsupportedCatalogTypeError) as exc_info:
        parse_catalog_type("__import__('os')")

    assert "unsupported type declaration" in str(exc_info.value)
    assert "__import__" in str(exc_info.value)
