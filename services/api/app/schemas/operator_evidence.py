"""Tenant-scoped, metadata-only operator evidence summary."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.response_base import OperatorResponseModel

EvidenceRange = Literal["24h", "7d", "30d"]
EvidenceCompleteness = Literal[
    "complete",
    "partial",
    "sampled",
    "late",
    "redacted",
    "expired",
    "deleted",
    "simulated",
]
EvidenceRunStatus = Literal["ok", "error"]
EvidenceDeliveryStatus = Literal["pending", "in_flight", "delivered", "failed", "poison"]
EvidenceCaptureMode = Literal["none", "metadata_only", "redacted", "full"]


class EvidenceCompletenessCounts(OperatorResponseModel):
    """What the capture layer recorded, one bucket per `evidence_runs.completeness`."""

    complete: int = Field(default=0, ge=0)
    partial: int = Field(default=0, ge=0)
    sampled: int = Field(default=0, ge=0)
    late: int = Field(default=0, ge=0)
    redacted: int = Field(default=0, ge=0)
    expired: int = Field(default=0, ge=0)
    deleted: int = Field(default=0, ge=0)
    simulated: int = Field(default=0, ge=0)


class EvidenceStatusCounts(OperatorResponseModel):
    """Operation outcome, kept separate from capture completeness.

    Evidence of a failed operation is still complete evidence, so an `error` row
    does not lower the capture count.
    """

    ok: int = Field(default=0, ge=0)
    error: int = Field(default=0, ge=0)


class EvidenceDeliveryCounts(OperatorResponseModel):
    """Relay health for the same window, grouped by `evidence_outbox.delivery_status`."""

    pending: int = Field(default=0, ge=0)
    in_flight: int = Field(default=0, ge=0)
    delivered: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    poison: int = Field(default=0, ge=0)


class EvidenceCapturePolicy(OperatorResponseModel):
    """The organization-level capture policy, plus its agent overrides.

    `mode` is the organization-wide row (`agent_id IS NULL`); `None` means no
    such row exists and the deployment default applies. Agent rows are counted
    rather than folded in: they resolve per agent, so no single agent mode
    describes the organization.
    """

    mode: EvidenceCaptureMode | None = None
    agent_overrides: int = Field(default=0, ge=0)


class EvidenceLegalHold(OperatorResponseModel):
    """An active hold preserves data; it is not a completeness claim."""

    active: bool
    since: datetime | None = None


class OperatorEvidenceSummary(OperatorResponseModel):
    """`operator.evidence.summary.v1`.

    Every field states a fact this service can read. Nothing here is a verdict:
    the contract deliberately does not call a run "certified", because a run row
    holds no digest of its own — the only digest in the plane is
    `evidence_outbox.payload_digest`, per event.
    """

    schema_version: Literal["operator.evidence.summary.v1"] = "operator.evidence.summary.v1"
    range: EvidenceRange
    window_start: datetime
    window_end: datetime
    observed_at: datetime
    runs_total: int = Field(ge=0)
    capture_complete_runs: int = Field(ge=0)
    completeness: EvidenceCompletenessCounts
    statuses: EvidenceStatusCounts
    last_run_at: datetime | None = None
    delivery: EvidenceDeliveryCounts
    # The oldest row in the window that has not reached `delivered`, across
    # pending, in_flight, failed, and poison. `None` only when every row settled.
    oldest_unsettled_at: datetime | None = None
    last_delivered_at: datetime | None = None
    capture_policy: EvidenceCapturePolicy
    legal_hold: EvidenceLegalHold


class OperatorEvidenceSummaryQuery(BaseModel):
    range: EvidenceRange = "24h"
