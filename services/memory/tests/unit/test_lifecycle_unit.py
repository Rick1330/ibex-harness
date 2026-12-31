"""Unit tests for lifecycle fencing and forget persistence (scripted sessions)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest

from app.exceptions import (
    LegalHoldActiveError,
    MemoryNotFoundError,
    MemoryOrganizationUnavailableError,
    StaleLifecycleError,
)
from app.lifecycle import (
    ExtractionSessionFence,
    ForgetMemory,
    MemoryLifecycleEvent,
    _matches_session_fence,
    enqueue_memory_lifecycle_event,
    forget_memory_session,
    lock_organization_for_memory_write,
    require_extraction_session,
)

ORG = uuid4()
AGENT = uuid4()
MEM = uuid4()
SESSION = uuid4()


class _FakeMappings:
    def __init__(self, row: dict | None) -> None:
        self._row = row

    def one_or_none(self) -> dict | None:
        return self._row


class _FakeResult:
    def __init__(self, *, mapping: dict | None = None, scalar: object | None = None) -> None:
        self._mapping = mapping
        self._scalar = scalar

    def mappings(self) -> _FakeMappings:
        return _FakeMappings(self._mapping)

    def scalar_one_or_none(self) -> object | None:
        return self._scalar


class _ScriptedSession:
    """Async session double that returns queued results in call order."""

    def __init__(self, results: list[_FakeResult]) -> None:
        self._results = list(results)
        self.executed = 0
        self.calls: list[tuple[object, object | None]] = []

    async def execute(self, statement: object, params: object | None = None) -> _FakeResult:
        self.calls.append((statement, params))
        assert self._results, "unexpected session.execute — script exhausted"
        self.executed += 1
        return self._results.pop(0)


def _fence(*, session_id: UUID | None, expected_revision: int | None) -> ExtractionSessionFence:
    return ExtractionSessionFence(
        org_id=ORG,
        agent_id=AGENT,
        session_id=session_id,
        expected_revision=expected_revision,
    )


def _forget(*, expected_revision: int = 1) -> ForgetMemory:
    return ForgetMemory(
        org_id=ORG,
        agent_id=AGENT,
        memory_id=MEM,
        expected_revision=expected_revision,
    )


def _with_hold_check(results: list[_FakeResult]) -> list[_FakeResult]:
    """Insert the (not-held) hold lookup where forget performs it.

    Forget resolves and locks the target first — a 404 must not reveal the
    organization's hold state for an id the caller cannot read — so the hold
    lookup follows the target's ``tombstoned`` row.
    """
    out: list[_FakeResult] = []
    for result in results:
        out.append(result)
        if isinstance(result._mapping, dict) and "tombstoned" in result._mapping:
            out.append(_FakeResult(scalar=None))
    return out


async def _forget_success(results: list[_FakeResult]) -> tuple[int, int]:
    session = _ScriptedSession(_with_hold_check(results))
    with patch("app.lifecycle.lock_organization_for_memory_write", AsyncMock()):
        revision = await forget_memory_session(session, _forget())
    return revision, session.executed


async def _forget_raises(results: list[_FakeResult], exc, match) -> None:
    session = _ScriptedSession(_with_hold_check(results))
    with (
        patch("app.lifecycle.lock_organization_for_memory_write", AsyncMock()),
        pytest.raises(exc, match=match),
    ):
        await forget_memory_session(session, _forget())


async def _call_lock(session: _ScriptedSession) -> None:
    with patch("app.lifecycle.set_service_org", AsyncMock()):
        await lock_organization_for_memory_write(session, ORG)


@pytest.mark.asyncio
async def test_lock_organization_active_acquires_advisory_and_row_lock() -> None:
    session = _ScriptedSession(
        [_FakeResult(), _FakeResult(mapping={"status": "active", "deleted_at": None})]
    )
    await _call_lock(session)
    assert session.executed == 2


@pytest.mark.parametrize(
    "mapping",
    [
        None,
        {"status": "cancelled", "deleted_at": None},
        {"status": "active", "deleted_at": datetime.now(tz=UTC)},
    ],
    ids=["missing", "cancelled", "deleted"],
)
@pytest.mark.asyncio
async def test_lock_organization_rejects_unavailable(mapping: dict | None) -> None:
    session = _ScriptedSession([_FakeResult(), _FakeResult(mapping=mapping)])
    with pytest.raises(MemoryOrganizationUnavailableError):
        await _call_lock(session)


@pytest.mark.asyncio
async def test_require_session_absent_and_no_revision_is_noop() -> None:
    session = _ScriptedSession([])
    await require_extraction_session(session, _fence(session_id=None, expected_revision=None))
    assert session.executed == 0


@pytest.mark.parametrize(
    ("fence", "match"),
    [
        (_fence(session_id=None, expected_revision=1), "without session_id"),
        (_fence(session_id=SESSION, expected_revision=None), "revision is required"),
        (_fence(session_id=SESSION, expected_revision=0), "revision is required"),
    ],
    ids=["revision_without_session", "missing_revision", "non_positive_revision"],
)
@pytest.mark.asyncio
async def test_require_session_revision_guard_raises(fence, match: str) -> None:
    with pytest.raises(StaleLifecycleError, match=match):
        await require_extraction_session(_ScriptedSession([]), fence)


@pytest.mark.asyncio
async def test_require_session_matching_row_passes() -> None:
    session = _ScriptedSession(
        [
            _FakeResult(
                mapping={
                    "agent_id": AGENT,
                    "status": "completed",
                    "deleted_at": None,
                    "lifecycle_revision": 3,
                }
            )
        ]
    )
    with patch("app.lifecycle.set_service_org", AsyncMock()):
        await require_extraction_session(session, _fence(session_id=SESSION, expected_revision=3))
    assert session.executed == 1


@pytest.mark.asyncio
async def test_require_session_stale_row_raises() -> None:
    session = _ScriptedSession(
        [
            _FakeResult(
                mapping={
                    "agent_id": AGENT,
                    "status": "completed",
                    "deleted_at": None,
                    "lifecycle_revision": 1,
                }
            )
        ]
    )
    with (
        patch("app.lifecycle.set_service_org", AsyncMock()),
        pytest.raises(StaleLifecycleError, match="stale or ineligible"),
    ):
        await require_extraction_session(session, _fence(session_id=SESSION, expected_revision=3))


def test_matches_session_fence_all_branches() -> None:
    fence = _fence(session_id=SESSION, expected_revision=2)
    matching = {
        "agent_id": AGENT,
        "status": "completed",
        "deleted_at": None,
        "lifecycle_revision": 2,
    }
    cases: list[tuple[dict | None, bool]] = [
        (None, False),
        ({**matching, "agent_id": uuid4()}, False),
        ({**matching, "status": "active"}, False),
        ({**matching, "deleted_at": datetime.now(tz=UTC)}, False),
        ({**matching, "lifecycle_revision": 1}, False),
        (matching, True),
    ]
    for row, expected in cases:
        assert _matches_session_fence(row, fence) is expected


@pytest.mark.parametrize(
    ("event", "match"),
    [
        (
            MemoryLifecycleEvent(org_id=ORG, memory_id=MEM, revision=0, event_type="created"),
            "positive",
        ),
        (
            MemoryLifecycleEvent(org_id=ORG, memory_id=MEM, revision=1, event_type="bogus"),
            "unsupported",
        ),
    ],
    ids=["non_positive_revision", "unknown_event_type"],
)
@pytest.mark.asyncio
async def test_enqueue_rejects_invalid_event(event, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        await enqueue_memory_lifecycle_event(_ScriptedSession([]), event)


@pytest.mark.asyncio
async def test_enqueue_writes_outbox_and_ledger_with_same_params() -> None:
    event = MemoryLifecycleEvent(
        org_id=ORG, memory_id=MEM, revision=3, event_type="created"
    )
    session = _ScriptedSession([_FakeResult(), _FakeResult()])
    await enqueue_memory_lifecycle_event(session, event)
    assert session.executed == 2
    outbox_sql, outbox_params = session.calls[0]
    ledger_sql, ledger_params = session.calls[1]
    assert "memory_lifecycle_outbox" in str(outbox_sql)
    assert "memory_revision_ledger" in str(ledger_sql)
    assert ledger_params == outbox_params
    assert outbox_params is not None
    assert outbox_params["revision"] == 3
    assert outbox_params["event_type"] == "created"


@pytest.mark.asyncio
async def test_forget_full_path_advances_source_session() -> None:
    revision, executed = await _forget_success(
        [
            _FakeResult(scalar=SESSION),
            _FakeResult(scalar=SESSION),
            _FakeResult(mapping={"lifecycle_revision": 1, "tombstoned": False}),
            _FakeResult(mapping={"lifecycle_revision": 2}),
            _FakeResult(),
            _FakeResult(),
            # forget erases labels, feedback, relationships, escalations, ledger
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            # outbox event plus append-only revision ledger row
            _FakeResult(),
        ]
    )
    assert (revision, executed) == (2, 13)


@pytest.mark.asyncio
async def test_forget_without_source_session_skips_session_lock() -> None:
    revision, executed = await _forget_success(
        [
            _FakeResult(scalar=None),
            _FakeResult(mapping={"lifecycle_revision": 1, "tombstoned": False}),
            _FakeResult(mapping={"lifecycle_revision": 2}),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
        ]
    )
    assert (revision, executed) == (2, 11)


@pytest.mark.asyncio
async def test_forget_missing_source_session_lock_skips_advance() -> None:
    revision, executed = await _forget_success(
        [
            _FakeResult(scalar=SESSION),
            _FakeResult(scalar=None),
            _FakeResult(mapping={"lifecycle_revision": 1, "tombstoned": False}),
            _FakeResult(mapping={"lifecycle_revision": 2}),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
            _FakeResult(),
        ]
    )
    assert (revision, executed) == (2, 12)


@pytest.mark.asyncio
async def test_forget_missing_target_raises_before_consulting_the_hold() -> None:
    """An unknown id is a 404 even when the organization is under legal hold."""
    session = _ScriptedSession([_FakeResult(scalar=None), _FakeResult(mapping=None)])
    with (
        patch("app.lifecycle.lock_organization_for_memory_write", AsyncMock()),
        pytest.raises(MemoryNotFoundError),
    ):
        await forget_memory_session(session, _forget())
    assert session.executed == 2, "the hold must not be consulted for an unknown target"


@pytest.mark.asyncio
async def test_forget_active_hold_refuses_after_resolving_the_target() -> None:
    """A held organization is refused only after the target resolves."""
    session = _ScriptedSession(
        [
            _FakeResult(scalar=None),
            _FakeResult(mapping={"lifecycle_revision": 1, "tombstoned": False}),
            _FakeResult(scalar=1),
        ]
    )
    with (
        patch("app.lifecycle.lock_organization_for_memory_write", AsyncMock()),
        pytest.raises(LegalHoldActiveError),
    ):
        await forget_memory_session(session, _forget())
    assert session.executed == 3


@pytest.mark.asyncio
async def test_forget_missing_target_raises_not_found() -> None:
    await _forget_raises(
        [_FakeResult(scalar=None), _FakeResult(mapping=None)], MemoryNotFoundError, None
    )


@pytest.mark.asyncio
async def test_forget_tombstoned_target_raises_stale() -> None:
    await _forget_raises(
        [_FakeResult(scalar=None), _FakeResult(mapping={"lifecycle_revision": 1, "tombstoned": True})],
        StaleLifecycleError,
        "stale",
    )


@pytest.mark.asyncio
async def test_forget_target_revision_mismatch_raises_stale() -> None:
    await _forget_raises(
        [_FakeResult(scalar=None), _FakeResult(mapping={"lifecycle_revision": 5, "tombstoned": False})],
        StaleLifecycleError,
        "stale",
    )


@pytest.mark.asyncio
async def test_forget_tombstone_returns_nothing_raises_stale() -> None:
    await _forget_raises(
        [
            _FakeResult(scalar=None),
            _FakeResult(mapping={"lifecycle_revision": 1, "tombstoned": False}),
            _FakeResult(mapping=None),
        ],
        StaleLifecycleError,
        "changed during forget",
    )


@pytest.mark.asyncio
async def test_forget_rejects_non_positive_expected_revision() -> None:
    with pytest.raises(StaleLifecycleError, match="must be positive"):
        await forget_memory_session(_ScriptedSession([]), _forget(expected_revision=0))
