"""Unit tests for the shared ledger adapter using injected session scopes."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from ibex_idempotency import (
    KIND_CONFLICT,
    KIND_IN_PROGRESS,
    KIND_OWNED,
    KIND_REPLAY,
    KIND_TERMINAL_FAILED,
    ClaimPrincipal,
    ClaimRequest,
    ClaimToken,
    FinalizeSpec,
    LedgerConflictError,
    LedgerError,
    LedgerValidationError,
    PostgresIdempotencyLedger,
)

_HASH = "a" * 64


class _Row(dict):
    pass


class _Result:
    def __init__(self, row: _Row | None = None, rowcount: int = 0) -> None:
        self._row = row
        self.rowcount = rowcount

    def mappings(self) -> _Result:
        return self

    def first(self) -> _Row | None:
        return self._row

    def one(self) -> _Row:
        assert self._row is not None
        return self._row


class _FakeSession:
    def __init__(self, results: list[_Result]) -> None:
        self._results = list(results)
        self.executed: list[str] = []
        self.calls: list[tuple[str, dict | None]] = []

    async def execute(self, statement, params=None):  # type: ignore[no-untyped-def]
        self.executed.append(str(statement))
        self.calls.append((str(statement), params))
        return self._results.pop(0)


class _FailingSession(_FakeSession):
    """Session whose every statement fails at the driver boundary."""

    def __init__(self, error: Exception) -> None:
        super().__init__([])
        self._error = error

    async def execute(self, statement, params=None):  # type: ignore[no-untyped-def]
        raise self._error


def _scope(session: _FakeSession):
    @asynccontextmanager
    async def _cm(_org_id: str):
        yield session

    return _cm


def _probe_scope(session: _FakeSession):
    @asynccontextmanager
    async def _cm():
        yield session

    return _cm


def _row(state: str, request_hash: str, **overrides: object) -> _Row:
    row = _Row(
        id=uuid4(),
        request_hash=request_hash,
        state=state,
        status_code=None,
        response_payload=b'{"ok":true}' if state == "finalized" else None,
        lease_expires_at=None,
        reconcile_next_attempt_at=None,
        version=1,
    )
    row.update(overrides)
    return row


def _ledger(session: _FakeSession, *, lease_seconds: float = 120.0) -> PostgresIdempotencyLedger:
    return PostgresIdempotencyLedger(  # type: ignore[arg-type]
        object(), lease_seconds=lease_seconds, session_scope=_scope(session)
    )


def _operational_error(statement: str) -> OperationalError:
    return OperationalError(statement, {}, Exception("connection refused"))


_DRIVER_ERRORS = [
    _operational_error("INSERT"),
    OSError("pool is closed"),
    TimeoutError("pool checkout timed out"),
]


def _claim_request(
    *,
    key: str = "k",
    request_hash: str = _HASH,
    operation: str | None = None,
) -> ClaimRequest:
    return ClaimRequest(
        principal=ClaimPrincipal(org_id=uuid4(), agent_id=uuid4()),
        key=key,
        request_hash=request_hash,
        operation=operation,
    )


async def _claim(session: _FakeSession, *, key: str = "k", request_hash: str = _HASH):
    return await _ledger(session).claim(
        _claim_request(key=key, request_hash=request_hash)
    )


@pytest.mark.asyncio
async def test_inspect_org_maps_state_counts() -> None:
    org_id = uuid4()
    session = _FakeSession(
        [
            _Result(
                _Row(
                    claimed=3,
                    claimed_expired=1,
                    finalized=4,
                    reconciling=5,
                    failed_terminal=6,
                    unsupported=2,
                )
            ),
            _Result(_Row(held=False)),
        ]
    )
    inspection = await _ledger(session).inspect_org(org_id)
    assert inspection.claimed == 3
    assert inspection.claimed_expired == 1
    assert inspection.finalized == 4
    assert inspection.reconciling == 5
    assert inspection.failed_terminal == 6
    assert inspection.unsupported == 2
    assert inspection.held is False
    assert "organization_id = :org_id" in session.executed[0]
    assert "state='reconciling'" in session.executed[0]
    assert "state='failed_terminal'" in session.executed[0]
    assert session.calls[0][1] == {"org_id": org_id}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("held", "want"),
    [(True, True), (False, False)],
    ids=["active-hold", "no-hold"],
)
async def test_inspect_org_reports_active_legal_hold(held: bool, want: bool) -> None:
    org_id = uuid4()
    session = _FakeSession(
        [
            _Result(
                _Row(
                    claimed=0,
                    claimed_expired=0,
                    finalized=0,
                    reconciling=0,
                    failed_terminal=0,
                    unsupported=0,
                )
            ),
            _Result(_Row(held=held)),
        ]
    )
    inspection = await _ledger(session).inspect_org(org_id)
    assert inspection.held is want
    # The hold read is org-scoped and matches only an uncleared hold.
    assert "ibex_core.legal_holds" in session.executed[1]
    assert "org_id = :org_id" in session.executed[1]
    assert "cleared_at IS NULL" in session.executed[1]
    assert session.calls[1][1] == {"org_id": org_id}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [OperationalError("stmt", None, Exception("down")), OSError("pool exhausted")],
    ids=["database", "os"],
)
async def test_inspect_org_maps_failure_to_ledger_error(error: Exception) -> None:
    ledger = _ledger(_FailingSession(error))
    with pytest.raises(LedgerError):
        await ledger.inspect_org(uuid4())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("results", "kind", "status", "response"),
    [
        ([_Result(_row("claimed", _HASH))], KIND_OWNED, None, None),
        (
            [_Result(None), _Result(_row("finalized", _HASH, status_code=201, version=2))],
            KIND_REPLAY,
            201,
            b'{"ok":true}',
        ),
        ([_Result(_row("claimed", "b" * 64))], KIND_CONFLICT, None, None),
        (
            [
                _Result(None),
                _Result(
                    _row(
                        "claimed",
                        _HASH,
                        lease_expires_at=datetime.now(tz=UTC) + timedelta(seconds=30),
                    )
                ),
            ],
            KIND_IN_PROGRESS,
            None,
            None,
        ),
    ],
)
async def test_claim_maps_row_to_outcome(results, kind, status, response) -> None:
    outcome = await _claim(_FakeSession(results))
    assert outcome.kind == kind
    assert outcome.claim is not None
    assert outcome.status == status
    assert outcome.response == response


@pytest.mark.asyncio
async def test_claim_reports_positive_retry_hint_within_lease() -> None:
    future = datetime.now(tz=UTC) + timedelta(seconds=30)
    session = _FakeSession(
        [_Result(None), _Result(_row("claimed", _HASH, lease_expires_at=future))]
    )
    outcome = await _claim(session)
    assert outcome.kind == KIND_IN_PROGRESS
    assert outcome.retry_after is not None
    assert outcome.retry_after >= 1


@pytest.mark.asyncio
async def test_claim_rejects_invalid_claim() -> None:
    ledger = _ledger(_FakeSession([]))
    request = _claim_request(key="", request_hash="x")
    with pytest.raises(LedgerError):
        await ledger.claim(request)


@pytest.mark.asyncio
async def test_finalize_prepare_replaces_the_stored_response() -> None:
    """``prepare`` runs before the ledger write and its bytes are what is stored."""
    session = _FakeSession([_Result(_row("finalized", _HASH), rowcount=1)])
    ledger = _ledger(session)
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)

    async def prepare(s: _FakeSession) -> bytes:
        assert s is session, "prepare must run inside the ledger transaction"
        return b'{"erased": true}'

    await ledger.finalize(claim, status=201, response=b'{"data":{}}', prepare=prepare)
    assert session.calls[-1][1]["response"] == b'{"erased": true}'


@pytest.mark.asyncio
async def test_finalize_prepare_maps_a_driver_failure_to_ledger_error() -> None:
    ledger = _ledger(_FailingSession(OperationalError("stmt", None, Exception("down"))))
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)

    async def prepare(session) -> bytes:  # type: ignore[no-untyped-def]
        del session
        return b"{}"

    with pytest.raises(LedgerError):
        await ledger.finalize(claim, status=201, response=b"{}", prepare=prepare)


@pytest.mark.asyncio
async def test_finalize_raises_conflict_when_not_owned() -> None:
    ledger = _ledger(_FakeSession([_Result(None, rowcount=0)]))
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)
    with pytest.raises(LedgerConflictError):
        await ledger.finalize(claim, status=201, response=b"{}")


@pytest.mark.asyncio
async def test_finalize_in_transaction_uses_the_supplied_session_only() -> None:
    session = _FakeSession([_Result(_Row(), rowcount=1)])

    def _forbidden_scope(_org_id: str):
        raise AssertionError("finalize_in_transaction must not open a session scope")

    ledger = PostgresIdempotencyLedger(  # type: ignore[arg-type]
        object(), session_scope=_forbidden_scope
    )
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "key", _HASH, version=7)

    await ledger.finalize_in_transaction(
        session, claim, FinalizeSpec(status=201, response=b'{"ok":true}')
    )

    assert len(session.calls) == 1
    statement, params = session.calls[0]
    assert "state='claimed'" in statement
    assert "version=:version" in statement
    assert params == {
        "id": claim.claim_id,
        "org_id": claim.org_id,
        "agent_id": claim.agent_id,
        "key": "key",
        "request_hash": _HASH,
        "version": 7,
        "status": 201,
        "response": b'{"ok":true}',
    }
    assert not hasattr(session, "commit")
    assert not hasattr(session, "rollback")


@pytest.mark.asyncio
async def test_finalize_in_transaction_raises_conflict_when_not_owned() -> None:
    session = _FakeSession([_Result(None, rowcount=0)])
    ledger = _ledger(_FakeSession([]))
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)
    with pytest.raises(LedgerConflictError):
        await ledger.finalize_in_transaction(
            session, claim, FinalizeSpec(status=200, response=b"{}")
        )


@pytest.mark.parametrize("error", _DRIVER_ERRORS)
@pytest.mark.asyncio
async def test_finalize_in_transaction_maps_driver_error(error: Exception) -> None:
    session = _FailingSession(error)
    ledger = _ledger(_FakeSession([]))
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)
    with pytest.raises(LedgerError):
        await ledger.finalize_in_transaction(
            session, claim, FinalizeSpec(status=200, response=b"{}")
        )


def test_as_ledger_error_maps_foreign_key_to_validation() -> None:
    from ibex_idempotency.ledger import _as_ledger_error

    class _Orig(Exception):
        sqlstate = "23503"

    mapped = _as_ledger_error(IntegrityError("insert", {}, _Orig()))
    assert isinstance(mapped, LedgerValidationError)

    class _Other(Exception):
        sqlstate = "23505"

    assert not isinstance(
        _as_ledger_error(IntegrityError("insert", {}, _Other())), LedgerValidationError
    )


def test_claim_token_is_immutable() -> None:
    token = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)
    with pytest.raises(FrozenInstanceError):
        token.version = 2  # type: ignore[misc]
    assert isinstance(token.claim_id, UUID)


@pytest.mark.asyncio
async def test_ping_uses_probe_scope_and_requires_all_privileges() -> None:
    session = _FakeSession(
        [
            _Result(
                _Row(
                    table_exists=True,
                    can_select=True,
                    can_insert=True,
                    can_update=True,
                    can_delete=True,
                )
            )
        ]
    )
    ledger = PostgresIdempotencyLedger(  # type: ignore[arg-type]
        object(), probe_scope=_probe_scope(session)
    )
    await ledger.ping()
    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_ping_fails_closed_when_privilege_missing() -> None:
    session = _FakeSession(
        [
            _Result(
                _Row(
                    table_exists=True,
                    can_select=True,
                    can_insert=True,
                    can_update=True,
                    can_delete=False,
                )
            )
        ]
    )
    ledger = PostgresIdempotencyLedger(  # type: ignore[arg-type]
        object(), probe_scope=_probe_scope(session)
    )
    with pytest.raises(LedgerError, match="not ready"):
        await ledger.ping()


@pytest.mark.asyncio
async def test_claim_binds_lease_as_timedelta() -> None:
    session = _FakeSession([_Result(_row("claimed", _HASH))])
    await _ledger(session, lease_seconds=30).claim(_claim_request())
    _, params = session.calls[0]
    assert params is not None
    assert params["lease"] == timedelta(seconds=30)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("operation", "stored"),
    [
        ("memory.create", "memory.create"),
        ("  memory.create  ", "memory.create"),
        (None, None),
        ("", None),
        ("   ", None),
    ],
    ids=["set", "trimmed", "none", "empty", "blank"],
)
async def test_claim_persists_operation_scope(operation: str | None, stored: str | None) -> None:
    session = _FakeSession([_Result(_row("claimed", _HASH))])
    await _ledger(session).claim(
        _claim_request(key="k", request_hash=_HASH, operation=operation)
    )
    statement, params = session.calls[0]
    assert "operation_scope" in statement
    assert ":operation_scope" in statement
    assert params is not None
    assert params["operation_scope"] == stored


@pytest.mark.asyncio
async def test_claim_rejects_oversized_operation_before_session() -> None:
    session = _FakeSession([])
    ledger = _ledger(session)
    request = _claim_request(operation="o" * 129)
    with pytest.raises(LedgerValidationError):
        await ledger.claim(request)
    assert session.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("next_attempt", "want_retry"),
    [
        (datetime.now(tz=UTC) + timedelta(seconds=30), True),
        (datetime.now(tz=UTC) - timedelta(seconds=30), False),
        (None, False),
    ],
    ids=["future", "past", "null"],
)
async def test_claim_reconciling_is_in_progress_never_reclaimed(
    next_attempt: datetime | None, want_retry: bool
) -> None:
    row = _row("reconciling", _HASH, reconcile_next_attempt_at=next_attempt)
    session = _FakeSession([_Result(None), _Result(row)])
    outcome = await _claim(session)
    assert outcome.kind == KIND_IN_PROGRESS
    assert outcome.claim is not None
    assert outcome.status is None
    assert outcome.response is None
    if want_retry:
        assert outcome.retry_after is not None
        assert outcome.retry_after >= 1
    else:
        assert outcome.retry_after == 1


@pytest.mark.asyncio
async def test_claim_failed_terminal_is_terminal_failed_never_replayed() -> None:
    session = _FakeSession(
        [
            _Result(None),
            _Result(_row("failed_terminal", _HASH, status_code=500, response_payload=b"err")),
        ]
    )
    outcome = await _claim(session)
    assert outcome.kind == KIND_TERMINAL_FAILED
    assert outcome.claim is not None
    assert outcome.status is None
    assert outcome.response is None
    assert outcome.retry_after is None


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["reconciling", "failed_terminal"], ids=["reconciling", "failed"])
async def test_claim_hash_conflict_precedes_special_states(state: str) -> None:
    session = _FakeSession([_Result(None), _Result(_row(state, "b" * 64))])
    outcome = await _claim(session)
    assert outcome.kind == KIND_CONFLICT


@pytest.mark.asyncio
async def test_claim_reclaims_expired_lease() -> None:
    import datetime as dt

    expired = dt.datetime.now(tz=dt.UTC) - timedelta(seconds=1)
    session = _FakeSession(
        [
            _Result(None),
            _Result(_row("claimed", _HASH, version=2, lease_expires_at=expired)),
            _Result(_Row(version=3)),
        ]
    )
    outcome = await _claim(session)
    assert outcome.kind == KIND_OWNED
    assert outcome.claim is not None
    assert outcome.claim.version == 3


@pytest.mark.asyncio
async def test_claim_lost_reclaim_race_reports_in_progress() -> None:
    import datetime as dt

    expired = dt.datetime.now(tz=dt.UTC) - timedelta(seconds=1)
    session = _FakeSession(
        [_Result(None), _Result(_row("claimed", _HASH, lease_expires_at=expired)), _Result(None)]
    )
    outcome = await _claim(session)
    assert outcome.kind == KIND_IN_PROGRESS
    assert outcome.retry_after == 1


@pytest.mark.asyncio
async def test_claim_missing_row_raises() -> None:
    ledger = _ledger(_FakeSession([_Result(None), _Result(None)]))
    request = _claim_request()
    with pytest.raises(LedgerError, match="disappeared"):
        await ledger.claim(request)


@pytest.mark.asyncio
async def test_claim_unsupported_state_raises() -> None:
    ledger = _ledger(_FakeSession([_Result(None), _Result(_row("mystery_state", _HASH))]))
    request = _claim_request()
    with pytest.raises(LedgerError, match="unsupported"):
        await ledger.claim(request)


@pytest.mark.asyncio
async def test_release_raises_conflict_when_not_owned() -> None:
    ledger = _ledger(_FakeSession([_Result(None, rowcount=0)]))
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)
    with pytest.raises(LedgerConflictError):
        await ledger.release(claim)


@pytest.mark.parametrize("error", _DRIVER_ERRORS)
@pytest.mark.asyncio
async def test_claim_maps_driver_error_to_ledger_error(error: Exception) -> None:
    ledger = _ledger(_FailingSession(error))
    request = _claim_request()
    with pytest.raises(LedgerError):
        await ledger.claim(request)


@pytest.mark.parametrize("error", _DRIVER_ERRORS)
@pytest.mark.asyncio
async def test_finalize_maps_driver_error_to_ledger_error(error: Exception) -> None:
    ledger = _ledger(_FailingSession(error))
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)
    with pytest.raises(LedgerError):
        await ledger.finalize(claim, status=200, response=b"{}")


@pytest.mark.parametrize("error", _DRIVER_ERRORS)
@pytest.mark.asyncio
async def test_release_maps_driver_error_to_ledger_error(error: Exception) -> None:
    ledger = _ledger(_FailingSession(error))
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)
    with pytest.raises(LedgerError):
        await ledger.release(claim)


@pytest.mark.asyncio
async def test_heartbeat_extends_owned_claim_without_bumping_version() -> None:
    session = _FakeSession([_Result(_Row(), rowcount=1)])
    ledger = _ledger(session, lease_seconds=30)
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=7)

    owned = await ledger.heartbeat(claim)

    assert owned is True
    statement, params = session.calls[0]
    assert "UPDATE ibex_core.idempotency_ledger" in statement
    assert "lease_expires_at = NOW() + CAST(:lease AS interval)" in statement
    assert "organization_id=:org_id" in statement
    assert "version=:version" in statement
    assert "state='claimed'" in statement
    assert "version=version+1" not in statement
    assert params == {
        "id": claim.claim_id,
        "org_id": claim.org_id,
        "agent_id": claim.agent_id,
        "key": "k",
        "request_hash": _HASH,
        "version": 7,
        "lease": timedelta(seconds=30),
    }


@pytest.mark.parametrize(
    "claim",
    [
        pytest.param(
            ClaimToken(UUID(int=0), uuid4(), uuid4(), "k", _HASH, version=1),
            id="nil-claim-id",
        ),
        pytest.param(
            ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=0),
            id="zero-version",
        ),
        pytest.param(
            ClaimToken(uuid4(), uuid4(), uuid4(), "   ", _HASH, version=1),
            id="blank-key",
        ),
    ],
)
@pytest.mark.asyncio
async def test_heartbeat_rejects_invalid_token_before_opening_session(
    claim: ClaimToken,
) -> None:
    def _forbidden_scope(_org_id: str):
        raise AssertionError("invalid claim must be rejected before opening a session")

    ledger = PostgresIdempotencyLedger(  # type: ignore[arg-type]
        object(), session_scope=_forbidden_scope
    )
    with pytest.raises(LedgerValidationError):
        await ledger.heartbeat(claim)


@pytest.mark.asyncio
async def test_heartbeat_returns_false_when_row_not_owned() -> None:
    session = _FakeSession([_Result(None, rowcount=0)])
    ledger = _ledger(session)
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)

    assert await ledger.heartbeat(claim) is False


@pytest.mark.parametrize("error", _DRIVER_ERRORS)
@pytest.mark.asyncio
async def test_heartbeat_maps_driver_error_to_ledger_error(error: Exception) -> None:
    ledger = _ledger(_FailingSession(error))
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)
    with pytest.raises(LedgerError):
        await ledger.heartbeat(claim)


@pytest.mark.parametrize(
    ("lease_seconds", "expected"),
    [(120.0, 40.0), (9.0, 3.0), (3.0, 1.0), (1.0, 1.0)],
    ids=["default", "nine", "three", "floored"],
)
def test_heartbeat_interval_is_a_third_of_the_lease_with_floor(
    lease_seconds: float, expected: float
) -> None:
    ledger = _ledger(_FakeSession([]), lease_seconds=lease_seconds)
    assert ledger.heartbeat_interval_seconds == expected
    assert ledger.lease_seconds == max(1.0, lease_seconds)
