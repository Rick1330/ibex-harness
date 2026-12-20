"""Unit tests for ADR-0101 usage-fact identity, mapping, and validation."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.usage_fact_contract import (
    UsageFactEvent,
    UsageFactValidationError,
    map_reservation_completeness,
    usage_export_event_id,
    usage_fact_from_outbox_row,
)


def _event(**overrides: object) -> UsageFactEvent:
    org_id = overrides.pop("org_id", uuid4())
    values: dict[str, object] = {
        "event_id": usage_export_event_id(
            org_id=org_id, reservation_id=uuid4(), finalized_version=1
        ),
        "org_id": org_id,
        "agent_id": uuid4(),
        "request_id": str(uuid4()),
        "provider": "openai",
        "model": "gpt-4o-mini",
        "original_model": None,
        "fallback_model": None,
        "fallback_reason": "",
        "input_tokens": 10,
        "output_tokens": 20,
        "total_tokens": 30,
        "estimated_cost_cents": 5,
        "rate_card_version": "2",
        "completeness": "complete",
        "occurred_at": datetime(2026, 12, 20, tzinfo=UTC),
    }
    values.update(overrides)
    return UsageFactEvent(**values)  # type: ignore[arg-type]


def test_event_id_is_stable_and_scoped_to_org_reservation_version() -> None:
    org_id, reservation_id = uuid4(), uuid4()
    first = usage_export_event_id(
        org_id=org_id, reservation_id=reservation_id, finalized_version=2
    )
    second = usage_export_event_id(
        org_id=org_id, reservation_id=reservation_id, finalized_version=2
    )
    assert first == second
    assert first != usage_export_event_id(
        org_id=org_id, reservation_id=reservation_id, finalized_version=3
    )
    assert first != usage_export_event_id(
        org_id=uuid4(), reservation_id=reservation_id, finalized_version=2
    )
    assert first.version == 5
    with pytest.raises(UsageFactValidationError):
        usage_export_event_id(org_id=org_id, reservation_id=reservation_id, finalized_version=0)


def test_completeness_mapping_is_explicit() -> None:
    assert map_reservation_completeness("complete") == "complete"
    assert map_reservation_completeness("estimated") == "partial"
    with pytest.raises(UsageFactValidationError):
        map_reservation_completeness("partial")


def test_valid_event_has_no_content_or_actual_cost_in_clickhouse_row() -> None:
    event = _event().validated()
    row = event.to_clickhouse_row(received_at=datetime(2026, 12, 20, 1, tzinfo=UTC))
    assert row["event_id"] == str(event.event_id)
    assert row["org_id"] == str(event.org_id)
    assert row["actual_cost_cents"] is None
    assert row["original_model"] is None
    assert row["fallback_model"] is None
    assert row["fallback_reason"] == ""
    assert row["occurred_at"] == "2026-12-20 00:00:00.000"
    assert row["received_at"] == "2026-12-20 01:00:00.000"
    assert not any(key in row for key in ("prompt", "content", "memory", "text"))


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"total_tokens": 31}, "total_tokens"),
        ({"input_tokens": -1}, "UInt32|out of range"),
        ({"input_tokens": True}, "input_tokens must be an integer"),
        ({"estimated_cost_cents": -1}, "non-negative"),
        ({"estimated_cost_cents": True}, "estimated_cost_cents must be an integer"),
        ({"rate_card_version": ""}, "rate_card_version"),
        ({"provider": " "}, "provider"),
        ({"model": 42}, "model must be a string"),
        ({"completeness": "estimated"}, "completeness"),
        ({"org_id": UUID(int=0)}, "nil"),
        ({"event_id": "not-a-uuid"}, "event_id must be a UUID"),
        ({"occurred_at": "2026-12-20"}, "occurred_at must be a datetime"),
        ({"model": "x" * 257}, "model"),
        ({"request_id": "x" * 129}, "request_id"),
        ({"original_model": "x" * 257}, "original_model"),
    ],
)
def test_validation_rejects_invalid_usage_facts(
    overrides: dict[str, object], match: str
) -> None:
    event = _event(**overrides)
    with pytest.raises(UsageFactValidationError, match=match):
        event.validated()


def test_optional_models_and_naive_datetime_are_accepted() -> None:
    naive = datetime(2026, 12, 20, tzinfo=UTC).replace(tzinfo=None)
    event = _event(
        original_model="gpt-4o",
        fallback_model="gpt-4o-mini",
        fallback_reason="fallback",
        occurred_at=naive,
    ).validated()
    assert event.original_model == "gpt-4o"
    assert event.fallback_model == "gpt-4o-mini"
    assert event.occurred_at == naive
    assert event.to_clickhouse_row()["occurred_at"] == "2026-12-20 00:00:00.000"


def test_outbox_row_decodes_to_valid_event() -> None:
    event = _event()
    row = {
        "event_id": str(event.event_id),
        "org_id": str(event.org_id),
        "agent_id": str(event.agent_id),
        "request_id": event.request_id,
        "provider": event.provider,
        "model": event.model,
        "original_model": event.original_model,
        "fallback_model": event.fallback_model,
        "fallback_reason": event.fallback_reason,
        "input_tokens": event.input_tokens,
        "output_tokens": event.output_tokens,
        "total_tokens": event.total_tokens,
        "estimated_cost_cents": event.estimated_cost_cents,
        "rate_card_version": event.rate_card_version,
        "completeness": event.completeness,
        "occurred_at": event.occurred_at,
    }
    assert usage_fact_from_outbox_row(row) == event
