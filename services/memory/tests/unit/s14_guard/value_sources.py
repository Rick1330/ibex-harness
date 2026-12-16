"""Public facade for local value-source resolution."""

from __future__ import annotations

import ast

from .models import ScanState, Scope
from .value_calls import (
    fail_closed_call_parameters,
)
from .value_calls import (
    record_call_receiver_parameters as _record_call_receiver_parameters,
)
from .value_calls import resolve_callable_returns as _resolve_callable_returns
from .value_fields import resolve_attribute as _resolve_attribute
from .value_receivers import (
    AttributeResolution,
    ReturnSource,
    SourceValue,
    parameter_receiver_is_unknown,
)

__all__ = [
    "AttributeResolution",
    "ReturnSource",
    "SourceValue",
    "fail_closed_call_parameters",
    "parameter_receiver_is_unknown",
    "record_call_receiver_parameters",
    "resolve_attribute",
    "resolve_callable_returns",
]


def resolve_attribute(
    state: ScanState, scope: Scope, expr: ast.Attribute
) -> AttributeResolution:
    return _resolve_attribute(state, scope, expr)


def resolve_callable_returns(
    state: ScanState, scope: Scope, call: ast.Call
):
    return _resolve_callable_returns(state, scope, call)


def record_call_receiver_parameters(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    finalize: bool = False,
) -> bool:
    return _record_call_receiver_parameters(
        state, scope, call, finalize=finalize
    )
