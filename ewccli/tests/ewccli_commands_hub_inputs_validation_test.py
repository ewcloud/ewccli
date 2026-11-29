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
from ewccli.commands.hub.hub_command import validate_item_input_types
from ewccli.commands.hub.hub_command import check_missing_required_inputs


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
# Safe catalog type declarations (SEC-01)
# ------------------------------------------------------------


def test_unsupported_type_expression_returns_clear_error():
    """A catalog type outside the allowlist is reported instead of evaluated."""
    schema = [{"name": "payload", "type": "__import__('os').system('true')"}]

    result = validate_item_input_types({"payload": "value"}, schema)

    assert result.startswith("Invalid catalog input type definitions:")
    assert "payload" in result
    assert "unsupported type declaration" in result


def test_code_execution_payload_in_catalog_type_does_not_run(tmp_path):
    """Regression: eval() would create this file; the allowlist must not."""
    sentinel = tmp_path / "pwned"
    expression = (
        f"__import__('pathlib').Path({str(sentinel)!r}).write_text('pwned')"
    )
    schema = [{"name": "payload", "type": expression}]

    result = validate_item_input_types({"payload": "value"}, schema)

    assert not sentinel.exists()
    assert "payload" in result
    assert "unsupported" in result or "only allowlisted" in result


def test_supported_typing_expressions_still_validate_values():
    """Common typing syntax continues to be enforced by Pydantic."""
    schema = [
        {"name": "count", "type": "Optional[int]"},
        {"name": "tags", "type": "List[str]"},
    ]

    assert validate_item_input_types({"count": 3, "tags": ["a"]}, schema) == ""
    assert "count" in validate_item_input_types(
        {"count": "not-an-int", "tags": ["a"]}, schema
    )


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


def test_prepare_missing_inputs_error_message_legacy_format():
    missing = ["ipa_domain", "ipa_admin_password"]
    msg = prepare_missing_inputs_error_message(missing)
    assert (
        msg == "Missing 2 required item input(s):\n- ipa_domain\n- ipa_admin_password"
    )


def test_missing_sensitive_inputs_show_exact_secret_variables():
    """Sensitive inputs must name the exact variables to export."""
    spec = [
        {"name": "htcondor_password", "type": "str", "sensitive": True},
        {"name": "headscale_preauthkey", "type": "str", "secret": True},
        {"name": "ipa_domain", "type": "str"},
    ]

    message = prepare_missing_inputs_error_message(
        ["htcondor_password", "headscale_preauthkey"], spec
    )

    assert "Missing 2 required item input(s):" in message
    assert "Sensitive inputs" in message
    assert "do NOT pass them with --item-inputs" in message
    assert (
        "- htcondor_password: export EWC_CLI_SECRET_HTCONDOR_PASSWORD=<secret>"
        in message
    )
    assert (
        "- headscale_preauthkey: export EWC_CLI_SECRET_HEADSCALE_PREAUTHKEY=<secret>"
        in message
    )
    assert "Non-sensitive inputs" not in message


def test_missing_inputs_are_grouped_by_sensitivity():
    """Mixed missing inputs are split into secret and regular guidance."""
    spec = [
        {"name": "ipa_domain", "type": "str"},
        {"name": "bucket-logs-token", "type": "str", "no_log": True},
    ]

    message = prepare_missing_inputs_error_message(
        ["ipa_domain", "bucket-logs-token"], spec
    )

    assert "Sensitive inputs" in message
    assert (
        "- bucket-logs-token: export EWC_CLI_SECRET_BUCKET_LOGS_TOKEN=<secret>"
        in message
    )
    assert "Non-sensitive inputs" in message
    assert "- ipa_domain" in message
    # The secret is only listed in the sensitive section, never as a key=value
    # input to pass on the command line.
    assert "- bucket-logs-token\n" not in message


def test_missing_sensitive_input_without_spec_keeps_legacy_format():
    """Without catalog metadata there is no sensitivity to report."""
    message = prepare_missing_inputs_error_message(["htcondor_password"])

    assert message == "Missing 1 required item input(s):\n- htcondor_password"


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
    assert parsed == {"a": 1, "b": 2}


def test_envvar_comma_separated_pairs(item_inputs_command):
    parsed = _invoke_with_env(item_inputs_command, "a=1,b=2")
    assert parsed == {"a": 1, "b": 2}


def test_envvar_list_value_with_spaces(item_inputs_command):
    """Spaces inside a YAML list must not split the chunk."""
    parsed = _invoke_with_env(item_inputs_command, "names=['a', 'b']")
    assert parsed == {"names": ["a", "b"]}


def test_envvar_mixed_separators_with_list(item_inputs_command):
    parsed = _invoke_with_env(
        item_inputs_command, "retries=3, names=['a', 'b'] other=9"
    )
    assert parsed == {"retries": 3, "names": ["a", "b"], "other": 9}


def test_envvar_dict_value_keeps_inner_commas(item_inputs_command):
    parsed = _invoke_with_env(item_inputs_command, "cfg={x: 1, y: 2} n=5")
    assert parsed == {"cfg": {"x": 1, "y": 2}, "n": 5}


def test_envvar_quoted_string_with_space(item_inputs_command):
    parsed = _invoke_with_env(item_inputs_command, "msg='hello world' n=5")
    assert parsed == {"msg": "hello world", "n": 5}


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
    assert eval(result.output.strip()) == {"a": 1, "names": ["x", "y"]}  # noqa: S307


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
