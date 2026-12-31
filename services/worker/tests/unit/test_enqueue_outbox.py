"""Unit tests for the ADR-0105 enqueue outbox adapter."""

from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import UUID, uuid4

import pytest
from ibex_idempotency import FinalizeSpec
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.enqueue_outbox import (
    ENQUEUE_RESPONSE_STATUS,
    MAX_OUTBOX_PAYLOAD_BYTES,
    EnqueueKeyConflict,
    EnqueueOutboxError,
    EnqueueRecord,
    OutboxPayloadTooLarge,
    OutboxReplay,
    PostgresEnqueueOutbox,
    encode_compact_json,
    encode_outbox_payload,
    enqueue_response_body,
)

_DEDUPE_CONSTRAINT = "worker_enqueue_outbox_org_agent_dedupe_key"


class _MappingResult:
    def __init__(self, row: object) -> None:
        self._row = row

    def mappings(self) -> _MappingResult:
        return self

    def first(self) -> object:
        return self._row

    def one(self) -> object:
        return self._row


class _FakeSession:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict | None]] = []

    async def execute(self, statement, params=None) -> _MappingResult:
        self.calls.append((str(statement), params))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return _MappingResult(item)


class _PgError(Exception):
    def __init__(self, sqlstate: str, constraint_name: str | None = None) -> None:
        super().__init__("driver error with secret detail")
        self.sqlstate = sqlstate
        self.constraint_name = constraint_name


