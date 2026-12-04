#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Parse catalogue ``values.inputSpec[].type`` declarations without executing them.

Type declarations come from the hub catalogue, which may be third-party or local, so they
are parsed with :mod:`ast` against a small allowlist and never evaluated.
"""

import ast
import operator
from types import GenericAlias, UnionType
from functools import reduce
from typing import Any, Callable, Dict, List, Type, Union, get_args, get_origin

from pydantic import BaseModel, create_model

# Longest type declaration accepted. Real declarations are short; the cap also keeps
# ``ast.parse`` away from pathological nesting.
MAX_TYPE_DECLARATION_LENGTH = 200

# Longest part of a declaration echoed back in an error message.
_MAX_ECHO_LENGTH = 60

SUPPORTED_TYPES_HINT = (
    "Supported inputSpec types: str, int, float, bool, Any, List[T], Dict[str, T], "
    "Optional[T], Union[T1, T2, ...] and T1 | T2 (list, dict, list[T] and dict[str, T] "
    "are also accepted). See 'Item input types' in the ewccli README."
)

_SCALAR_TYPES: Dict[str, Any] = {
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "Any": Any,
    "list": list,
    "List": list,
    "dict": dict,
    "Dict": dict,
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


def _resolve_name(node: ast.Name) -> Any:
    """Resolve a plain type name such as ``str``."""
    if node.id not in _SCALAR_TYPES:
        raise CatalogTypeError(f"'{shorten(node.id)}' is not a supported type")
    return _SCALAR_TYPES[node.id]


def _resolve_union_member(node: ast.expr) -> Any:
    """Resolve a union member, where ``None`` is also allowed."""
    if isinstance(node, ast.Constant) and node.value is None:
        return type(None)
    return _resolve(node)


def _union_of(members: List[Any]) -> Any:
    """Build the union of a runtime list of types (``T1 | T2 | ...``).

    Repeated members are rejected: they are a catalogue mistake, and ``None | None``
    would otherwise sneak in a null-only type that a bare ``None`` is not allowed to be.
    """
    flat = [arg for member in members for arg in _union_members(member)]
    if len(set(flat)) != len(flat):
        raise CatalogTypeError("a union must not repeat a type")
    return reduce(operator.or_, members)


def _union_members(member: Any) -> Any:
    """Return the members of ``member`` if it is itself a union, else ``(member,)``."""
    if get_origin(member) in (Union, UnionType):
        return get_args(member)
    return (member,)


def _resolve_bit_or(node: ast.BinOp) -> Any:
    """Resolve the ``T1 | T2`` union syntax."""
    if not isinstance(node.op, ast.BitOr):
        raise CatalogTypeError("only '|' may combine types")
    return _union_of(
        [_resolve_union_member(node.left), _resolve_union_member(node.right)]
    )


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
    "list": _build_list,
    "List": _build_list,
    "dict": _build_dict,
    "Dict": _build_dict,
    "Optional": _build_optional,
    "Union": _build_union,
}


def _resolve_subscript(node: ast.Subscript) -> Any:
    """Resolve a parameterised generic such as ``List[str]``."""
    generic = node.value.id if isinstance(node.value, ast.Name) else None
    builder = _GENERIC_BUILDERS.get(generic) if generic else None
    if builder is None:
        reason = (
            "does not take type parameters"
            if generic in _SCALAR_TYPES
            else "is not a supported type"
        )
        raise CatalogTypeError(f"'{shorten(ast.unparse(node.value))}' {reason}")
    arguments = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
    return builder(arguments)


_NODE_HANDLERS: Dict[type, Callable[[Any], Any]] = {
    ast.Name: _resolve_name,
    ast.BinOp: _resolve_bit_or,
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


def _is_reserved_name(name: str) -> bool:
    """Tell whether pydantic cannot use ``name`` as a validated field.

    Names starting with ``_`` become private attributes that are never validated, and
    ``model_*`` names or :class:`BaseModel` members make ``create_model`` fail or shadow
    the model's own attributes.
    """
    return name.startswith("_") or name.startswith("model_") or hasattr(BaseModel, name)


def _entry_name(entry: object, position: int) -> str:
    """Return the input name of an inputSpec entry."""
    name = entry.get("name") if isinstance(entry, dict) else None
    if not isinstance(name, str) or not name:
        raise CatalogTypeError(f"inputSpec entry #{position} has no valid 'name'")
    if _is_reserved_name(name):
        raise CatalogTypeError(
            f"input name '{shorten(name)}' is reserved: names must not start with "
            "'_' or 'model_', nor match a pydantic BaseModel attribute"
        )
    return name


def _entry_type(entry: Dict[str, Any], name: str) -> Any:
    """Return the parsed type of an inputSpec entry."""
    if "type" not in entry:
        raise CatalogTypeError(f"input '{shorten(name)}' has no 'type'")
    try:
        return parse_catalog_type(entry["type"])
    except CatalogTypeError as error:
        declared = shorten(str(entry["type"]))
        raise CatalogTypeError(
            f"input '{shorten(name)}' declares type '{declared}': {error}"
        ) from None


def parse_input_spec_types(input_spec: object) -> Dict[str, Any]:
    """Parse every type declared in a catalogue ``values.inputSpec`` list.

    :return: mapping of input name to Python type.
    :raises CatalogTypeError: naming the first entry that is invalid.
    """
    if not input_spec:
        return {}
    if not isinstance(input_spec, list):
        raise CatalogTypeError("inputSpec must be a list")
    input_types: Dict[str, Any] = {}
    for position, entry in enumerate(input_spec, start=1):
        name = _entry_name(entry, position)
        if name in input_types:
            raise CatalogTypeError(f"input '{shorten(name)}' is declared twice")
        input_types[name] = _entry_type(entry, name)
    return input_types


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
