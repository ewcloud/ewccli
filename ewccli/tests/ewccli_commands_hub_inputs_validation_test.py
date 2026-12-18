#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Tests for EWC hub command inputs validation."""

import pytest
from pydantic import BaseModel

from ewccli.commands.hub.hub_utils import prepare_missing_inputs_error_message
from ewccli.commands.hub.hub_catalog_types import CatalogTypeError
from ewccli.commands.hub.hub_command import validate_item_input_types
from ewccli.commands.hub.hub_command import check_missing_required_inputs
from ewccli.commands.hub.hub_command import _decode_item_inputs


# ---------------------
# Pydantic Models for Tests
# ---------------------


class ItemSchemaEntry(BaseModel):
    """Represents one schema entry specifying the name of the field and the expected type."""

    name: str
    type: str


# Realistic valid inputs
@pytest.fixture
def valid_inputs() -> dict:
    """Returns a valid set of IPA configuration inputs for testing."""
    return {
        "password_allowed_ip_ranges": ["10.0.0.0/24", "192.168.1.0/24"],
        "ipa_client_hostname": "fra-new-test",
        "ipa_server_hostname": "ipa",
        "ipa_admin_username": "admintest",
        "ipa_domain": "testfra.ewc",
        "ipa_admin_password": "wsdsdsdsd",
    }


# Realistic schema
@pytest.fixture
def item_schema() -> list:
    """Returns a list of schema entries corresponding to the IPA inputs."""
    entries = [
        ItemSchemaEntry(name="password_allowed_ip_ranges", type="List[str]"),
        ItemSchemaEntry(name="ipa_client_hostname", type="str"),
        ItemSchemaEntry(name="ipa_domain", type="str"),
        ItemSchemaEntry(name="ipa_admin_password", type="str"),
        ItemSchemaEntry(name="ipa_admin_username", type="str"),
        ItemSchemaEntry(name="ipa_server_hostname", type="str"),
    ]
    return [e.model_dump() for e in entries]


# -----------------------------
# Tests
# -----------------------------


@pytest.mark.parametrize(
    "field,value",
    [
        ("password_allowed_ip_ranges", [123]),  # List[str] expected
        ("password_allowed_ip_ranges", [None]),  # None not allowed inside list
        ("password_allowed_ip_ranges", "not-a-list"),  # wrong type
        ("ipa_client_hostname", 456),  # should be str
        ("ipa_domain", True),  # should be str
        ("ipa_admin_password", {}),  # should be str
        ("ipa_admin_username", []),  # should be str
    ],
)
def test_invalid_inputs_return_error(item_schema, valid_inputs, field, value):
    """Test that invalid inputs return an error message string."""
    invalid_data = valid_inputs.copy()
    invalid_data[field] = value
    result = validate_item_input_types(invalid_data, item_schema)

    # The function should return a non-empty string containing the field name
    assert result != ""
    assert field in result
    assert "expected type" in result


# ------------------------------------------------------------
# Valid list and Optional inputs
# ------------------------------------------------------------


def test_list_of_strings_valid(item_schema, valid_inputs):
    modified = valid_inputs.copy()
    modified["password_allowed_ip_ranges"] = ["a", "b"]

    result = validate_item_input_types(modified, item_schema)
    assert result == ""


def test_list_empty_valid(item_schema, valid_inputs):
    modified = valid_inputs.copy()
    modified["password_allowed_ip_ranges"] = []

    result = validate_item_input_types(modified, item_schema)
    assert result == ""


def test_optional_list_none_valid():
    schema = [{"name": "foo", "type": "Optional[List[str]]"}]
    parsed = {"foo": None}

    result = validate_item_input_types(parsed, schema)
    assert result == ""


def test_none_schema_returns_empty_string(valid_inputs):
    """Test that passing None as the schema returns empty string without error."""
    assert validate_item_input_types(valid_inputs, None) == ""


def test_none_parsed_inputs_returns_empty_string(item_schema):
    """Test that passing None as parsed_inputs returns an empty string."""
    assert validate_item_input_types(None, item_schema) == ""


# ------------------------------------------------------------
# Literal parsing cases
# ------------------------------------------------------------


