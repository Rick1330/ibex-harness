"""ADR-0101 worker usage-fact identity, completeness mapping, and validation."""

# Pure helpers shared by the atomic reservation finalize/outbox writer and the
# delivery path. Bounds and payload vocabulary mirror packages/billing/factwriter.go;
# no prompt, memory, or other content belongs in a usage fact.

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

MAX_PROVIDER_LEN = 64
MAX_MODEL_LEN = 256
MAX_REQUEST_ID_LEN = 128
MAX_RATE_CARD_VERSION_LEN = 64
MAX_FALLBACK_REASON_LEN = 128
MAX_UINT32 = 4_294_967_295
ALLOWED_COMPLETENESS = frozenset({"partial", "complete"})
_COMPLETENESS_MAP = {"complete": "complete", "estimated": "partial"}


# Prospector D203 conflicts with D211; repo class docstrings have no leading blank line.
class UsageFactValidationError(ValueError):  # noqa: D203, RUF100
    """The event cannot be represented as a valid usage fact."""


def usage_export_event_id(
    *, org_id: UUID, reservation_id: UUID, finalized_version: int
) -> UUID:
    """Stable deterministic event identity for one finalized reservation version."""
    if finalized_version < 1:
        raise UsageFactValidationError("finalized_version must be positive")
    canonical = f"ibex:usage-export:v1:{org_id}:{reservation_id}:{finalized_version}"
    return uuid5(NAMESPACE_URL, canonical)


def map_reservation_completeness(value: str) -> str:
    """Map reservation settlement completeness to the usage-facts vocabulary."""
    mapped = _COMPLETENESS_MAP.get(value)
    if mapped is None:
        raise UsageFactValidationError(
            f"unsupported reservation completeness {value!r}"
        )
    return mapped


def _require_uuid(value: Any, field: str) -> UUID:
    if not isinstance(value, UUID):
        raise UsageFactValidationError(f"{field} must be a UUID")
    if value.int == 0:
        raise UsageFactValidationError(f"{field} must not be nil")
    return value


def _require_text(
    value: Any, field: str, *, max_len: int, allow_empty: bool = False
) -> str:
    if not isinstance(value, str):
        raise UsageFactValidationError(f"{field} must be a string")
    if not allow_empty and not value.strip():
        raise UsageFactValidationError(f"{field} is required")
    if len(value) > max_len:
        raise UsageFactValidationError(f"{field} exceeds {max_len} bytes")
    return value


def _require_optional_text(value: Any, field: str, *, max_len: int) -> str | None:
    if value is None:
        return None
    return _require_text(value, field, max_len=max_len, allow_empty=True)


def _require_token(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise UsageFactValidationError(f"{field} must be an integer")
    if value < 0 or value > MAX_UINT32:
        raise UsageFactValidationError(f"{field} out of UInt32 range")
    return value


def _require_cost(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise UsageFactValidationError("estimated_cost_cents must be an integer")
    if value < 0:
        raise UsageFactValidationError("estimated_cost_cents must be non-negative")
    return value


def _require_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise UsageFactValidationError(f"{field} must be a datetime")
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def format_clickhouse_datetime(value: datetime) -> str:
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


# Prospector D203 conflicts with D211; repo class docstrings have no leading blank line.
@dataclass(frozen=True, slots=True)
class UsageFactEvent:  # noqa: D203, RUF100
    """One immutable worker usage fact ready for ClickHouse delivery."""

    event_id: UUID
    org_id: UUID
    agent_id: UUID
    request_id: str
    provider: str
    model: str
    original_model: str | None
    fallback_model: str | None
    fallback_reason: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_cents: int
    rate_card_version: str
    completeness: str
    occurred_at: datetime

    def validated(self) -> UsageFactEvent:
        _require_uuid(self.event_id, "event_id")
        _require_uuid(self.org_id, "org_id")
        _require_uuid(self.agent_id, "agent_id")
        _require_text(self.request_id, "request_id", max_len=MAX_REQUEST_ID_LEN)
        _require_text(self.provider, "provider", max_len=MAX_PROVIDER_LEN)
        _require_text(self.model, "model", max_len=MAX_MODEL_LEN)
        _require_optional_text(
            self.original_model, "original_model", max_len=MAX_MODEL_LEN
        )
        _require_optional_text(
            self.fallback_model, "fallback_model", max_len=MAX_MODEL_LEN
        )
        _require_text(
            self.fallback_reason,
            "fallback_reason",
            max_len=MAX_FALLBACK_REASON_LEN,
            allow_empty=True,
        )
        input_tokens = _require_token(self.input_tokens, "input_tokens")
        output_tokens = _require_token(self.output_tokens, "output_tokens")
        total_tokens = _require_token(self.total_tokens, "total_tokens")
        if total_tokens != input_tokens + output_tokens:
            raise UsageFactValidationError(
                "total_tokens must equal input_tokens + output_tokens"
            )
        _require_cost(self.estimated_cost_cents)
        _require_text(
            self.rate_card_version,
            "rate_card_version",
            max_len=MAX_RATE_CARD_VERSION_LEN,
        )
        if self.completeness not in ALLOWED_COMPLETENESS:
            raise UsageFactValidationError(
                f"invalid completeness {self.completeness!r}"
            )
        _require_datetime(self.occurred_at, "occurred_at")
        return self

    def to_clickhouse_row(
        self, *, received_at: datetime | None = None
    ) -> dict[str, Any]:
        event = self.validated()
        received = received_at or datetime.now(UTC)
        return {
            "event_id": str(event.event_id),
            "request_id": event.request_id,
            "org_id": str(event.org_id),
            "agent_id": str(event.agent_id),
            "provider": event.provider,
            "model": event.model,
            "original_model": event.original_model,
            "fallback_model": event.fallback_model,
            "fallback_reason": event.fallback_reason,
            "input_tokens": event.input_tokens,
            "output_tokens": event.output_tokens,
            "total_tokens": event.total_tokens,
            "estimated_cost_cents": event.estimated_cost_cents,
            "actual_cost_cents": None,
            "rate_card_version": event.rate_card_version,
            "completeness": event.completeness,
            "occurred_at": format_clickhouse_datetime(event.occurred_at),
            "received_at": format_clickhouse_datetime(received),
        }


def usage_fact_from_outbox_row(row: Mapping[str, Any]) -> UsageFactEvent:
    """Decode one claimed outbox row into a validated usage fact."""
    event_id = row["event_id"]
    org_id = row["org_id"]
    agent_id = row["agent_id"]
    event = UsageFactEvent(
        event_id=event_id if isinstance(event_id, UUID) else UUID(str(event_id)),
        org_id=org_id if isinstance(org_id, UUID) else UUID(str(org_id)),
        agent_id=agent_id if isinstance(agent_id, UUID) else UUID(str(agent_id)),
        request_id=str(row["request_id"]),
        provider=str(row["provider"]),
        model=str(row["model"]),
        original_model=(
            None if row["original_model"] is None else str(row["original_model"])
        ),
        fallback_model=(
            None if row["fallback_model"] is None else str(row["fallback_model"])
        ),
        fallback_reason=str(row["fallback_reason"]),
        input_tokens=int(row["input_tokens"]),
        output_tokens=int(row["output_tokens"]),
        total_tokens=int(row["total_tokens"]),
        estimated_cost_cents=int(row["estimated_cost_cents"]),
        rate_card_version=str(row["rate_card_version"]),
        completeness=str(row["completeness"]),
        occurred_at=row["occurred_at"],
    )
    return event.validated()
