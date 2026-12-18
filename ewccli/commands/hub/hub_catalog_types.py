#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Parse catalogue ``inputSpec[].type`` and ``outputSpec[].type`` declarations safely.

Type declarations come from the hub catalogue, which may be third-party or local, so they
are parsed with :mod:`ast` against a small allowlist and never evaluated.
"""

import ast
import operator
from types import GenericAlias
from functools import reduce
from typing import Any, Callable, Dict, List, Type

from pydantic import BaseModel, create_model

# Longest type declaration accepted. Real declarations are short; the cap also keeps
# ``ast.parse`` away from pathological nesting.
MAX_TYPE_DECLARATION_LENGTH = 200

# Longest part of a declaration echoed back in an error message.
_MAX_ECHO_LENGTH = 60

SUPPORTED_TYPES_HINT = (
    "Supported inputSpec and outputSpec types: str, int, float, bool, List[T], Dict[str, T], "
    "Optional[T] and Union[T1, T2, ...]. "
    "See 'Item input types' in the ewccli README."
)

_SCALAR_TYPES: Dict[str, Any] = {
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
}

# Names the maintainers explicitly disallowed, with the supported replacement.
_REPLACEMENT_HINTS: Dict[str, str] = {
    "Any": "declare a concrete type instead",
    "List": "use List[T] instead",
    "list": "use List[T] instead",
    "Dict": "use Dict[str, T] instead",
    "dict": "use Dict[str, T] instead",
}


class CatalogTypeError(ValueError):
    """A catalogue input type declaration is missing, malformed or not supported."""


def shorten(text: str, limit: int = _MAX_ECHO_LENGTH) -> str:
    """Return ``text`` truncated to ``limit`` characters for display."""
    return text if len(text) <= limit else f"{text[:limit]}..."


def _resolve(node: ast.expr) -> Any:
    """Resolve an AST node to a Python type, rejecting anything not allowlisted."""
    handler = _NODE_HANDLERS.get(type(node))
    if handler is None:
        raise CatalogTypeError(
            f"'{shorten(ast.unparse(node))}' is not a supported type"
        )
    return handler(node)


def _unsupported(name: str) -> CatalogTypeError:
    """Return the error for an unsupported type name, suggesting a replacement if any."""
    hint = _REPLACEMENT_HINTS.get(name)
    suffix = f"; {hint}" if hint else ""
    return CatalogTypeError(f"'{shorten(name)}' is not a supported type{suffix}")


def _resolve_name(node: ast.Name) -> Any:
    """Resolve a plain type name such as ``str``."""
    if node.id not in _SCALAR_TYPES:
        raise _unsupported(node.id)
    return _SCALAR_TYPES[node.id]


def _resolve_union_member(node: ast.expr) -> Any:
    """Resolve a union member, where ``None`` is also allowed."""
    if isinstance(node, ast.Constant) and node.value is None:
        return type(None)
    return _resolve(node)


def _union_of(members: List[Any]) -> Any:
    """Build the union of a runtime list of types.

    Repeated members collapse as in standard typing (``Union[str, str]`` is ``str``),
    but a union of only ``None`` is rejected, as a bare ``None`` is.
    """
    union = reduce(operator.or_, members)
    if union is type(None):
        raise CatalogTypeError("a union must contain a type other than None")
    return union


def _reject_operator(node: ast.BinOp) -> Any:
    """Reject operators between types, pointing ``T1 | T2`` to ``Union``."""
    if isinstance(node.op, ast.BitOr):
        raise CatalogTypeError(
            "'|' is not supported; use Union[T1, T2, ...] or Optional[T] instead"
        )
    raise CatalogTypeError(f"'{shorten(ast.unparse(node))}' is not a supported type")


def _expect_arguments(name: str, arguments: List[ast.expr], count: int) -> None:
    """Raise unless the generic ``name`` received exactly ``count`` parameters."""
    if len(arguments) != count:
        raise CatalogTypeError(
            f"{name}[...] takes {count} type parameter(s), got {len(arguments)}"
        )


def _build_list(arguments: List[ast.expr]) -> Any:
    """Build ``List[T]``."""
    _expect_arguments("List", arguments, 1)
    return GenericAlias(list, (_resolve(arguments[0]),))


def _build_dict(arguments: List[ast.expr]) -> Any:
    """Build ``Dict[str, T]``; YAML input keys are only ever plain strings here."""
    _expect_arguments("Dict", arguments, 2)
    if _resolve(arguments[0]) is not str:
        raise CatalogTypeError("Dict keys must be str")
    return GenericAlias(dict, (str, _resolve(arguments[1])))


def _build_optional(arguments: List[ast.expr]) -> Any:
    """Build ``Optional[T]``."""
    _expect_arguments("Optional", arguments, 1)
    return _union_of([_resolve(arguments[0]), type(None)])


def _build_union(arguments: List[ast.expr]) -> Any:
    """Build ``Union[T1, T2, ...]``."""
    if len(arguments) < 2:
        raise CatalogTypeError("Union[...] takes at least 2 type parameters")
    return _union_of([_resolve_union_member(argument) for argument in arguments])


_GENERIC_BUILDERS: Dict[str, Callable[[List[ast.expr]], Any]] = {
    "List": _build_list,
    "Dict": _build_dict,
    "Optional": _build_optional,
    "Union": _build_union,
}


def _resolve_subscript(node: ast.Subscript) -> Any:
    """Resolve a parameterised generic such as ``List[str]``."""
    generic = node.value.id if isinstance(node.value, ast.Name) else None
    builder = _GENERIC_BUILDERS.get(generic) if generic else None
    if builder is None:
        if generic in _SCALAR_TYPES:
            raise CatalogTypeError(f"'{generic}' does not take type parameters")
        raise _unsupported(ast.unparse(node.value))
    arguments = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
    return builder(arguments)


_NODE_HANDLERS: Dict[type, Callable[[Any], Any]] = {
    ast.Name: _resolve_name,
    ast.BinOp: _reject_operator,
    ast.Subscript: _resolve_subscript,
}


def parse_catalog_type(type_expr: object) -> Any:
    """Parse one catalogue type declaration into a Python type, without executing it.

    :raises CatalogTypeError: if the declaration is not a supported type.
    """
    if not isinstance(type_expr, str) or not type_expr.strip():
        raise CatalogTypeError("the type must be a non-empty string")
    if len(type_expr) > MAX_TYPE_DECLARATION_LENGTH:
        raise CatalogTypeError(
            f"the type is longer than {MAX_TYPE_DECLARATION_LENGTH} characters"
        )
    try:
        tree = ast.parse(type_expr.strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise CatalogTypeError("the type is not valid syntax") from None
    return _resolve(tree.body)


def _entry_name(entry: object, position: int, spec_key: str) -> str:
    """Return the name of an inputSpec or outputSpec entry."""
    name = entry.get("name") if isinstance(entry, dict) else None
    if not isinstance(name, str) or not name:
        raise CatalogTypeError(f"{spec_key} entry #{position} has no valid 'name'")
    return name


def _check_input_name(name: str) -> None:
    """Raise if ``name`` cannot become a validated pydantic field."""
    if name.startswith("_"):
        # pydantic makes such fields private attributes, which are never validated.
        raise CatalogTypeError(
            f"input name '{shorten(name)}' must not start with '_', "
            "because such inputs cannot be validated"
        )


def _entry_type(entry: Dict[str, Any], name: str, kind: str) -> Any:
    """Return the parsed type of an inputSpec or outputSpec entry."""
    if "type" not in entry:
        raise CatalogTypeError(f"{kind} '{shorten(name)}' has no 'type'")
    try:
        return parse_catalog_type(entry["type"])
    except CatalogTypeError as error:
        declared = shorten(str(entry["type"]))
        raise CatalogTypeError(
            f"{kind} '{shorten(name)}' declares type '{declared}': {error}"
        ) from None


def _parse_spec_types(
    spec: object, spec_key: str, kind: str, check_name: Callable[[str], None]
) -> Dict[str, Any]:
    """Parse every type declared in a catalogue ``inputSpec`` or ``outputSpec`` list."""
    if not spec:
        return {}
    if not isinstance(spec, list):
        raise CatalogTypeError(f"{spec_key} must be a list")
    types: Dict[str, Any] = {}
    for position, entry in enumerate(spec, start=1):
        name = _entry_name(entry, position, spec_key)
        check_name(name)
        if name in types:
            raise CatalogTypeError(f"{kind} '{shorten(name)}' is declared twice")
        types[name] = _entry_type(entry, name, kind)
    return types


def parse_input_spec_types(input_spec: object) -> Dict[str, Any]:
    """Parse every type declared in a catalogue ``values.inputSpec`` list.

    :return: mapping of input name to Python type.
    :raises CatalogTypeError: naming the first entry that is invalid.
    """
    return _parse_spec_types(input_spec, "inputSpec", "input", _check_input_name)


def _accept_any_name(name: str) -> None:
    """Output names never become pydantic fields, so any non-empty name is fine."""


def parse_output_spec_types(output_spec: object) -> Dict[str, Any]:
    """Parse every type declared in a catalogue ``values.outputSpec`` list.

    Outputs follow the same type rules as inputs.

    :return: mapping of output name to Python type.
    :raises CatalogTypeError: naming the first entry that is invalid.
    """
    return _parse_spec_types(output_spec, "outputSpec", "output", _accept_any_name)


def _check_field(name: str, field: Any) -> None:
    """Raise, naming the input, if pydantic cannot build a field for it."""
    try:
        create_model("InputProbe", **{name: field})
    except (TypeError, ValueError) as error:
        raise CatalogTypeError(
            f"input '{shorten(name)}' cannot be validated: {shorten(str(error))}"
        ) from None


def build_input_model(input_spec: object) -> Type[BaseModel]:
    """Build the pydantic model that validates the inputs declared in ``inputSpec``.

    Every input is a required field of the declared type.

    :raises CatalogTypeError: naming the first entry that is invalid or cannot be built.
    """
    fields: Dict[str, Any] = {}
    for name, py_type in parse_input_spec_types(input_spec).items():
        fields[name] = (py_type, ...)
        _check_field(name, fields[name])
    model: Type[BaseModel] = create_model("DynamicInputs", **fields)
    return model