def test_unquoted_list_string_is_invalid():
    """
    Your implementation treats a quoted list string (\"['a','b']\") as invalid for List[str].
    """
    parsed_inputs = {"list_key": "['a','b']"}
    schema = [{"name": "list_key", "type": "List[str]"}]

    result = validate_item_input_types(parsed_inputs, schema)

    assert result != ""
    assert "list_key" in result
    assert "expected type: List[str]" in result


def test_real_unquoted_list_failure():
    """
    Simulate user passing:
        --item-input list_key=[a,b]
    which cannot be literal_eval'ed and becomes a raw string "[a,b]".
    """

    parsed_inputs = {"list_key": "[a,b]"}  # cannot literal_eval correctly
    schema = [{"name": "list_key", "type": "List[str]"}]

    result = validate_item_input_types(parsed_inputs, schema)

    assert result != ""
    assert "expected type: List[str]" in result


def test_parsing_of_literal_eval_strings_fails_for_list():
    """
    literal_eval is not used in your real implementation for list parsing.
    The string \"['a','b']\" is invalid.
    """
    ctx_values = [("names", "['a','b']")]

    parsed = dict(ctx_values)

    schema = [{"name": "names", "type": "List[str]"}]
    result = validate_item_input_types(parsed, schema)

    assert result != ""


# ------------------------------------------------------------
# Required inputs tests
# ------------------------------------------------------------

# Sample required inputs definition
REQUIRED_INPUTS = [
    {"name": "ipa_client_hostname", "type": "str"},
    {"name": "ipa_domain", "type": "str"},
    {"name": "ipa_admin_password", "type": "str"},
]


def test_no_required_inputs():
    """If no required inputs are defined, should return an empty list."""
    assert (
        check_missing_required_inputs(parsed_inputs={}, required_item_inputs=[]) == []
    )


def test_all_required_inputs_provided():
    """Should return empty list when all required inputs are provided."""
    parsed_inputs = {
        "ipa_client_hostname": "fra-new-test",
        "ipa_domain": "testfra.ewc",
        "ipa_admin_password": "secret123",
    }
    missing = check_missing_required_inputs(
        parsed_inputs=parsed_inputs, required_item_inputs=REQUIRED_INPUTS
    )
    assert missing == []


def test_some_required_inputs_missing():
    """Should return list of missing required inputs."""
    parsed_inputs = {"ipa_client_hostname": "fra-new-test"}
    missing = check_missing_required_inputs(
        parsed_inputs=parsed_inputs, required_item_inputs=REQUIRED_INPUTS
    )
    assert missing == ["ipa_domain", "ipa_admin_password"]


def test_no_inputs_provided():
    """If parsed_inputs is None, all required keys are missing."""
    missing = check_missing_required_inputs(
        parsed_inputs=None, required_item_inputs=REQUIRED_INPUTS
    )
    assert missing == ["ipa_client_hostname", "ipa_domain", "ipa_admin_password"]


def test_prepare_missing_inputs_error_message():
    """Test helper function generates correct message."""
    missing_keys = ["ipa_domain", "ipa_admin_password"]
    message = prepare_missing_inputs_error_message(missing_keys)
    expected = "Missing 2 required item input(s):\n- ipa_domain\n- ipa_admin_password"
    assert message == expected


# -------------------------------------------------
# NEW TESTS for empty values in the input variables
# -------------------------------------------------


def test_empty_string_value_is_accepted(item_schema, valid_inputs):
    """Ensure key="" is treated as valid (empty string), not an error."""
    modified = valid_inputs.copy()
    modified["ipa_domain"] = ""  # empty string allowed

    result = validate_item_input_types(modified, item_schema)
    assert result == ""


def test_empty_string_does_not_count_as_missing():
    parsed = {
        "ipa_client_hostname": "",
        "ipa_domain": "",
        "ipa_admin_password": "",
    }
    missing = check_missing_required_inputs(parsed, REQUIRED_INPUTS)

    assert missing == []


def test_empty_string_after_literal_eval(item_schema, valid_inputs):
    parsed = valid_inputs.copy()
    parsed["ipa_domain"] = ""  # Only change domain to empty string

    result = validate_item_input_types(parsed, item_schema)

    assert result == ""


