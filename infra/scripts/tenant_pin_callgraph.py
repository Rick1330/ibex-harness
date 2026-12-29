#!/usr/bin/env python3
"""In-file caller-graph edge helpers for ``check-tenant-pin.py``.

A bare reference, a selector call, a method value ending an expression, and a
parenthesised selector call all reach the same-file declaration. Extra edges
can only make an unexported helper *less* trusted, so over-recording fails
closed.

Stdlib only. Imported by ``tenant_pin_rules.py`` from the same directory.
"""

from __future__ import annotations

import re

_SELECTOR_VALUE_TAIL = r"(?=[ \t\r]*(?:[,;)\]}]|\n|$))"


def _selector_value_edge(text: str, name: str) -> bool:
    """True when ``.name`` appears as a method value or parenthesised call.

    A method value (``f := x.getAgents``, ``pass(x.getAgents)``,
    ``return x.getAgents``) ends an expression, and ``(x.getAgents)(...)``
    ends its parenthesised selector before the call. A selector inside a
    comparison or a longer field chain does not have that shape, so a plain
    field read is not treated as a call edge.
    """
    word = re.escape(name)
    pattern = rf"\.\s*{word}\b{_SELECTOR_VALUE_TAIL}"
    return re.search(pattern, text) is not None


def _name_edge(text: str, name: str) -> bool:
    """True when ``text`` reaches a declaration called ``name``."""
    word = re.escape(name)
    if re.search(rf"(?<![\w.]){word}\b", text):
        return True
    if re.search(rf"\.\s*{word}\s*\(", text):
        return True
    if name[0].isupper():
        return False
    return _selector_value_edge(text, name)


def _called_names(text: str, decl_names: set[str], own_name: str | None) -> list[str]:
    """Declaration names referenced or method-called in ``text``, minus self.

    A bare reference is a call edge too: ``f := forward`` then ``f(tx)`` runs
    ``forward`` even though the name never appears in call position. A method
    call (``s.readAgents(...)``), a method value (``f := x.getAgents``), and a
    parenthesised selector call (``(x.getAgents)(...)``) are edges as well: the
    receiver selects the same-file method, and a method that reads through its
    transaction must keep the caller that reached it. A selector without a call
    in a field position (``opts.DocsURL`` compared to a string) stays a
    different symbol. Extra edges can only make an unexported helper *less*
    trusted, so over-recording fails closed.
    """
    edges: list[str] = []
    for name in decl_names:
        if name == own_name:
            continue
        if _name_edge(text, name):
            edges.append(name)
    return edges


def _calls_name(body: str, name: str) -> bool:
    word = re.escape(name)
    patterns = (
        rf"(?<![\w.]){word}\s*\(",
        rf"\.\s*{word}\s*\(",
    )
    return any(re.search(pattern, body) for pattern in patterns)


def _calls_pinned(body: str, pinned: list[object]) -> bool:
    return any(
        _calls_name(body, entry.name)
        for entry in pinned
        if entry.name is not None
    )
