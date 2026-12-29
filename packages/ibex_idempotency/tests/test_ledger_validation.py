"""Validation and in-transaction prepare tests for the shared idempotency ledger."""

from __future__ import annotations

from typing import NamedTuple
from uuid import UUID, uuid4

import pytest
from test_ledger_unit import (
    _DRIVER_ERRORS,
    _HASH,
    _FakeSession,
    _ledger,
    _Result,
    _Row,
    _row,
)

from ibex_idempotency import (
    KIND_OWNED,
    ClaimPrincipal,
    ClaimRequest,
    ClaimToken,
    FinalizeSpec,
    LedgerConflictError,
    LedgerError,
    LedgerValidationError,
    PostgresIdempotencyLedger,
)

_NIL_UUID = UUID(int=0)
_LONG_KEY = "k" * 257

_INVALID_CLAIM_INPUTS = [
    pytest.param(_NIL_UUID, uuid4(), "k", _HASH, id="nil-org"),
    pytest.param(uuid4(), _NIL_UUID, "k", _HASH, id="nil-agent"),
    pytest.param(uuid4(), uuid4(), "", _HASH, id="empty-key"),
    pytest.param(uuid4(), uuid4(), "   ", _HASH, id="whitespace-key"),
    pytest.param(uuid4(), uuid4(), "k", "", id="empty-hash"),
    pytest.param(uuid4(), uuid4(), "k", " \t ", id="whitespace-hash"),
    pytest.param(uuid4(), uuid4(), _LONG_KEY, _HASH, id="key-over-256"),
]

_INVALID_TOKENS = [
    pytest.param(
        ClaimToken(_NIL_UUID, uuid4(), uuid4(), "k", _HASH, 1), id="nil-claim-id"
    ),
    pytest.param(
        ClaimToken(uuid4(), _NIL_UUID, uuid4(), "k", _HASH, 1), id="nil-org"
    ),
    pytest.param(
        ClaimToken(uuid4(), uuid4(), _NIL_UUID, "k", _HASH, 1), id="nil-agent"
    ),
    pytest.param(ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, 0), id="zero-version"),
    pytest.param(
        ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, -1), id="negative-version"
    ),
    pytest.param(ClaimToken(uuid4(), uuid4(), uuid4(), "", _HASH, 1), id="empty-key"),
    pytest.param(ClaimToken(uuid4(), uuid4(), uuid4(), "   ", _HASH, 1), id="whitespace-key"),
    pytest.param(ClaimToken(uuid4(), uuid4(), uuid4(), "k", "", 1), id="empty-hash"),
    pytest.param(
        ClaimToken(uuid4(), uuid4(), uuid4(), "k", " \t ", 1), id="whitespace-hash"
    ),
    pytest.param(
        ClaimToken(uuid4(), uuid4(), uuid4(), _LONG_KEY, _HASH, 1), id="key-over-256"
    ),
]


@pytest.mark.asyncio
async def test_finalize_in_transaction_prepare_stores_prepared_bytes() -> None:
    session = _FakeSession([_Result(_row("finalized", _HASH), rowcount=1)])

    def _forbidden_scope(_org_id: str):
        raise AssertionError("finalize_in_transaction must not open a session scope")

    ledger = PostgresIdempotencyLedger(  # type: ignore[arg-type]
        object(), session_scope=_forbidden_scope
    )
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "key", _HASH, version=3)

    async def prepare(target: _FakeSession) -> bytes:
        assert target is session, "prepare must run on the supplied session"
        return b'{"prepared":true}'

    await ledger.finalize_in_transaction(
        session,
        claim,
        FinalizeSpec(status=201, response=b"ignored", prepare=prepare),
    )
    assert len(session.calls) == 1
    assert session.calls[0][1]["response"] == b'{"prepared":true}'
    assert not hasattr(session, "commit")


class _PrepareFailed(Exception):
    pass


class _PrepareCase(NamedTuple):
    error: BaseException | None
    rowcount: int
    expected: type[BaseException]
    match: str | None = None
    prepared: bytes | None = None


_PREPARE_CASES = [
    *(
        pytest.param(
            _PrepareCase(error=error, rowcount=1, expected=LedgerError),
            id=f"driver-{index}",
        )
        for index, error in enumerate(_DRIVER_ERRORS)
    ),
    pytest.param(
        _PrepareCase(
            error=_PrepareFailed("bug in prepare"),
            rowcount=1,
            expected=_PrepareFailed,
            match="bug in prepare",
        ),
        id="non-driver",
    ),
    pytest.param(
        _PrepareCase(
            error=None,
            rowcount=0,
            expected=LedgerConflictError,
            prepared=b'{"prepared":true}',
        ),
        id="not-owned",
    ),
]


