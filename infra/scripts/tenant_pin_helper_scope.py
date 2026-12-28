#!/usr/bin/env python3
"""Helper-call scope text builders for ``check-tenant-pin.py``.

A func literal passed to a pinning helper sees the package block plus every
enclosing function or literal body, not sibling function bodies. The masked and
nocomment views and the raw-string newline offsets all share one coordinate
space so grouped-spec parsing and local-binding checks agree.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from tenant_pin_lexer import _blank

if TYPE_CHECKING:
    from tenant_pin_rules import Unit


class HelperScope(NamedTuple):
    """Masked helper-scope text plus its raw-newline/nocomment views."""

    masked: str
    raw_newlines: frozenset[int] | None = None
    nocomment: str | None = None


def package_text(source: str, roots: list[Unit]) -> str:
    """``source`` with every top-level function declaration body blanked."""
    chars = list(source)
    for root in roots:
        if root.kind == "decl":
            _blank(chars, root.body[0], root.body[1] + 1)
    return "".join(chars)


def helper_scope_text(
    unit: Unit, package_scope: str, masked: str
) -> str:
    """Masked text whose bindings can shadow a helper at this call site."""
    if unit.kind != "literal":
        return masked
    parts = [package_scope]
    for start, end in unit.enclosing_bodies:
        parts.append(masked[start:end + 1])
    return "\n".join(parts)


def helper_scope_nocomment(
    unit: Unit, package_nocomment: str, nocomment: str
) -> str:
    """Nocomment text matching ``helper_scope_text`` offsets for ``unit``."""
    if unit.kind != "literal":
        return nocomment
    parts = [package_nocomment]
    for start, end in unit.enclosing_bodies:
        parts.append(nocomment[start:end + 1])
    return "\n".join(parts)


def _shifted_raw_newlines(
    raw_newlines: frozenset[int], start: int, end: int, base: int
) -> set[int]:
    return {
        base + offset - start
        for offset in raw_newlines
        if start <= offset <= end
    }


def helper_scope_raw_newlines(
    unit: Unit,
    masked_len: int,
    raw_newlines: frozenset[int],
) -> frozenset[int]:
    """Raw-string newline offsets matching ``helper_scope_text``."""
    if unit.kind != "literal":
        return raw_newlines
    offsets = set(raw_newlines)
    length = masked_len
    for start, end in unit.enclosing_bodies:
        offsets.update(
            _shifted_raw_newlines(raw_newlines, start, end, length + 1)
        )
        length += end - start + 2
    return frozenset(offsets)
