#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Safe parsing of type expressions declared by hub item catalogs.

Only a small, explicit subset of Python type syntax is accepted. The parser
walks an AST allowlist and builds the matching typing objects; catalog-derived
strings are never passed to ``eval`` or ``exec``.
"""

import ast
from typing import (
    Any,
    cast,
    Dict,
    FrozenSet,
    Iterable,
    List,
    Literal,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

_MAX_TYPE_EXPRESSION_LENGTH = 256
_MAX_TYPE_DEPTH = 16

_ALLOWED_TYPES: Dict[str, Any] = {
    "Any": Any,
    "None": type(None),
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "bytes": bytes,
    "list": list,
    "dict": dict,
    "tuple": tuple,
    "set": set,
    "frozenset": frozenset,
    "List": List,
    "Dict": Dict,
    "Tuple": Tuple,
    "Set": Set,
    "FrozenSet": FrozenSet,
    "Optional": Optional,
    "Union": Union,
    "Literal": Literal,
    "Sequence": Sequence,
    "Mapping": Mapping,
    "Iterable": Iterable,
}

_SUBSCRIPTABLE_TYPES = frozenset(
    {
        "List",
        "Dict",
        "Tuple",
        "Set",
        "FrozenSet",
        "Optional",
        "Union",
        "Literal",
        "Sequence",
        "Mapping",
        "Iterable",
        "list",
        "dict",
        "tuple",
        "set",
        "frozenset",
    }
)
_LITERAL_CONSTANT_TYPES = (str, int, float, bool, type(None))


class UnsupportedCatalogTypeError(ValueError):
    """Raised when a catalog type expression is unsupported or unsafe."""


def _name_of(node: ast.AST) -> Optional[str]:
    """Return the allowlisted name used by a Name or ``typing.Name`` node."""
    if isinstance(node, ast.Name):
        return node.id
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "typing"
    ):
        return node.attr
    return None


def _resolve_type(name: str) -> Any:
    """Resolve an allowlisted name to its real Python type."""
    if name not in _ALLOWED_TYPES:
        raise UnsupportedCatalogTypeError(f"unsupported type name {name!r}")
    return _ALLOWED_TYPES[name]


def _parse_literal_arguments(node: ast.AST) -> Tuple[Any, ...]:
    """Parse the plain constants allowed inside ``Literal[...]``."""
    elements: List[ast.expr] = (
        list(node.elts) if isinstance(node, ast.Tuple) else [cast(ast.expr, node)]
    )
    if not elements:
        raise UnsupportedCatalogTypeError("Literal[...] needs at least one constant")

    constants: List[Any] = []
    for element in elements:
        if not isinstance(element, ast.Constant) or not isinstance(
            element.value, _LITERAL_CONSTANT_TYPES
        ):
            raise UnsupportedCatalogTypeError(
                "Literal[...] accepts only plain constant values"
            )
        constants.append(element.value)
    return tuple(constants)


def _parse_type_arguments(node: ast.AST, depth: int) -> Tuple[Any, ...]:
    """Parse one or more comma-separated type arguments."""
    nodes = node.elts if isinstance(node, ast.Tuple) else (node,)
    if not nodes:
        raise UnsupportedCatalogTypeError("type arguments must not be empty")
    return tuple(_parse_type_node(item, depth + 1) for item in nodes)


def _apply_subscript(name: str, base: Any, node: ast.AST, depth: int) -> Any:
    """Apply ``base[...]`` using only validated arguments."""
    if name == "Literal":
        return base[_parse_literal_arguments(node)]

    args: Any = _parse_type_arguments(node, depth)
    if name == "Optional":
        if len(args) != 1:
            raise UnsupportedCatalogTypeError(
                "Optional[...] requires exactly one type argument"
            )
        args = args[0]

    try:
        return base[args]
    except TypeError as exc:
        raise UnsupportedCatalogTypeError(f"invalid arguments for {name}[...]") from exc


def _parse_subscripted_type(node: ast.Subscript, depth: int) -> Any:
    """Convert ``name[...]`` into a Python type using validated arguments."""
    name = _name_of(node.value)
    if name not in _SUBSCRIPTABLE_TYPES:
        raise UnsupportedCatalogTypeError(
            f"{name or 'this expression'} does not accept type arguments"
        )
    base = _parse_type_node(node.value, depth + 1)
    return _apply_subscript(name, base, node.slice, depth)


def _parse_union_type(node: ast.BinOp, depth: int) -> Any:
    """Convert ``left | right`` (PEP 604 union) into a Python type."""
    if not isinstance(node.op, ast.BitOr):
        raise UnsupportedCatalogTypeError(
            "only allowlisted type names, subscriptions and unions are supported"
        )
    left = _parse_type_node(node.left, depth + 1)
    right = _parse_type_node(node.right, depth + 1)
    return left | right


def _parse_named_type(node: ast.AST) -> Any:
    """Convert a plain type reference (``name``, ``typing.Name``, ``None``)."""
    if isinstance(node, ast.Name):
        return _resolve_type(node.id)

    if isinstance(node, ast.Constant) and node.value is None:
        return type(None)

    if isinstance(node, ast.Attribute):
        name = _name_of(node)
        if name is None:
            raise UnsupportedCatalogTypeError(
                "only 'typing.<Type>' attributes are supported"
            )
        return _resolve_type(name)

    raise UnsupportedCatalogTypeError(
        "only allowlisted type names, subscriptions and unions are supported"
    )


def _parse_type_node(node: ast.AST, depth: int = 0) -> Any:
    """Convert an allowlisted AST node into a Python type."""
    if depth > _MAX_TYPE_DEPTH:
        raise UnsupportedCatalogTypeError("type expression is too deeply nested")

    if isinstance(node, ast.Subscript):
        return _parse_subscripted_type(node, depth)
    if isinstance(node, ast.BinOp):
        return _parse_union_type(node, depth)
    return _parse_named_type(node)


def parse_catalog_type(type_expr: Any) -> Any:
    """Return the Python type declared by a catalog input.

    :param type_expr: type declaration from the catalog (for example
        ``"List[str]"`` or ``"Optional[int]"``)
    :raises UnsupportedCatalogTypeError: if the declaration is malformed,
        unsupported or could contain executable code
    """
    if not isinstance(type_expr, str) or not type_expr.strip():
        raise UnsupportedCatalogTypeError("type declaration must be a non-empty string")
    if len(type_expr) > _MAX_TYPE_EXPRESSION_LENGTH:
        raise UnsupportedCatalogTypeError("type declaration is too long")

    try:
        parsed = ast.parse(type_expr, mode="eval")
    except (SyntaxError, ValueError) as exc:
        raise UnsupportedCatalogTypeError(
            f"invalid type declaration {type_expr!r}"
        ) from exc

    try:
        return _parse_type_node(parsed.body)
    except UnsupportedCatalogTypeError as exc:
        raise UnsupportedCatalogTypeError(
            f"unsupported type declaration {type_expr!r}: {exc}"
        ) from exc
