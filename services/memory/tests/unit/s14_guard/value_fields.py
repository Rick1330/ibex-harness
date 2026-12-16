"""Attribute and field value-source resolution."""

from __future__ import annotations

import ast

from .models import ScanState, Scope
from .value_arguments import (
    _ALIAS_CHAIN_LIMIT,
    _ARGUMENT_BINDING_KINDS,
    _EXPANSION_WORK_LIMIT,
    _argument_map,
    _bind_call_argument,
    _bind_entries,
    _binding_rhs,
    _call_scope,
    _default_entries,
    _dict_values,
    _expand_sequence,
    _expanded_positional_args,
    _ExpansionBudget,
    _keyword_argument_map,
    _keyword_items,
    _literal_dict,
    _literal_dict_values,
    _literal_sequence,
    _positional_argument_map,
    _resolve_aliased,
    _sequence_element_items,
    _sequence_elements,
    _single_argument_items,
    _unbound_parameter_names,
    _unknown_entries,
    _unknown_marker,
    _unknown_parameter_scope,
)

__all__ = [
    "_ALIAS_CHAIN_LIMIT",
    "_ARGUMENT_BINDING_KINDS",
    "_EXPANSION_WORK_LIMIT",
    "_ExpansionBudget",
    "_argument_map",
    "_bind_call_argument",
    "_bind_entries",
    "_binding_rhs",
    "_call_scope",
    "_default_entries",
    "_dict_values",
    "_expand_sequence",
    "_expanded_positional_args",
    "_keyword_argument_map",
    "_keyword_items",
    "_literal_dict",
    "_literal_dict_values",
    "_literal_sequence",
    "_positional_argument_map",
    "_resolve_aliased",
    "_sequence_element_items",
    "_sequence_elements",
    "_single_argument_items",
    "_unbound_parameter_names",
    "_unknown_entries",
    "_unknown_marker",
    "_unknown_parameter_scope",
    "resolve_attribute",
]
from .value_field_data import (
    _dataclass_resolution,
    _DataclassRequest,
    _entry_value,
    _field_info,
    _scope_attribute_writes,
)
from .value_receivers import (
    AttributeResolution,
    SourceValue,
    _annotation_receiver,
    _class_has_member,
    _Receiver,
    _resolve_receivers,
)


def _receiver_field_values(
    state: ScanState,
    receiver: _Receiver,
    scope: Scope,
    attr: str,
) -> tuple[list[SourceValue], bool, bool]:
    info = _field_info(state, receiver.cls, receiver.module, attr)
    if not any(entry.fn is not None for entry in info.entries):
        request = _DataclassRequest(
            state, receiver, scope, attr, info.entries
        )
        dataclass = _dataclass_resolution(request)
        if dataclass is not None:
            return dataclass
    if info.entries:
        values = [
            _entry_value(state, receiver, entry, scope) for entry in info.entries
        ]
        return values, False, False
    if _class_has_member(
        state, receiver.cls, receiver.module, attr
    ):
        return [], True, False
    return [], False, True


def _classify_resolution(
    values: list[SourceValue], declared_safe: bool, unknown: bool
) -> AttributeResolution:
    if unknown:
        return AttributeResolution("unknown", tuple(values))
    if values:
        return AttributeResolution("values", tuple(values))
    if declared_safe:
        return AttributeResolution("safe")
    return AttributeResolution("external")


def _resolution_from_receivers(
    state: ScanState,
    scope: Scope,
    attr: str,
    receivers: list[_Receiver],
) -> AttributeResolution:
    values: list[SourceValue] = []
    declared_safe = False
    unknown = False
    for receiver in receivers:
        rec_values, rec_safe, rec_unknown = _receiver_field_values(
            state, receiver, scope, attr
        )
        values.extend(rec_values)
        declared_safe = declared_safe or rec_safe
        unknown = unknown or rec_unknown
    return _classify_resolution(values, declared_safe, unknown)


def _merge_direct_writes(
    direct: tuple[SourceValue, ...],
    resolution: AttributeResolution,
) -> AttributeResolution:
    if not direct:
        return resolution
    if resolution.status == "values":
        return AttributeResolution(
            "values", (*direct, *resolution.values)
        )
    if resolution.status == "safe":
        return AttributeResolution("values", direct)
    return AttributeResolution(
        "unknown", (*direct, *resolution.values)
    )


def _safe_annotation_resolution(
    state: ScanState,
    scope: Scope,
    expr: ast.Attribute,
) -> AttributeResolution | None:
    if not isinstance(expr.value, ast.Name):
        return None
    receiver = _annotation_receiver(state, scope, expr.value.id)
    if receiver is None:
        return None
    resolution = _resolution_from_receivers(
        state, scope, expr.attr, [receiver]
    )
    if resolution.status in {"safe", "values"}:
        return resolution
    return None


def resolve_attribute(
    state: ScanState, scope: Scope, expr: ast.Attribute
) -> AttributeResolution:
    """Resolve local attribute writes, constructor fields and class fields."""
    direct = _scope_attribute_writes(scope, expr.attr, expr.value)
    receivers = _resolve_receivers(state, scope, expr.value)
    if receivers:
        resolution = _resolution_from_receivers(
            state, scope, expr.attr, receivers
        )
    elif direct:
        resolution = (
            _safe_annotation_resolution(state, scope, expr)
            or AttributeResolution("external")
        )
    else:
        resolution = AttributeResolution("external")
    return _merge_direct_writes(direct, resolution)
