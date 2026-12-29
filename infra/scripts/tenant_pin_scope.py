#!/usr/bin/env python3
"""Parameter and result scope parsing for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from tenant_pin_lexer import _match_pair
from tenant_pin_specs import _IDENT_FULL, _top_level_spans

if TYPE_CHECKING:
    from tenant_pin_rules import Unit

_PARAM_NAME = re.compile(r"\s*([^\W\d]\w*)")
_RESULT_TYPE_KEYWORDS = frozenset(
    {"map", "chan", "func", "struct", "interface"}
)


class UnitScope(NamedTuple):
    """Effective parameters, named results, enclosing locals, and own texts."""

    params: str
    result_names: frozenset[str]
    enclosing_local_names: frozenset[str] = frozenset()
    raw_newlines: frozenset[int] = frozenset()
    nocomment: str | None = None


def _strip_outer_parens(text: str) -> str:
    if not text.startswith("("):
        return text
    if not text.endswith(")"):
        return text
    return text[1:-1]


def _split_parameter_items(params: str) -> list[str]:
    """Split a masked Go parameter list on its top-level commas."""
    text = _strip_outer_parens(params.strip())
    return [text[start:end] for start, end in _top_level_spans(text)]


def _parse_param_item(item: str) -> tuple[str, str] | None:
    """Name and declared type of one parameter item, or ``None`` if type-only."""
    text = item.strip()
    match = _PARAM_NAME.match(text)
    if match is None:
        return None
    if text[match.end():].startswith("."):
        return None
    return match.group(1), text[match.end():].strip()


def _parameter_name(item: str) -> str | None:
    parsed = _parse_param_item(item)
    if parsed is None:
        return None
    return parsed[0]


def _parameter_names(params: str) -> set[str]:
    """Bound parameter names, ignoring package-qualified type selectors."""
    names = (_parameter_name(item) for item in _split_parameter_items(params))
    return {name for name in names if name is not None}


def _parameter_bindings(params: str) -> dict[str, str]:
    """Map each named parameter (including a named receiver) to its type."""
    bindings: dict[str, str] = {}
    pending: list[str] = []
    for item in _split_parameter_items(params):
        parsed = _parse_param_item(item)
        if parsed is None:
            pending = []
            continue
        name, declared = parsed
        if not declared:
            pending.append(name)
            continue
        bindings.update((bound, declared) for bound in (*pending, name))
        pending = []
    return bindings


def _strip_wrapper_prefix(text: str) -> str:
    current = text.strip()
    while current:
        if current.startswith("..."):
            current = current[3:].strip()
            continue
        if current.startswith("*"):
            current = current[1:].strip()
            continue
        if not current.startswith("("):
            break
        closing = _match_pair(current, 0, "(", ")")
        if closing != len(current) - 1:
            break
        current = current[1:-1].strip()
    return current


def _wrapper_type(declared: str) -> str:
    """The base type name of a possibly pointer/parenthesized parameter type."""
    return _strip_wrapper_prefix(declared)


def _combined_params(groups: tuple[str, ...]) -> str:
    """One syntactically valid parameter list from several parenthesized groups."""
    bodies = [_strip_outer_parens(group.strip()).strip() for group in groups]
    return f"({', '.join(body for body in bodies if body)})"


def _effective_params(unit: Unit) -> str:
    """Own and lexically enclosing parameter lists as one list."""
    return _combined_params((unit.params, *unit.enclosing_params))


def _effective_result_names(unit: Unit) -> frozenset[str]:
    """Own and lexically enclosing named result parameters."""
    return unit.result_names | unit.enclosing_result_names


def _unit_scope(unit: Unit) -> UnitScope:
    return UnitScope(
        _effective_params(unit),
        _effective_result_names(unit),
        unit.enclosing_local_names,
        unit.raw_newlines,
        unit.own_nocomment,
    )


def _call_site_scope(
    unit: Unit,
    raw_newlines: frozenset[int] | None = None,
    nocomment: str | None = None,
) -> UnitScope:
    raws = unit.raw_newlines if raw_newlines is None else raw_newlines
    text = unit.own_nocomment if nocomment is None else nocomment
    return UnitScope(
        _combined_params(unit.enclosing_params),
        unit.enclosing_result_names,
        unit.enclosing_local_names,
        raws,
        text,
    )


def _named_result_item(item: str) -> bool:
    """True when one result-list item declares a name, not just a type."""
    text = item.strip()
    match = _PARAM_NAME.match(text)
    if match is None:
        return False
    if match.group(1) in _RESULT_TYPE_KEYWORDS:
        return False
    rest = text[match.end():]
    if not rest:
        return False
    trimmed = rest.lstrip()
    if trimmed.startswith("."):
        return False
    return rest[0].isspace()


def _named_result_name(item: str) -> str | None:
    """The declared name in a clearly named result item, or ``None``."""
    if not _named_result_item(item):
        return None
    match = _PARAM_NAME.match(item.strip())
    if match is None:
        return None
    return match.group(1)


def _grouped_result_name(item: str, is_named: bool) -> str | None:
    if is_named:
        return None
    bare = item.strip()
    if _IDENT_FULL.fullmatch(bare) is None:
        return None
    return bare


def _result_list_items(text: str) -> list[str] | None:
    if not text.startswith("("):
        return None
    closing = _match_pair(text, 0, "(", ")")
    if closing == -1:
        return None
    return [
        text[1 + start:1 + end]
        for start, end in _top_level_spans(text[1:closing])
    ]


def _explicit_result_names(items: list[str]) -> set[str]:
    names = (_named_result_name(item) for item in items)
    return {name for name in names if name is not None}


def _leading_result_names(items: list[str], named: list[bool]) -> set[str]:
    names = (
        _grouped_result_name(item, flag)
        for item, flag in zip(items[:-1], named[:-1])
    )
    return {name for name in names if name is not None}


def _named_result_names(tail: str) -> frozenset[str]:
    """Names declared by a parenthesized named result list; empty otherwise."""
    items = _result_list_items(tail.strip())
    if items is None:
        return frozenset()
    named = [_named_result_item(item) for item in items]
    if not any(named):
        return frozenset()
    explicit = _explicit_result_names(items)
    leading = _leading_result_names(items, named)
    return frozenset(explicit | leading)


def _bound_by_params(name: str, params: str) -> bool:
    if not params:
        return False
    return name in _parameter_names(params)


def _parameter_shadows(
    name: str, params: str, result_names: frozenset[str] = frozenset()
) -> bool:
    if name in result_names:
        return True
    return name in _parameter_names(params)