@pytest.mark.parametrize("case", _PREPARE_CASES)
@pytest.mark.asyncio
async def test_finalize_in_transaction_prepare_failure_modes(case: _PrepareCase) -> None:
    session = _FakeSession([_Result(_Row(), rowcount=case.rowcount)])
    claim = ClaimToken(uuid4(), uuid4(), uuid4(), "k", _HASH, version=1)

    async def prepare(target) -> bytes:  # type: ignore[no-untyped-def]
        del target
        if case.error is not None:
            raise case.error
        assert case.prepared is not None
        return case.prepared

    ledger = _ledger(_FakeSession([]))
    with pytest.raises(case.expected) as caught:
        await ledger.finalize_in_transaction(
            session,
            claim,
            FinalizeSpec(status=200, response=b"{}", prepare=prepare),
        )
    if case.match is not None:
        assert case.match in str(caught.value)
    if case.expected is LedgerConflictError:
        assert session.calls[0][1]["response"] == b'{"prepared":true}'
    else:
        assert session.calls == []


@pytest.mark.parametrize(
    ("org_id", "agent_id", "key", "request_hash"),
    _INVALID_CLAIM_INPUTS,
)
@pytest.mark.asyncio
async def test_claim_rejects_invalid_inputs_before_session(
    org_id: UUID, agent_id: UUID, key: str, request_hash: str
) -> None:
    session = _FakeSession([])
    with pytest.raises(LedgerValidationError):
        await _ledger(session).claim(
            ClaimRequest(
                principal=ClaimPrincipal(org_id=org_id, agent_id=agent_id),
                key=key,
                request_hash=request_hash,
            )
        )
    assert session.calls == []


@pytest.mark.asyncio
async def test_claim_accepts_256_multibyte_rune_key() -> None:
    key = "é" * 256
    session = _FakeSession([_Result(_row("claimed", _HASH))])
    outcome = await _ledger(session).claim(
        ClaimRequest(
            principal=ClaimPrincipal(org_id=uuid4(), agent_id=uuid4()),
            key=key,
            request_hash=_HASH,
        )
    )
    assert outcome.kind == KIND_OWNED
    assert outcome.claim is not None
    assert outcome.claim.key == key
    assert session.calls[0][1]["key"] == key


@pytest.mark.asyncio
async def test_claim_trims_key_and_request_hash() -> None:
    session = _FakeSession([_Result(_row("claimed", _HASH))])
    outcome = await _ledger(session).claim(
        ClaimRequest(
            principal=ClaimPrincipal(org_id=uuid4(), agent_id=uuid4()),
            key="  padded-key  ",
            request_hash=f"  {_HASH}  ",
        )
    )
    assert outcome.kind == KIND_OWNED
    assert outcome.claim is not None
    assert outcome.claim.key == "padded-key"
    assert outcome.claim.request_hash == _HASH
    assert session.calls[0][1]["key"] == "padded-key"
    assert session.calls[0][1]["request_hash"] == _HASH


@pytest.mark.parametrize("claim", _INVALID_TOKENS)
@pytest.mark.asyncio
async def test_claim_mutations_reject_invalid_tokens_before_session(
    claim: ClaimToken,
) -> None:
    session = _FakeSession([_Result(_Row(), rowcount=1)])

    def _forbidden_scope(_org_id: str):
        raise AssertionError("invalid claim must be rejected before opening a session")

    ledger = PostgresIdempotencyLedger(  # type: ignore[arg-type]
        object(), session_scope=_forbidden_scope
    )
    with pytest.raises(LedgerValidationError):
        await ledger.finalize(claim, status=200, response=b"{}")
    with pytest.raises(LedgerValidationError):
        await ledger.release(claim)
    with pytest.raises(LedgerValidationError):
        await ledger.heartbeat(claim)
    with pytest.raises(LedgerValidationError):
        await ledger.finalize_in_transaction(
            session, claim, FinalizeSpec(status=200, response=b"{}")
        )
    assert session.calls == []


@pytest.mark.asyncio
async def test_finalize_validates_token_before_prepare() -> None:
    session = _FakeSession([_Result(_Row(), rowcount=1)])
    claim = ClaimToken(_NIL_UUID, uuid4(), uuid4(), "k", _HASH, version=1)

    async def prepare(target) -> bytes:  # type: ignore[no-untyped-def]
        del target
        raise AssertionError("prepare must not run for an invalid token")

    ledger = _ledger(session)
    with pytest.raises(LedgerValidationError):
        await ledger.finalize(claim, status=200, response=b"{}", prepare=prepare)
    with pytest.raises(LedgerValidationError):
        await ledger.finalize_in_transaction(
            session,
            claim,
            FinalizeSpec(status=200, response=b"{}", prepare=prepare),
        )
    assert session.calls == []


@pytest.mark.asyncio
async def test_inspect_org_rejects_nil_org_before_session() -> None:
    session = _FakeSession([])
    with pytest.raises(LedgerValidationError):
        await _ledger(session).inspect_org(_NIL_UUID)
    assert session.calls == []
