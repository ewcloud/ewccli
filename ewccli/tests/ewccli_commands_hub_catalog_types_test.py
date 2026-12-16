#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Tests for parsing catalogue inputSpec type declarations (issue #229)."""

from typing import Optional, Union

import pytest
from pydantic import ValidationError, create_model

from ewccli.commands.hub import hub_catalog_types
from ewccli.commands.hub.hub_catalog_types import (
    MAX_TYPE_DECLARATION_LENGTH,
    CatalogTypeError,
    build_input_model,
    parse_catalog_type,
    parse_input_spec_types,
    parse_output_spec_types,
)


@pytest.mark.parametrize(
    "type_expr,expected",
    [
        ("str", str),
        ("int", int),
        ("float", float),
        ("bool", bool),
        (" str ", str),
        ("List[str]", list[str]),
        ("Dict[str, int]", dict[str, int]),
        ("Dict[str, List[str]]", dict[str, list[str]]),
        ("List[Dict[str, Optional[int]]]", list[dict[str, Optional[int]]]),
        ("Optional[List[str]]", Optional[list[str]]),
        ("Union[str, int]", Union[str, int]),
        ("Union[str, int, None]", Optional[Union[str, int]]),
    ],
)
def test_supported_declarations(type_expr, expected):
    assert parse_catalog_type(type_expr) == expected
    # Every supported declaration must also be usable as a pydantic field.
    create_model("Probe", foo=(parse_catalog_type(type_expr), ...))


@pytest.mark.parametrize(
    "type_expr",
    [
        # Dropped from the allowlist: not producible from YAML input, or misleading.
        "bytes",
        "set",
        "Set[int]",
        "frozenset",
        "FrozenSet[str]",
        "tuple",
        "Tuple[int, str]",
        "Tuple[int, ...]",
        "List[...]",
        "Dict[List[int], str]",
        "Dict[int, str]",
        # Disallowed by the maintainers: no unchecked values, no lowercase generics.
        "Any",
        "Optional[Any]",
        "List[Any]",
        "Dict[str, Any]",
        "list",
        "dict",
        "List",
        "Dict",
        "list[int]",
        "dict[str, int]",
        "Dict[str, list[str]]",
        "type[str]",
        "optional[str]",
        "union[str, int]",
        "str | None",
        "str | int",
        "List[str | int]",
        "Optional[str | int]",
        # Unsupported typing constructs and spellings.
        "Literal['a', 'b']",
        "Annotated[str, 'x']",
        "typing.List[str]",
        "None",
        "Optional[None]",
        # Wrong number of type parameters.
        "List[int, str]",
        "Dict[str]",
        "Optional[int, str]",
        "Union[str]",
        "str[int]",
        # Not a type at all.
        "'str'",
        "List['str']",
        "str & int",
        "1",
        "List[",
        "",
        "   ",
    ],
)
def test_unsupported_declarations_are_rejected(type_expr):
    with pytest.raises(CatalogTypeError):
        parse_catalog_type(type_expr)


@pytest.mark.parametrize("type_expr", [None, 5, ["str"], {"str": 1}])
def test_non_string_declarations_are_rejected(type_expr):
    with pytest.raises(CatalogTypeError, match="non-empty string"):
        parse_catalog_type(type_expr)


def test_overlong_declaration_is_rejected_before_parsing():
    nested = "Optional[" * 2000 + "str" + "]" * 2000
    with pytest.raises(CatalogTypeError, match=str(MAX_TYPE_DECLARATION_LENGTH)):
        parse_catalog_type(nested)


def test_injection_is_never_executed(tmp_path):
    marker = tmp_path / "executed"
    payload = f"__import__('pathlib').Path({str(marker)!r}).touch() or str"
    with pytest.raises(CatalogTypeError):
        parse_catalog_type(payload)
    assert not marker.exists()


def test_input_spec_maps_names_to_types():
    spec = [
        {"name": "a", "type": "str"},
        {"name": "b", "type": "Optional[List[str]]", "default": None},
    ]
    assert parse_input_spec_types(spec) == {"a": str, "b": Optional[list[str]]}


@pytest.mark.parametrize("spec", [None, []])
def test_empty_input_spec(spec):
    assert parse_input_spec_types(spec) == {}