# ------------------------------------------------------------
# Missing message formatting
# ------------------------------------------------------------


def test_prepare_missing_inputs_error_message():
    missing = ["ipa_domain", "ipa_admin_password"]
    msg = prepare_missing_inputs_error_message(missing)
    assert (
        msg == "Missing 2 required item input(s):\n- ipa_domain\n- ipa_admin_password"
    )


# ------------------------------------------------------------
# EWC_CLI_ITEM_INPUTS environment variable parsing
# ------------------------------------------------------------


@pytest.fixture
def item_inputs_command():
    """A minimal click command mirroring the --item-inputs option wiring."""
    import click
    from click.testing import CliRunner

    from ewccli.commands.hub.hub_command import (
        KeyValueType,
        _validate_item_inputs_format,
    )

    @click.command()
    @click.option(
        "--item-inputs",
        "-iu",
        envvar="EWC_CLI_ITEM_INPUTS",
        type=KeyValueType(),
        multiple=True,
        callback=_validate_item_inputs_format,
    )
    def cmd(item_inputs):
        click.echo(repr(item_inputs))

    return cmd, CliRunner()


def _invoke_with_env(item_inputs_command, env_value):
    cmd, runner = item_inputs_command
    result = runner.invoke(cmd, [], env={"EWC_CLI_ITEM_INPUTS": env_value})
    assert result.exit_code == 0, result.output
    return eval(result.output.strip())  # noqa: S307 - output is our own repr


def test_envvar_space_separated_pairs(item_inputs_command):
    """The historical whitespace format must keep working."""
    parsed = _invoke_with_env(item_inputs_command, "a=1 b=2")
    assert parsed == {"a": "1", "b": "2"}
    assert _decode_item_inputs(parsed, []) == {"a": 1, "b": 2}


def test_envvar_comma_separated_pairs(item_inputs_command):
    parsed = _invoke_with_env(item_inputs_command, "a=1,b=2")
    assert parsed == {"a": "1", "b": "2"}
    assert _decode_item_inputs(parsed, []) == {"a": 1, "b": 2}


def test_envvar_list_value_with_spaces(item_inputs_command):
    """Spaces inside a YAML list must not split the chunk."""
    parsed = _invoke_with_env(item_inputs_command, "names=['a', 'b']")
    assert parsed == {"names": "['a', 'b']"}
    assert _decode_item_inputs(parsed, []) == {"names": ["a", "b"]}


def test_envvar_mixed_separators_with_list(item_inputs_command):
    parsed = _invoke_with_env(
        item_inputs_command, "retries=3, names=['a', 'b'] other=9"
    )
    assert parsed == {"retries": "3", "names": "['a', 'b']", "other": "9"}
    assert _decode_item_inputs(parsed, []) == {
        "retries": 3,
        "names": ["a", "b"],
        "other": 9,
    }


def test_envvar_dict_value_keeps_inner_commas(item_inputs_command):
    parsed = _invoke_with_env(item_inputs_command, "cfg={x: 1, y: 2} n=5")
    assert parsed == {"cfg": "{x: 1, y: 2}", "n": "5"}
    assert _decode_item_inputs(parsed, []) == {"cfg": {"x": 1, "y": 2}, "n": 5}


def test_envvar_quoted_string_with_space(item_inputs_command):
    parsed = _invoke_with_env(item_inputs_command, "msg='hello world' n=5")
    assert parsed == {"msg": "'hello world'", "n": "5"}
    assert _decode_item_inputs(parsed, []) == {"msg": "hello world", "n": 5}


def test_envvar_empty_value_yields_empty_dict(item_inputs_command):
    parsed = _invoke_with_env(item_inputs_command, "")
    assert parsed == {}


def test_flags_still_work(item_inputs_command):
    cmd, runner = item_inputs_command
    result = runner.invoke(
        cmd,
        ["--item-inputs", "a=1", "--item-inputs", "names=['x', 'y']"],
    )
    assert result.exit_code == 0, result.output
    parsed = eval(result.output.strip())  # noqa: S307
    assert parsed == {"a": "1", "names": "['x', 'y']"}
    assert _decode_item_inputs(parsed, []) == {"a": 1, "names": ["x", "y"]}