class _BarePgError(Exception):
    """Driver error that exposes no constraint name attribute at all."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__("driver error with secret detail")
        self.sqlstate = sqlstate


class _OrgScope:
    def __init__(self, session: _FakeSession) -> None:
        self.session = session
        self.calls: list[str] = []

    def __call__(self, org_id: str):
        self.calls.append(org_id)
        return self._cm()

    @asynccontextmanager
    async def _cm(self):
        yield self.session


class _ProbeScope:
    def __init__(self, session: _FakeSession) -> None:
        self.session = session
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self._cm()

    @asynccontextmanager
    async def _cm(self):
        yield self.session


class _LedgerSpy:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[object, object, FinalizeSpec]] = []

    async def finalize_in_transaction(self, session, claim, spec: FinalizeSpec) -> None:
        self.calls.append((session, claim, spec))
        if self.error is not None:
            raise self.error


class _Claim:
    org_id = uuid4()
    agent_id = uuid4()


def _record() -> EnqueueRecord:
    return EnqueueRecord(
        task_id=uuid4(),
        org_id=uuid4(),
        agent_id=uuid4(),
        session_id=uuid4(),
        dedupe_key="idem-key",
        request_hash="a" * 64,
        payload={"org_id": "x"},
    )


def _outbox(org_scope: _OrgScope | None = None, probe_scope: _ProbeScope | None = None):
    return PostgresEnqueueOutbox(
        None,  # type: ignore[arg-type] - scopes are injected in these tests
        session_scope=org_scope,
        app_probe_scope=probe_scope,
    )


def _integrity(error: Exception) -> IntegrityError:
    return IntegrityError("INSERT", {}, error)


def test_encode_compact_json_is_compact_and_keeps_unicode() -> None:
    assert encode_compact_json({"b": 1, "a": "é"}) == '{"b":1,"a":"é"}'.encode()


def test_enqueue_response_body_is_exact() -> None:
    task_id = UUID("22222222-2222-2222-2222-222222222222")
    assert enqueue_response_body(task_id) == b'{"task_id":"22222222-2222-2222-2222-222222222222"}'


def test_encode_outbox_payload_compact_and_bounded() -> None:
    assert encode_outbox_payload({"a": [1, 2], "u": "é"}) == '{"a":[1,2],"u":"é"}'
    # {"a": "..."} is 9 bytes longer than {"a":"..."} with spaced separators.
    at_jsonb_limit = {"a": "b" * (MAX_OUTBOX_PAYLOAD_BYTES - 9)}
    assert (
        len(encode_outbox_payload(at_jsonb_limit).encode("utf-8"))
        == MAX_OUTBOX_PAYLOAD_BYTES - 1
    )


def test_encode_outbox_payload_rejects_jsonb_text_over_compact_limit() -> None:
    payload = {"a": "b" * (MAX_OUTBOX_PAYLOAD_BYTES - 8)}
    assert len(encode_compact_json(payload)) == MAX_OUTBOX_PAYLOAD_BYTES
    with pytest.raises(OutboxPayloadTooLarge):
        encode_outbox_payload(payload)


def test_payload_size_guard_counts_utf8_bytes() -> None:
    payload = {"a": "é" * ((MAX_OUTBOX_PAYLOAD_BYTES - 8) // 2 + 1)}
    with pytest.raises(OutboxPayloadTooLarge):
        encode_outbox_payload(payload)


@pytest.mark.asyncio
async def test_lookup_calls_definer_under_org_scope() -> None:
    org_id, agent_id = uuid4(), uuid4()
    task_id = uuid4()
    row = {"task_id": task_id, "status": "pending", "request_hash": "c" * 64}
    session = _FakeSession([row])
    org_scope = _OrgScope(session)
    replay = await _outbox(org_scope).lookup(org_id, agent_id, "idem-key")
    assert replay == OutboxReplay(
        task_id=task_id, status="pending", request_hash="c" * 64
    )
    assert org_scope.calls == [str(org_id)]
    sql, params = session.calls[0]
    assert "ibex_core.worker_enqueue_outbox_lookup" in sql
    assert params == {
        "p_org_id": org_id,
        "p_agent_id": agent_id,
        "p_dedupe_key": "idem-key",
    }


@pytest.mark.asyncio
async def test_lookup_returns_none_when_no_row() -> None:
    session = _FakeSession([None])
    assert await _outbox(_OrgScope(session)).lookup(uuid4(), uuid4(), "k") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        SQLAlchemyError("secret-value"),
        OSError("secret-value"),
    ],
)
async def test_lookup_wraps_driver_errors_sanitized(error: Exception) -> None:
    session = _FakeSession([error])
    with pytest.raises(EnqueueOutboxError) as excinfo:
        await _outbox(_OrgScope(session)).lookup(uuid4(), uuid4(), "k")
    assert type(error).__name__ in str(excinfo.value)
    assert "secret-value" not in str(excinfo.value)


@pytest.mark.asyncio
async def test_commit_atomic_inserts_then_finalizes_on_same_session() -> None:
    record = _record()
    session = _FakeSession([None])
    org_scope = _OrgScope(session)
    ledger = _LedgerSpy()
    claim = object()
    body = await _outbox(org_scope).commit_atomic(
        ledger, claim, record, payload_json='{"org_id":"x"}'
    )
    assert body == enqueue_response_body(record.task_id)
    assert org_scope.calls == [str(record.org_id)]
    sql, params = session.calls[0]
    assert "INSERT INTO ibex_core.worker_enqueue_outbox" in sql
    assert "ON CONFLICT" not in sql.upper()
    assert "RETURNING" not in sql.upper()
    assert params == {
        "task_id": record.task_id,
        "org_id": record.org_id,
        "agent_id": record.agent_id,
        "session_id": record.session_id,
        "dedupe_key": record.dedupe_key,
        "request_hash": record.request_hash,
        "payload": '{"org_id":"x"}',
    }
    assert len(ledger.calls) == 1
    called_session, called_claim, spec = ledger.calls[0]
    assert called_session is session
    assert called_claim is claim
    assert spec.status == ENQUEUE_RESPONSE_STATUS == 202
    assert spec.response == body


@pytest.mark.asyncio
async def test_commit_atomic_maps_unique_violation_to_key_conflict() -> None:
    session = _FakeSession([_integrity(_PgError("23505", _DEDUPE_CONSTRAINT))])
    ledger = _LedgerSpy()
    with pytest.raises(EnqueueKeyConflict):
        await _outbox(_OrgScope(session)).commit_atomic(
            ledger, object(), _record(), payload_json="{}"
        )
    assert ledger.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        pytest.param(_PgError("23505", "worker_enqueue_outbox_pkey"), id="pk-collision"),
        pytest.param(_PgError("23505", None), id="unique-without-constraint-name"),
        pytest.param(_BarePgError("23505"), id="unique-without-constraint-attr"),
        pytest.param(_PgError("23514", "worker_enqueue_outbox_payload_check"), id="check"),
    ],
)
async def test_commit_atomic_maps_other_integrity_errors(error: Exception) -> None:
    session = _FakeSession([_integrity(error)])
    ledger = _LedgerSpy()
    with pytest.raises(EnqueueOutboxError) as excinfo:
        await _outbox(_OrgScope(session)).commit_atomic(
            ledger, object(), _record(), payload_json="{}"
        )
    assert not isinstance(excinfo.value, EnqueueKeyConflict)
    assert "secret-value" not in str(excinfo.value)
    assert ledger.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        SQLAlchemyError("secret-value"),
        OSError("secret-value"),
    ],
)
async def test_commit_atomic_wraps_driver_errors(error: Exception) -> None:
    session = _FakeSession([error])
    ledger = _LedgerSpy()
    with pytest.raises(EnqueueOutboxError) as excinfo:
        await _outbox(_OrgScope(session)).commit_atomic(
            ledger, object(), _record(), payload_json="{}"
        )
    assert type(error).__name__ in str(excinfo.value)
    assert "secret-value" not in str(excinfo.value)
    assert ledger.calls == []


@pytest.mark.asyncio
async def test_commit_atomic_propagates_finalize_failure() -> None:
    session = _FakeSession([None])
    ledger = _LedgerSpy(RuntimeError("finalize failed"))
    with pytest.raises(RuntimeError, match="finalize failed"):
        await _outbox(_OrgScope(session)).commit_atomic(
            ledger, object(), _record(), payload_json="{}"
        )


@pytest.mark.asyncio
async def test_ping_requires_lookup_insert_and_execute() -> None:
    row = {"lookup_exists": True, "can_insert": True, "can_execute": True}
    session = _FakeSession([row])
    probe = _ProbeScope(session)
    await _outbox(probe_scope=probe).ping()
    assert probe.calls == 1
    sql, _ = session.calls[0]
    assert "worker_enqueue_outbox_lookup" in sql
    assert "has_table_privilege" in sql
    assert "has_function_privilege" in sql


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "row",
    [
        {"lookup_exists": False, "can_insert": True, "can_execute": True},
        {"lookup_exists": True, "can_insert": False, "can_execute": True},
        {"lookup_exists": True, "can_insert": True, "can_execute": False},
    ],
)
async def test_ping_fails_when_any_privilege_is_missing(row: dict) -> None:
    session = _FakeSession([row])
    with pytest.raises(EnqueueOutboxError):
        await _outbox(probe_scope=_ProbeScope(session)).ping()


@pytest.mark.asyncio
async def test_ping_wraps_driver_errors_sanitized() -> None:
    session = _FakeSession([OSError("secret-value")])
    with pytest.raises(EnqueueOutboxError) as excinfo:
        await _outbox(probe_scope=_ProbeScope(session)).ping()
    assert "OSError" in str(excinfo.value)
    assert "secret-value" not in str(excinfo.value)