@pytest.mark.parametrize(
    "spec,message",
    [
        ([{"name": "foo"}], "input 'foo' has no 'type'"),
        ([{"type": "str"}], "inputSpec entry #1 has no valid 'name'"),
        ([{"name": "a", "type": "str"}, "oops"], "inputSpec entry #2"),
        ({"name": "foo", "type": "str"}, "inputSpec must be a list"),
        (
            [{"name": "foo", "type": "int"}, {"name": "foo", "type": "str"}],
            "input 'foo' is declared twice",
        ),
        (
            [{"name": "foo", "type": "Set[int]"}],
            "input 'foo' declares type 'Set\\[int\\]'",
        ),
    ],
)
def test_input_spec_errors_name_the_entry(spec, message):
    with pytest.raises(CatalogTypeError, match=message):
        parse_input_spec_types(spec)


@pytest.mark.parametrize("name", ["_private", "__init__", "_"])
def test_underscore_input_names_are_rejected(name):
    """pydantic would make these private attributes that are never validated."""
    with pytest.raises(CatalogTypeError, match="must not start with '_'"):
        parse_input_spec_types([{"name": name, "type": "str"}])


@pytest.mark.parametrize("name", ["model_config", "model_dump", "model_validate"])
def test_input_names_pydantic_refuses_are_catalog_errors(name):
    """Names that make create_model fail are reported, naming the input."""
    with pytest.raises(CatalogTypeError, match=f"input '{name}' cannot be validated"):
        build_input_model([{"name": name, "type": "str"}])


@pytest.mark.filterwarnings("ignore:Field name .* shadows an attribute:UserWarning")
@pytest.mark.parametrize(
    "name",
    ["model", "model_name", "model_version", "json", "schema", "copy", "port"],
)
def test_ordinary_input_names_are_accepted_and_validated(name):
    model = build_input_model([{"name": name, "type": "int"}])
    model(**{name: 1})
    with pytest.raises(ValidationError):
        model(**{name: "not an int"})


def test_echoed_declaration_is_truncated():
    declaration = "Unknown" + "x" * 150
    with pytest.raises(CatalogTypeError) as error:
        parse_input_spec_types([{"name": "foo", "type": declaration}])
    assert declaration not in str(error.value)
    assert "..." in str(error.value)


def test_build_input_model_requires_and_checks_every_input():
    model = build_input_model(
        [{"name": "a", "type": "int"}, {"name": "b", "type": "List[str]"}]
    )
    model(a=1, b=["x"])
    with pytest.raises(ValidationError):
        model(a=1)
    with pytest.raises(ValidationError):
        model(a=1, b=[[]])


def test_build_input_model_names_the_field_when_building_fails(monkeypatch):
    """If pydantic ever refuses a field, the catalogue error still names the input."""
    real_create_model = hub_catalog_types.create_model

    def refuse_b(model_name, **fields):
        if "b" in fields:
            raise TypeError("refused")
        return real_create_model(model_name, **fields)

    monkeypatch.setattr(hub_catalog_types, "create_model", refuse_b)
    with pytest.raises(CatalogTypeError, match="input 'b' cannot be validated: refused"):
        build_input_model([{"name": "a", "type": "int"}, {"name": "b", "type": "str"}])


@pytest.mark.parametrize(
    "type_expr,message",
    [
        ("Set[int]", "'Set' is not a supported type"),
        ("Tuple[int, str]", "'Tuple' is not a supported type"),
        ("Lisst[int]", "'Lisst' is not a supported type"),
        ("typing.List[str]", "'typing.List' is not a supported type"),
        ("str[int]", "'str' does not take type parameters"),
        ("Any[int]", "'Any' is not a supported type"),
    ],
)
def test_unknown_generic_is_reported_as_unsupported(type_expr, message):
    with pytest.raises(CatalogTypeError, match=message):
        parse_catalog_type(type_expr)


@pytest.mark.parametrize(
    "type_expr,message",
    [
        ("Any", "'Any' is not a supported type; declare a concrete type instead"),
        ("Optional[Any]", "'Any' is not a supported type; declare a concrete"),
        ("list", "'list' is not a supported type; use List\\[T\\] instead"),
        ("List", "'List' is not a supported type; use List\\[T\\] instead"),
        ("list[int]", "'list' is not a supported type; use List\\[T\\] instead"),
        ("dict", "'dict' is not a supported type; use Dict\\[str, T\\] instead"),
        ("Dict", "'Dict' is not a supported type; use Dict\\[str, T\\] instead"),
        ("dict[str, int]", "'dict' is not a supported type; use Dict\\[str, T\\]"),
    ],
)
def test_disallowed_types_suggest_the_supported_replacement(type_expr, message):
    with pytest.raises(CatalogTypeError, match=message):
        parse_catalog_type(type_expr)


