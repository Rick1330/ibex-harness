#!/usr/bin/env python3
"""Entry point for SQL tail validation used by GUC-write predicates."""

from __future__ import annotations

from tenant_pin_tail_clause import (
    _ALIAS_AS,
    _ALIAS_BARE,
    _ALLOW_EXPR,
    _tail_remainder_after,
)
from tenant_pin_tail_expr import _TAIL_TOKEN, _tail_tokens

def _case_delta(token: str) -> int:
    lowered = token.lower()
    if lowered == "case":
        return 1
    if lowered == "end":
        return -1
    return 0


def _open_case_depth(text: str, end: int) -> int:
    depth = 0
    for token in _TAIL_TOKEN.findall(text[:end]):
        depth = max(0, depth + _case_delta(token))
    return depth


def _tail_fragment_status(
    stripped: str,
    select_head: bool,
    open_case: int,
    bounded_setop: bool = False,
) -> bool | None:
    """Validate the complete text after a matched GUC call, failing closed."""
    tokens = _tail_tokens(stripped)
    if not tokens:
        return True
    try:
        run = (tokens, open_case, select_head, bounded_setop)
        mode = _ALLOW_EXPR | _ALIAS_AS | (_ALIAS_BARE if select_head else 0)
        ok = _tail_remainder_after(run, 0, 0, mode)
    except RecursionError:
        return None
    if ok is None:
        return None
    return True if ok else False


def _tail_fragment_ok(
    stripped: str, select_head: bool, open_case: int
) -> bool:
    """True when the tail is write evidence (indeterminate fails closed)."""
    return _tail_fragment_status(stripped, select_head, open_case) is not False
