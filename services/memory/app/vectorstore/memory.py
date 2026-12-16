"""In-memory VectorStore for unit tests — proves ABC swapability."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isclose, sqrt
from uuid import UUID

from app.error_metadata import uuid_metadata_label
from app.vectorstore.base import (
    SearchHit,
    SearchMode,
    SearchRequest,
    UpsertRequest,
    VectorStore,
)


@dataclass
class _StoredEmbedding:
    org_id: UUID
    agent_id: UUID
    embedding: tuple[float, ...]
    embedding_model: str
    embedding_dim: int
    lifecycle_revision: int
    status: str = "active"
    deleted_at: datetime | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    tombstoned: bool = False
    expires_at: datetime | None = None


@dataclass(frozen=True)
class LifecycleState:
    """Row lifecycle metadata used to model production search fences."""

    lifecycle_revision: int
    status: str = "active"
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    deleted_at: datetime | None = None
    tombstoned: bool = False
    expires_at: datetime | None = None


@dataclass
class InMemoryVectorStore(VectorStore):
    """Dict-backed store. agent_id is recorded on upsert via optional registry."""

    _rows: dict[UUID, _StoredEmbedding] = field(default_factory=dict)
    _agents: dict[UUID, UUID] = field(default_factory=dict)
    _lifecycle: dict[
        UUID,
        tuple[
            str,
            datetime | None,
            datetime | None,
            datetime | None,
            int,
            bool,
            datetime | None,
        ],
    ] = field(default_factory=dict)
    default_min_similarity: float = 0.70
    default_ef_search: int = 64

    def bind_agent(self, memory_id: UUID, agent_id: UUID, *, lifecycle_revision: int) -> None:
        """Register an existing memory with its observed lifecycle revision."""
        if lifecycle_revision < 1:
            raise ValueError("lifecycle_revision must be positive")
        existing = self._rows.get(memory_id)
        if existing is not None and existing.agent_id != agent_id:
            msg = f"cannot rebind agent for stored memory {uuid_metadata_label(memory_id)}"
            raise ValueError(msg)
        self._agents[memory_id] = agent_id
        if memory_id not in self._lifecycle:
            self.set_lifecycle(
                memory_id, LifecycleState(lifecycle_revision=lifecycle_revision)
            )

    def set_lifecycle(self, memory_id: UUID, state: LifecycleState) -> None:
        """Set row lifecycle metadata used to model production search fences."""
        if state.lifecycle_revision < 1:
            raise ValueError("lifecycle_revision must be positive")
        self._lifecycle[memory_id] = _lifecycle_tuple(state)
        row = self._rows.get(memory_id)
        if row is not None:
            _apply_lifecycle(row, state)

    async def upsert(self, request: UpsertRequest) -> None:
        request.validate()
        self._require_same_org(request)
        agent_id = self._bound_agent(request.memory_id)
        lifecycle = self._lifecycle_snapshot(request.memory_id)
        if _revision_is_stale(request.expected_revision, lifecycle):
            raise LookupError(
                f"memory {uuid_metadata_label(request.memory_id)} lifecycle revision is stale"
            )
        self._rows[request.memory_id] = _stored_embedding(request, agent_id, lifecycle)

    def _require_same_org(self, request: UpsertRequest) -> None:
        existing = self._rows.get(request.memory_id)
        if existing is None:
            return
        if existing.org_id == request.org_id:
            return
        msg = (
            f"memory {uuid_metadata_label(request.memory_id)} not found for org "
            f"{uuid_metadata_label(request.org_id)}"
        )
        raise LookupError(msg)

    def _bound_agent(self, memory_id: UUID) -> UUID:
        agent_id = self._agents.get(memory_id)
        if agent_id is not None:
            return agent_id
        msg = f"bind_agent required before upsert for memory {uuid_metadata_label(memory_id)}"
        raise KeyError(msg)

    def _lifecycle_snapshot(self, memory_id: UUID):
        try:
            return self._lifecycle[memory_id]
        except KeyError as exc:
            msg = (
                "memory "
                f"{uuid_metadata_label(memory_id)} has no registered lifecycle snapshot"
            )
            raise LookupError(msg) from exc

    async def search(self, request: SearchRequest) -> list[SearchHit]:
        request.validate()
        _ = request.ef_search  # unused in-memory; kept for ABC parity
        threshold = (
            self.default_min_similarity
            if request.min_similarity is None
            else request.min_similarity
        )
        query = tuple(float(x) for x in request.query_embedding)
        hits: list[SearchHit] = []
        for memory_id, row in self._rows.items():
            similarity = self._similarity_if_visible(request, row, query, threshold)
            if similarity is not None:
                hits.append(SearchHit(memory_id=memory_id, similarity=similarity))
        hits.sort(key=lambda h: h.similarity, reverse=True)
        return hits[: request.limit]

    def _similarity_if_visible(
        self,
        request: SearchRequest,
        row: _StoredEmbedding,
        query: tuple[float, ...],
        threshold: float,
    ) -> float | None:
        if row.org_id != request.org_id or row.agent_id != request.agent_id:
            return None
        if not self._row_active(row):
            return None
        if request.mode is SearchMode.USER_RETRIEVAL and not self._row_temporally_visible(row):
            return None
        if _excluded_by_model_fence(request, row):
            return None
        similarity = _cosine_similarity(query, row.embedding)
        return similarity if similarity >= threshold else None

    @staticmethod
    def _row_active(row: _StoredEmbedding) -> bool:
        return row.status == "active" and row.deleted_at is None and not row.tombstoned

    @staticmethod
    def _row_temporally_visible(row: _StoredEmbedding) -> bool:
        now = datetime.now(tz=UTC)
        if row.valid_from is not None and row.valid_from > now:
            return False
        if row.valid_until is not None and row.valid_until <= now:
            return False
        return row.expires_at is None or row.expires_at > now

    async def delete(self, *, memory_id: UUID, org_id: UUID, expected_revision: int) -> None:
        if expected_revision < 1:
            raise ValueError("expected_revision must be positive")
        row = self._row_for_delete(memory_id, org_id)
        lifecycle = self._lifecycle.get(memory_id, _row_lifecycle(row))
        if _delete_is_stale(row, expected_revision, lifecycle):
            raise LookupError(
                f"memory {uuid_metadata_label(memory_id)} lifecycle revision is stale"
            )
        del self._rows[memory_id]

    def _row_for_delete(self, memory_id: UUID, org_id: UUID) -> _StoredEmbedding:
        row = self._rows.get(memory_id)
        if row is None:
            raise LookupError(
                f"memory {uuid_metadata_label(memory_id)} lifecycle revision is stale"
            )
        if row.org_id != org_id:
            raise LookupError(
                f"memory {uuid_metadata_label(memory_id)} lifecycle revision is stale"
            )
        return row


def _lifecycle_tuple(state: LifecycleState):
    return (
        state.status,
        state.valid_from,
        state.valid_until,
        state.deleted_at,
        state.lifecycle_revision,
        state.tombstoned,
        state.expires_at,
    )


def _apply_lifecycle(row: _StoredEmbedding, state: LifecycleState) -> None:
    row.status = state.status
    row.valid_from = state.valid_from
    row.valid_until = state.valid_until
    row.deleted_at = state.deleted_at
    row.lifecycle_revision = state.lifecycle_revision
    row.tombstoned = state.tombstoned
    row.expires_at = state.expires_at


def _row_lifecycle(row: _StoredEmbedding):
    return (
        row.status,
        row.valid_from,
        row.valid_until,
        row.deleted_at,
        row.lifecycle_revision,
        row.tombstoned,
        row.expires_at,
    )


def _revision_is_stale(expected_revision: int, lifecycle) -> bool:
    if lifecycle[4] != expected_revision:
        return True
    return bool(lifecycle[5])


def _delete_is_stale(row: _StoredEmbedding, expected_revision: int, lifecycle) -> bool:
    if row.lifecycle_revision != expected_revision:
        return True
    if lifecycle[4] != expected_revision:
        return True
    if lifecycle[5]:
        return True
    if lifecycle[3] is not None:
        return True
    return lifecycle[0] == "deleted"


def _stored_embedding(
    request: UpsertRequest, agent_id: UUID, lifecycle
) -> _StoredEmbedding:
    (
        status,
        valid_from,
        valid_until,
        deleted_at,
        lifecycle_revision,
        tombstoned,
        expires_at,
    ) = lifecycle
    return _StoredEmbedding(
        org_id=request.org_id,
        agent_id=agent_id,
        embedding=tuple(float(x) for x in request.embedding),
        embedding_model=request.embedding_model,
        embedding_dim=request.embedding_dim,
        status=status,
        valid_from=valid_from,
        valid_until=valid_until,
        deleted_at=deleted_at,
        lifecycle_revision=lifecycle_revision,
        tombstoned=tombstoned,
        expires_at=expires_at,
    )


def _excluded_by_model_fence(request: SearchRequest, row: _StoredEmbedding) -> bool:
    """Same fence as SEARCH_SQL: an unset model keeps every generation eligible."""
    fence = request.embedding_model_fence
    return fence is not None and row.embedding_model != fence


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        msg = "embedding dimensions must match"
        raise ValueError(msg)
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = sqrt(sum(x * x for x in a))
    nb = sqrt(sum(y * y for y in b))
    if isclose(na, 0.0) or isclose(nb, 0.0):
        return 0.0
    return dot / (na * nb)