# ------------------------------------------------------------
# Regression: categorize_item_inputs must not mutate command params
# ------------------------------------------------------------


def test_categorize_item_inputs_does_not_mutate_deploy_params():
    """Regression: the function used to overwrite ctx.command.params[3]
    (which is --flavour-name, not --item-inputs) with a click.Choice over
    dicts, corrupting the shared command object so a second invocation in
    the same process failed with "TypeError: unhashable type: 'dict'".
    """
    from ewccli.commands.hub.hub_command import (
        categorize_item_inputs,
        ewc_hub_command,
    )

    spec = [
        {"name": "with_default", "type": "str", "default": "x"},
        {"name": "required_one", "type": "str"},
        {"name": "required_two", "type": "str"},
    ]

    before = list(ewc_hub_command.params)
    required, defaults = categorize_item_inputs(item_info_input_spec=spec)
    after = list(ewc_hub_command.params)

    assert [i["name"] for i in required] == ["required_one", "required_two"]
    assert [i["name"] for i in defaults] == ["with_default"]
    assert after == before
    # The deploy subcommand's params must be untouched as well.
    deploy = next(p for p in ewc_hub_command.commands["deploy"].params)
    assert deploy.name == "extra_volume"


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('pathlib').Path({marker!r}).touch() or str",
        "str if __import__('pathlib').Path({marker!r}).touch() else int",
        "List[\"__import__('pathlib').Path({marker!r}).touch() or str\"]",
        "str.__class__",
        "[str][0]",
        "UnknownType",
        "List[",
        "Optional[int, str]",
        "int[str]",
        "Any",
        "list[str]",
        "dict",
        "str | None",
    ],
)
def test_catalog_type_expressions_are_rejected_without_execution(tmp_path, expression):
    marker = tmp_path / "executed"
    schema = [{"name": "foo", "type": expression.format(marker=str(marker))}]

    with pytest.raises(CatalogTypeError, match="input 'foo'"):
        validate_item_input_types({"foo": "value"}, schema)

    assert not marker.exists()


@pytest.mark.parametrize(
    "type_expr,value",
    [
        ("str", "text"),
        ("int", 3),
        ("float", 1.5),
        ("bool", True),
        ("List[str]", ["a"]),
        ("Optional[List[str]]", None),
        ("Union[str, int]", 2),
        ("Dict[str, List[int]]", {"a": [1]}),
        ("List[Dict[str, int]]", [{"a": 1}]),
        ("Union[str, None]", None),
        ("Union[str, int, None]", 1),
    ],
)
def test_supported_catalog_type_declarations(type_expr, value):
    schema = [{"name": "foo", "type": type_expr}]
    assert validate_item_input_types({"foo": value}, schema) == ""


@pytest.mark.parametrize(
    "type_expr,value",
    [
        ("Union[str, int]", []),
        ("Dict[str, List[int]]", {"a": ["bad"]}),
        ("List[Dict[str, int]]", [{"a": "bad"}]),
        ("Union[str, None]", []),
    ],
)
def test_supported_catalog_types_still_enforce_validation(type_expr, value):
    schema = [{"name": "foo", "type": type_expr}]
    assert "expected type" in validate_item_input_types({"foo": value}, schema)


def test_missing_type_is_a_catalog_error_not_a_key_error():
    """Regression: a missing 'type' key used to raise a bare KeyError."""
    with pytest.raises(CatalogTypeError, match="input 'foo' has no 'type'"):
        validate_item_input_types({"foo": "x"}, [{"name": "foo"}])


@pytest.mark.parametrize(
    "name,message",
    [
        ("model_config", "input 'model_config' cannot be validated"),
        ("model_dump", "input 'model_dump' cannot be validated"),
        ("_port", "must not start with '_'"),
    ],
)
def test_unusable_input_name_is_a_catalog_error_not_a_crash(name, message):
    """Regression: these names crashed create_model or were never validated."""
    with pytest.raises(CatalogTypeError, match=message):
        validate_item_input_types({name: "x"}, [{"name": name, "type": "int"}])

