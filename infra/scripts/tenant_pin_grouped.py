#!/usr/bin/env python3
"""Grouped ``var (...)`` / ``const (...)`` binding helpers for ``check-tenant-pin.py``.

Local grouped specs share the package splitter: raw-string newlines do not end
a spec and Go semicolon insertion decides every ordinary newline, so a
continuation line after an operator is not a binding name.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from tenant_pin_specs import (
    SpecTexts,
    _grouped_paren_body,
    _spec_texts,
    _split_grouped_specs,
    _top_level_spans,
)

GROUPED_DECL = re.compile(r"\b(?:var|const)\s*\(")
_LEADING_IDENT = re.compile(r"[^\W\d]\w*")


class _GroupedBody(NamedTuple):
    start: int
    body: str
    texts: SpecTexts


def _grouped_body(
    code: str, match: re.Match[str], texts: SpecTexts
) -> _GroupedBody | None:
    opening = code.find("(", match.start())
    if opening == -1:
        return None
    body = _grouped_paren_body(code, opening, texts)
    if body is None:
        return None
    start, _closing, text, body_texts = body
    return _GroupedBody(start, text, body_texts)


def _lhs_items(lhs: str) -> list[str]:
    """Split an assignment LHS on top-level commas."""
    return [lhs[start:end].strip() for start, end in _top_level_spans(lhs)]


def _leading_ident(item: str) -> str | None:
    match = _LEADING_IDENT.match(item)
    if match is None:
        return None
    return match.group(0)


def _grouped_spec_names(spec: str) -> set[str]:
    head = spec.split("=", 1)[0]
    names = (_leading_ident(item) for item in _lhs_items(head))
    return {name for name in names if name is not None}


def _spec_binds_name(spec: str, name: str) -> bool:
    return name in _grouped_spec_names(spec)


def _grouped_specs(
    code: str,
    match: re.Match[str],
    texts: SpecTexts,
) -> tuple[int, list[tuple[int, str]]] | None:
    body = _grouped_body(code, match, texts)
    if body is None:
        return None
    specs = _split_grouped_specs(body.body, body.texts)
    return body.start, specs


def _grouped_match_offsets(
    code: str,
    match: re.Match[str],
    name: str,
    texts: SpecTexts,
) -> list[int]:
    grouped = _grouped_specs(code, match, texts)
    if grouped is None:
        return []
    start, specs = grouped
    return [
        start + offset
        for offset, spec in specs
        if _spec_binds_name(spec, name)
    ]


def _grouped_binding_offsets(
    name: str,
    code: str,
    raw_newlines: frozenset[int] = frozenset(),
    nocomment: str | None = None,
) -> list[int]:
    """Offsets where a grouped ``var (...)`` / ``const (...)`` binds ``name``."""
    texts = _spec_texts(raw_newlines, nocomment)
    offsets: list[int] = []
    for match in GROUPED_DECL.finditer(code):
        offsets.extend(_grouped_match_offsets(code, match, name, texts))
    return offsets


def _grouped_binding_names(
    code: str,
    raw_newlines: frozenset[int] = frozenset(),
    nocomment: str | None = None,
) -> set[str]:
    """Local names bound by grouped ``var (...)`` / ``const (...)`` specs."""
    texts = _spec_texts(raw_newlines, nocomment)
    names: set[str] = set()
    for match in GROUPED_DECL.finditer(code):
        grouped = _grouped_specs(code, match, texts)
        if grouped is None:
            continue
        _, specs = grouped
        names.update(
            name
            for _, spec in specs
            for name in _grouped_spec_names(spec)
        )
    return names
