#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Safe handling of sensitive EWC Hub item inputs.

Item inputs marked as ``sensitive`` (or ``secret`` / ``no_log``) in the catalog
must never be supplied through ``--item-inputs`` / ``EWC_CLI_ITEM_INPUTS``:
those values end up in shell history, process listings and CI logs because the
CLI forwards them as JSON ``--extra-vars``.

Instead, sensitive values are injected by a secret manager or a masked CI
variable named ``EWC_CLI_SECRET_<INPUT_NAME>`` (upper-cased, dashes replaced by
underscores).  Ansible receives only a ``lookup('env', ...)`` expression in its
extra variables; the real value lives in the process environment and is masked
in the logs emitted by the CLI.
"""

import json
import os
import re
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

SENSITIVE_INPUT_ENV_PREFIX = "EWC_CLI_SECRET_"

# Catalog schemas in the wild use both spellings; ``no_log`` is the Ansible
# equivalent and is accepted as well.
_SENSITIVE_FLAG_KEYS = ("sensitive", "secret", "no_log")
_TRUTHY_FLAG_VALUES = frozenset({"1", "true", "yes", "y", "on"})
_VALID_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")

_MASK = "********"


class SensitiveInputError(ValueError):
    """Raised when a sensitive input is declared or supplied unsafely."""


def _flag_is_truthy(value: Any) -> bool:
    """Interpret catalog flags, including quoted booleans, without surprises."""
    if isinstance(value, str):
        return value.strip().lower() in _TRUTHY_FLAG_VALUES
    return bool(value)


def is_sensitive_item_input(item_input: Mapping[str, Any]) -> bool:
    """Return True when a catalog input spec entry declares a secret.

    Flag names are matched case-insensitively and string values such as
    ``"true"`` or ``"yes"`` are accepted, since catalogs often quote booleans.
    """
    flags = {str(key).lower(): value for key, value in item_input.items()}
    return any(_flag_is_truthy(flags.get(flag)) for flag in _SENSITIVE_FLAG_KEYS)


def sensitive_input_env_name(input_name: str) -> str:
    """Return the secret-manager/CI variable name for an item input.

    The generated name is interpolated into an Ansible ``lookup('env', ...)``
    expression, so it must be a plain shell variable name: quotes, spaces and
    dots in a catalog input name are rejected instead of breaking the lookup.
    """
    normalized = input_name.strip().upper().replace("-", "_")
    env_name = f"{SENSITIVE_INPUT_ENV_PREFIX}{normalized}"
    if not _VALID_ENV_NAME.fullmatch(normalized):
        raise SensitiveInputError(
            f"Sensitive item input {input_name!r} cannot be mapped to a safe "
            "environment variable name: use letters, digits and '-' only "
            f"(generated {env_name!r}). Rename the input in the catalog."
        )
    return env_name


def _validate_declared_secret(name: Any, seen: Dict[str, str]) -> Tuple[str, str]:
    """Validate one declared secret input.

    Distinct input names must not normalise to the same environment variable:
    that would read one secret into two different Ansible inputs.

    :returns: ``(input name, secret env var name)``.
    :raises SensitiveInputError: on missing names and on collisions.
    """
    if not isinstance(name, str) or not name.strip():
        raise SensitiveInputError(
            "A sensitive item input in the catalog input spec has no valid "
            "'name'; unable to build its secret environment variable name."
        )

    env_name = sensitive_input_env_name(name)
    previous = seen.get(env_name)
    if previous is not None and previous != name:
        raise SensitiveInputError(
            f"Sensitive item inputs {previous!r} and {name!r} both map to "
            f"{env_name}; rename one of them in the catalog so each secret "
            "has its own environment variable."
        )
    return name, env_name


def _declared_sensitive_inputs(
    item_info_input_spec: Optional[Iterable[Mapping[str, Any]]],
) -> Iterable[Tuple[str, str]]:
    """Yield ``(input name, secret env var name)`` for declared secrets."""
    seen: Dict[str, str] = {}
    for entry in item_info_input_spec or []:
        if not is_sensitive_item_input(entry):
            continue

        name, env_name = _validate_declared_secret(entry.get("name"), seen)
        seen[env_name] = name
        yield name, env_name


def _reject_inline_secret(
    name: str, env_name: str, item_inputs: Mapping[str, Any]
) -> None:
    """Reject a secret that was passed through an unsafe input channel."""
    if name not in item_inputs:
        return

    raise SensitiveInputError(
        f"Sensitive item input '{name}' must not be passed with "
        "--item-inputs or EWC_CLI_ITEM_INPUTS: it can leak through "
        "shell history, process listings or CI logs. Set the masked "
        f"secret-manager/CI variable {env_name} instead."
    )


def _is_blank_secret_value(value: Any) -> bool:
    """Treat unset, empty and whitespace-only values as missing secrets."""
    return value is None or not str(value).strip()


def resolve_sensitive_item_inputs(
    item_inputs: Optional[Mapping[str, Any]],
    item_info_input_spec: Optional[Iterable[Mapping[str, Any]]],
    environ: Optional[Mapping[str, str]] = None,
) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """Resolve declared sensitive inputs from the environment.

    Returns a copy of ``item_inputs`` with secret values added from
    ``EWC_CLI_SECRET_<NAME>``, plus a mapping of every declared sensitive input
    name to its environment variable name (including ones that are not set, so
    the caller can report them as missing).

    A sensitive value supplied on the command line or via
    ``EWC_CLI_ITEM_INPUTS`` is rejected instead of being forwarded: it would
    leak into shell history / CI logs. Empty or whitespace-only environment
    values count as missing so they cannot deploy an empty secret.
    """
    environment = os.environ if environ is None else environ
    resolved = dict(item_inputs or {})
    declared: Dict[str, str] = {}

    for name, env_name in _declared_sensitive_inputs(item_info_input_spec):
        declared[name] = env_name
        _reject_inline_secret(name, env_name, resolved)

        value = environment.get(env_name)
        if not _is_blank_secret_value(value):
            resolved[name] = value

    return resolved, declared


def infer_secret_env_names(
    item_inputs: Optional[Mapping[str, Any]],
    environ: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    """Infer secret inputs from the presence of their masked env variable.

    This is a safety net for callers that invoke the Ansible backend directly
    without passing the catalog-derived mapping. Blank values are ignored so
    an empty secret is neither forwarded nor masked as whitespace.
    """
    environment = os.environ if environ is None else environ
    inferred: Dict[str, str] = {}
    for name in item_inputs or {}:
        input_name = str(name)
        env_name = sensitive_input_env_name(input_name)
        if env_name in environment and not _is_blank_secret_value(
            environment[env_name]
        ):
            inferred[input_name] = env_name
    return inferred


def _safe_extra_var(name: str, value: Any, env_name: Optional[str]) -> Any:
    """Return the serialised value: a lookup expression for secrets.

    :raises SensitiveInputError: if the secret env var name is not a plain
        environment variable name (it is interpolated into the lookup).
    """
    if env_name is None:
        return value
    if not _VALID_ENV_NAME.fullmatch(env_name):
        raise SensitiveInputError(
            f"Invalid secret environment variable name {env_name!r} for "
            f"item input {name!r}: expected A-Z, 0-9 and '_' only."
        )
    return "{{ lookup('env', '" + env_name + "') }}"


def build_safe_extra_vars(
    item_inputs: Optional[Mapping[str, Any]],
    secret_env_names: Optional[Mapping[str, str]] = None,
) -> str:
    """Build the JSON ``--extra-vars`` payload without exposing secret values.

    Sensitive variables are represented by an Ansible ``lookup('env', ...)``
    expression.  Ansible resolves the expression at run time from the process
    environment, so neither the CLI command line nor the ``args`` file contains
    the secret itself.
    """
    if not item_inputs:
        return ""

    env_names = secret_env_names or {}
    safe_inputs: Dict[str, Any] = {}
    for name, value in item_inputs.items():
        safe_inputs[name] = _safe_extra_var(name, value, env_names.get(name))

    return json.dumps(safe_inputs)


def secret_values_from_environ(
    secret_env_names: Optional[Mapping[str, str]] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> list[str]:
    """Return the secret values to mask in logs.

    The values are read from the process environment, which ansible-runner
    inherits, so there is no need to copy them into ``envvars`` (that would
    write plaintext secrets into the private data directory).
    """
    environment = os.environ if environ is None else environ
    values: list[str] = []
    seen = set()
    for env_name in (secret_env_names or {}).values():
        value = environment.get(env_name)
        if value and not _is_blank_secret_value(value) and value not in seen:
            seen.add(value)
            values.append(value)
    return values


def mask_secrets(message: str, secret_values: Iterable[str]) -> str:
    """Replace occurrences of secret values in a log message with a mask.

    Longest values are masked first: otherwise a short secret that is a prefix
    of a longer one would leave the suffix of the longer secret in the logs.
    """
    values = sorted({value for value in secret_values if value}, key=len, reverse=True)
    masked = str(message)
    for value in values:
        masked = masked.replace(value, _MASK)
    return masked