# ------------------------------------------------------------
# Issue #259: inputs declared as str are read literally
# ------------------------------------------------------------


@pytest.mark.parametrize(
    "declared_type,raw_value,expected",
    [
        ("str", "8080", "8080"),
        ("str", "no", "no"),
        ("str", "yes", "yes"),
        ("str", "null", "null"),
        ("str", "010", "010"),
        ("str", "#tag", "#tag"),
        ("str", "2024-01-01", "2024-01-01"),
        ("str", "a: b", "a: b"),
        ("str", "[a", "[a"),  # invalid YAML
        ("str", '"8080"', "8080"),  # explicit quotes are still removed
        ("str", "abc", "abc"),
        ("str", "https://example.com/x.sh", "https://example.com/x.sh"),
        (" str ", "8080", "8080"),  # declared type text is stripped
        ("bool", "false", False),
        ("bool", "no", False),
        ("Optional[List[str]]", "[a, b]", ["a", "b"]),
    ],
)
def test_decode_item_inputs_by_declared_type(declared_type, raw_value, expected):
    spec = [{"name": "value", "type": declared_type}]
    decoded = _decode_item_inputs({"value": raw_value}, spec)
    assert decoded == {"value": expected}
    assert type(decoded["value"]) is type(expected)


def test_decode_item_inputs_undeclared_key_uses_yaml():
    spec = [{"name": "declared", "type": "str"}]
    assert _decode_item_inputs({"other": "3"}, spec) == {"other": 3}


def test_decode_item_inputs_without_spec_uses_yaml():
    assert _decode_item_inputs({"a": "8080", "b": "no"}, []) == {"a": 8080, "b": False}


# inputSpec of the two items in the live catalogue (version 1.14.0) named in #259
NGINX_PROXY_MANAGER_SPEC = [
    {"name": "npm_admin_ui_port", "type": "str", "default": "8080"},
    {"name": "os_security_group_name", "type": "str", "default": "nginx-proxy-manager"},
]

DATA_TAILOR_SPEC = [
    {"name": "data_tailor_env_wipe", "type": "str", "default": "no"},
    {"name": "data_tailor_env_name", "type": "str", "default": "epct-desktop"},
    {
        "name": "conda_installer",
        "type": "str",
        "default": "https://github.com/conda-forge/miniforge/releases/latest/download/"
        "Miniforge3-Linux-x86_64.sh",
    },
    {"name": "conda_update_base", "type": "bool", "default": False},
    {"name": "conda_prefix", "type": "str", "default": "/opt/conda"},
    {"name": "conda_user", "type": "str", "default": "root"},
]


def test_issue_259_nginx_proxy_manager_overrides_validate():
    # npm_admin_ui_port="8080": the shell removes the quotes before ewccli sees them
    raw = {"npm_admin_ui_port": "8080", "os_security_group_name": "nginx-proxy-manager"}
    decoded = _decode_item_inputs(raw, NGINX_PROXY_MANAGER_SPEC)

    assert decoded == {
        "npm_admin_ui_port": "8080",
        "os_security_group_name": "nginx-proxy-manager",
    }
    assert validate_item_input_types(decoded, NGINX_PROXY_MANAGER_SPEC) == ""


def test_issue_259_data_tailor_overrides_validate():
    installer = (
        "https://github.com/conda-forge/miniforge/releases/latest/download/"
        "Miniforge3-Linux-x86_64.sh"
    )
    raw = {
        "data_tailor_env_wipe": "no",
        "data_tailor_env_name": "epct-desktop",
        "conda_installer": installer,
        "conda_update_base": "false",
        "conda_prefix": "/opt/conda",
        "conda_user": "root",
    }
    decoded = _decode_item_inputs(raw, DATA_TAILOR_SPEC)

    assert decoded == {
        "data_tailor_env_wipe": "no",
        "data_tailor_env_name": "epct-desktop",
        "conda_installer": installer,
        "conda_update_base": False,
        "conda_prefix": "/opt/conda",
        "conda_user": "root",
    }
    assert validate_item_input_types(decoded, DATA_TAILOR_SPEC) == ""
