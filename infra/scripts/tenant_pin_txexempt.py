#!/usr/bin/env python3
"""Struct-tx exemption helpers for ``check-tenant-pin.py``.

An unexported receiver/parameter wrapper earns credit only when every direct
own ``<var>.<field>`` use is unshadowed and the variable is not reassigned in
the body. The binding and shadow analysis lives in ``tenant_pin_txscope.py``.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from tenant_pin_scope import _parameter_bindings, _wrapper_type
from tenant_pin_txscope import (
    _OwnTexts,
    _TxFieldQuery,
    _tx_field_status,
    _tx_field_used,
)

if TYPE_CHECKING:
    from tenant_pin_rules import Unit


def _tx_conduit(unit: Unit, tx_wrappers: dict[str, set[str]]) -> bool:
    """True for an unexported unit that receives a transaction from its caller.

    Such a unit can pass the transaction to another helper without touching the
    tx field itself, so it can be a trusted *caller* in the exemption graph. It
    is not exempt from being scanned: a direct unpinned read in its own body is
    still a violation, and it confers trust only when its own callers are
    trusted (see ``_caller_trusted``).
    """
    if unit.kind != "decl":
        return False
    if unit.name is None:
        return False
    if unit.name[0].isupper():
        return False
    if re.search(r"\*sql\.Tx\b", unit.params):
        return True
    return any(
        re.search(rf"(?<![\w.])\*?{re.escape(name)}\b", unit.params)
        for name in tx_wrappers
    )


def _own_tx_field_used(query: _TxFieldQuery) -> bool:
    return _tx_field_used(query)


def _struct_tx_exempt(
    params: str,
    tx_wrappers: dict[str, set[str]],
    body: str,
    texts: _OwnTexts,
) -> bool:
    """True when a tx-carrying receiver/parameter uses its own tx field.

    The field must be read through the receiver or parameter variable declared
    with the same-file wrapper type (``w.tx``, ``in.tx``), not through another
    value that happens to have a ``.tx`` field. A rebound variable, or any own
    use inside a nested/header shadow, earns no credit.
    """
    statuses: list[tuple[bool, bool]] = []
    for variable, declared in _parameter_bindings(params).items():
        fields = tx_wrappers.get(_wrapper_type(declared))
        if fields is None:
            continue
        query = _TxFieldQuery(body, variable, fields, texts)
        statuses.append(_tx_field_status(query))
    if any(rejected for rejected, _used in statuses):
        return False
    return any(used for _rejected, used in statuses)