@pytest.mark.parametrize(
    "type_expr", ["str | None", "str | int", "None | None", "List[str | int]"]
)
def test_pipe_union_syntax_suggests_union_or_optional(type_expr):
    with pytest.raises(
        CatalogTypeError,
        match="'\\|' is not supported; use Union\\[T1, T2, ...\\] or Optional\\[T\\]",
    ):
        parse_catalog_type(type_expr)


def test_other_operators_are_reported_as_unsupported():
    with pytest.raises(CatalogTypeError, match="'str & int' is not a supported type"):
        parse_catalog_type("str & int")


@pytest.mark.parametrize(
    "type_expr", ["Union[None, None]", "Optional[Union[None, None]]"]
)
def test_null_only_unions_are_rejected(type_expr):
    with pytest.raises(CatalogTypeError, match="other than None"):
        parse_catalog_type(type_expr)


@pytest.mark.parametrize(
    "type_expr,expected",
    [
        ("Union[str, str]", str),
        ("Union[str, int, str]", Union[str, int]),
        ("Optional[Union[str, None]]", Optional[str]),
        ("Union[Optional[str], None]", Optional[str]),
        ("Optional[Optional[str]]", Optional[str]),
    ],
)
def test_repeated_union_members_collapse_like_standard_typing(type_expr, expected):
    assert parse_catalog_type(type_expr) == expected


@pytest.mark.parametrize(
    "spec",
    [
        [{"name": "n" * 500}],
        [{"name": "n" * 500, "type": "Set[int]"}],
        [{"name": "n" * 500, "type": "str"}, {"name": "n" * 500, "type": "str"}],
    ],
)
def test_echoed_input_name_is_truncated(spec):
    with pytest.raises(CatalogTypeError) as error:
        parse_input_spec_types(spec)
    assert "n" * 61 not in str(error.value)
    assert "n" * 60 + "..." in str(error.value)


def test_declaration_length_cap_boundary():
    """The README documents a 200-character cap: 200 is accepted, 201 is not."""
    assert MAX_TYPE_DECLARATION_LENGTH == 200
    assert parse_catalog_type(" " * 197 + "str") is str
    with pytest.raises(CatalogTypeError, match="longer than 200 characters"):
        parse_catalog_type(" " * 198 + "str")


def test_echo_limit_boundary():
    """Echoed text is cut at exactly 60 characters."""
    exact = "U" * 60
    with pytest.raises(CatalogTypeError) as error:
        parse_input_spec_types([{"name": "foo", "type": exact}])
    assert f"declares type '{exact}':" in str(error.value)

    longer = "U" * 61
    with pytest.raises(CatalogTypeError) as error:
        parse_input_spec_types([{"name": "foo", "type": longer}])
    assert f"declares type '{exact}...':" in str(error.value)
    assert longer not in str(error.value)


def test_output_spec_maps_names_to_types():
    spec = [
        {"name": "host", "type": "str"},
        {"name": "ports", "type": "Optional[List[int]]"},
    ]
    assert parse_output_spec_types(spec) == {
        "host": str,
        "ports": Optional[list[int]],
    }


@pytest.mark.parametrize("spec", [None, []])
def test_empty_output_spec(spec):
    assert parse_output_spec_types(spec) == {}


@pytest.mark.parametrize(
    "spec,message",
    [
        ([{"name": "out"}], "output 'out' has no 'type'"),
        ([{"type": "str"}], "outputSpec entry #1 has no valid 'name'"),
        ({"name": "out", "type": "str"}, "outputSpec must be a list"),
        (
            [{"name": "out", "type": "int"}, {"name": "out", "type": "str"}],
            "output 'out' is declared twice",
        ),
        ([{"name": "out", "type": "Any"}], "output 'out' declares type 'Any'"),
        ([{"name": "out", "type": "list[str]"}], "output 'out' declares type"),
        ([{"name": "out", "type": "str | None"}], "output 'out' declares type"),
        ([{"name": "out", "type": "Set[int]"}], "output 'out' declares type"),
    ],
)
def test_output_spec_follows_the_input_type_rules(spec, message):
    with pytest.raises(CatalogTypeError, match=message):
        parse_output_spec_types(spec)


def test_output_names_are_not_restricted_like_input_names():
    """Only input names become pydantic fields, so '_' and model_* are fine here."""
    spec = [{"name": "_internal", "type": "str"}, {"name": "model_config", "type": "int"}]
    assert parse_output_spec_types(spec) == {"_internal": str, "model_config": int}


def test_echoed_underscore_name_is_truncated():
    with pytest.raises(CatalogTypeError) as error:
        parse_input_spec_types([{"name": "_" + "n" * 500, "type": "str"}])
    assert "_" + "n" * 59 + "..." in str(error.value)
    assert "n" * 60 not in str(error.value)
