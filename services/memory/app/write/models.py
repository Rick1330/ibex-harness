"""Write orchestration command and outcome models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from app.conflict.types import ConflictDecision
from app.write.labels import MemoryLabelInput


class WriteOutcomeKind(StrEnum):
    CREATED = "created"
    QUARANTINED = "quarantined"


@dataclass(frozen=True, slots=True)
class CreateMemoryCommand:
    org_id: UUID
    agent_id: UUID
    content: str
    category: str = "factual"
    confidence: float = 0.80
    session_id: UUID | None = None
    visibility: str = "agent"
    tags: tuple[str, ...] = ()
    pinned: bool = False
    metadata: dict[str, Any] | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    expires_at: datetime | None = None
    expected_session_revision: int | None = None
    labels: tuple[MemoryLabelInput, ...] = ()
    created_by_user: UUID | None = None

    def __post_init__(self) -> None:
        if not self.labels:
            object.__setattr__(
                self,
                "labels",
                (MemoryLabelInput(label=self.category, confidence=self.confidence),),
            )


@dataclass(frozen=True, slots=True)
class MemoryRow:
    id: UUID
    org_id: UUID
    agent_id: UUID
    content: str
    content_tokens: int
    category: str
    confidence: float
    status: str
    source: str
    pii_detected: bool
    pii_redacted: bool
    session_id: UUID | None
    visibility: str
    pinned: bool
    tags: tuple[str, ...]
    metadata: dict[str, Any]
    retrieval_count: int
    usefulness_score: float
    valid_from: datetime
    valid_until: datetime | None
    created_at: datetime
    updated_at: datetime
    # Full label set for half-life decay (F4-030a). Empty → scorers use (category,).
    categories: tuple[str, ...] = ()
    lifecycle_revision: int = 1
    tombstoned: bool = False
    expires_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class WriteOutcome:
    kind: WriteOutcomeKind
    memory: MemoryRow
    near_duplicate_candidates: tuple[UUID, ...] = ()
    conflict_decisions: tuple[ConflictDecision, ...] = ()
    embedding: tuple[float, ...] | None = None
    embedding_model: str | None = None
