"""Unit tests for the claim-lease heartbeat on the worker enqueue surface."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from _enqueue_http_test_helpers import _valid_body
from ibex_idempotency import ClaimOutcome, ClaimToken, FinalizeSpec

from app import enqueue_request
from app.enqueue_http import _parse_enqueue_body
from app.enqueue_outbox import EnqueueRecord, enqueue_response_body
from app.enqueue_request import (
    DispatchBusyError,
    _admit_and_dispatch,
    _Claim,
    _claim_or_response,
    _EnqueueAdmission,
    _start_heartbeat,
)

_SENTINEL_SESSION = object()
_REQUEST_HASH = "a" * 64


class _RecordingLedger:
    """Ledger double recording claim/heartbeat/release/finalize ordering."""

    def __init__(
        self,
        outcome: ClaimOutcome,
        *,
        interval: float = 0.01,
        blocking: bool = False,
        heartbeat_results: list[object] | None = None,
    ) -> None:
        self.outcome = outcome
        self.events: list[str] = []
        self.heartbeat_interval_seconds = interval
        self.blocking = blocking
        self.heartbeat_results = heartbeat_results
        self.heartbeat_calls = 0
        self.release_calls = 0
        self.finalize_calls = 0
        self.started = asyncio.Event()

    async def claim(self, request):
        assert request.operation == "worker.extraction.enqueue"
        self.events.append("claim")
        return self.outcome

    async def heartbeat(self, claim: ClaimToken) -> bool:
        del claim
        self.heartbeat_calls += 1
        self.events.append("heartbeat")
        if self.blocking:
            await self._block_until_cancelled()
        return self._next_result()

    async def _block_until_cancelled(self) -> None:
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.events.append("heartbeat-cleanup")
            raise

    def _next_result(self) -> bool:
        if self.heartbeat_results is None:
            return True
        index = min(self.heartbeat_calls - 1, len(self.heartbeat_results) - 1)
        result = self.heartbeat_results[index]
        if isinstance(result, BaseException):
            raise result
        return bool(result)

    async def finalize_in_transaction(self, session, claim, spec: FinalizeSpec) -> None:
        assert session is _SENTINEL_SESSION
        assert claim is not None
        assert spec.status == 202
        self.finalize_calls += 1
        self.events.append("finalize")

    async def release(self, claim) -> None:
        del claim
        self.release_calls += 1
        self.events.append("release")


class _RecordingOutbox:
    """Outbox double whose commit step records the atomic finalize."""

    def __init__(self, ledger: _RecordingLedger) -> None:
        self.ledger = ledger

    async def commit_atomic(self, ledger, claim, record, *, payload_json: str) -> bytes:
        del payload_json
        assert ledger is self.ledger
        self.ledger.events.append("commit")
        body = enqueue_response_body(record.task_id)
        await ledger.finalize_in_transaction(
            _SENTINEL_SESSION,
            claim,
            FinalizeSpec(status=202, response=body),
        )
        return body


def _enqueue_request():
    body = _valid_body()
    kwargs = _parse_enqueue_body(body)
    claim = _Claim(
        org_id=kwargs["org_id"],
        agent_id=kwargs["agent_id"],
        session_id=kwargs["session_id"],
        jti="jti-test",
        expires_at=0,
    )
    return kwargs, claim


def _owned_outcome(claim: _Claim, key: str = "idem-key") -> ClaimOutcome:
    token = ClaimToken(
        uuid4(),
        UUID(claim.org_id),
        UUID(claim.agent_id),
        key,
        _REQUEST_HASH,
        version=1,
    )
    return ClaimOutcome(kind="owned", claim=token)


@dataclass(frozen=True, slots=True)
class _AdmissionInputs:
    ledger: _RecordingLedger
    kwargs: dict
    claim: _Claim
    outcome: ClaimOutcome
    heartbeat: object


def _admission(inputs: _AdmissionInputs) -> _EnqueueAdmission:
    record = EnqueueRecord(
        task_id=uuid4(),
        org_id=UUID(inputs.claim.org_id),
        agent_id=UUID(inputs.claim.agent_id),
        session_id=UUID(inputs.claim.session_id),
        dedupe_key="idem-key",
        request_hash=_REQUEST_HASH,
        payload=inputs.kwargs,
    )
    return _EnqueueAdmission(
        request=None,
        ledger=inputs.ledger,
        outbox=_RecordingOutbox(inputs.ledger),
        kwargs=inputs.kwargs,
        record=record,
        outcome=inputs.outcome,
        heartbeat=inputs.heartbeat,
    )


async def _wait_for_heartbeat(ledger: _RecordingLedger) -> None:
    for _ in range(200):
        if ledger.heartbeat_calls >= 1:
            return
        await asyncio.sleep(0.005)
    raise AssertionError("heartbeat was not called")


def _pending_heartbeat_tasks() -> list[asyncio.Task]:
    return [
        task
        for task in asyncio.all_tasks()
        if task is not asyncio.current_task()
        and not task.done()
        and task.get_name() == "ibex-idempotency-lease-heartbeat"
    ]


@dataclass(frozen=True)
class _HeartbeatCase:
    case_id: str
    interval: float
    blocking: bool
    dispatch_error: BaseException | None
    heartbeat_results: list[object] | None
    pre_commit: str
    post_dispatch_delay: float
    expected_events: list[str]
    expected_heartbeat_calls: int


_HEARTBEAT_CASES = [
    _HeartbeatCase(
        case_id="owned-heartbeat-before-commit",
        interval=0.01,
        blocking=True,
        dispatch_error=None,
        heartbeat_results=None,
        pre_commit="started",
        post_dispatch_delay=0.0,
        expected_events=[
            "claim",
            "heartbeat",
            "heartbeat-cleanup",
            "commit",
            "finalize",
            "dispatch",
        ],
        expected_heartbeat_calls=1,
    ),
    _HeartbeatCase(
        case_id="fast-path-no-beat",
        interval=60.0,
        blocking=False,
        dispatch_error=None,
        heartbeat_results=None,
        pre_commit="none",
        post_dispatch_delay=0.0,
        expected_events=["claim", "commit", "finalize", "dispatch"],
        expected_heartbeat_calls=0,
    ),
    _HeartbeatCase(
        case_id="lost-claim-stops-loop",
        interval=0.01,
        blocking=False,
        dispatch_error=None,
        heartbeat_results=[False],
        pre_commit="first_beat",
        post_dispatch_delay=0.03,
        expected_events=["claim", "heartbeat", "commit", "finalize", "dispatch"],
        expected_heartbeat_calls=1,
    ),
    _HeartbeatCase(
        case_id="dispatch-failure-still-202",
        interval=60.0,
        blocking=False,
        dispatch_error=RuntimeError("broker down"),
        heartbeat_results=None,
        pre_commit="none",
        post_dispatch_delay=0.0,
        expected_events=["claim", "commit", "finalize", "dispatch"],
        expected_heartbeat_calls=0,
    ),
    _HeartbeatCase(
        case_id="dispatch-busy-still-202",
        interval=60.0,
        blocking=False,
        dispatch_error=DispatchBusyError("dispatch_busy"),
        heartbeat_results=None,
        pre_commit="none",
        post_dispatch_delay=0.0,
        expected_events=["claim", "commit", "finalize", "dispatch"],
        expected_heartbeat_calls=0,
    ),
]


async def _await_pre_commit(ledger: _RecordingLedger, mode: str) -> None:
    if mode == "started":
        await asyncio.wait_for(ledger.started.wait(), timeout=1.0)
        return
    if mode == "first_beat":
        await _wait_for_heartbeat(ledger)
        await asyncio.sleep(0.05)
        assert ledger.heartbeat_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    _HEARTBEAT_CASES,
    ids=[case.case_id for case in _HEARTBEAT_CASES],
)
async def test_commit_then_dispatch_heartbeat_behaviour(
    monkeypatch: pytest.MonkeyPatch,
    case: _HeartbeatCase,
) -> None:
    kwargs, claim = _enqueue_request()
    ledger = _RecordingLedger(
        _owned_outcome(claim),
        interval=case.interval,
        blocking=case.blocking,
        heartbeat_results=case.heartbeat_results,
    )

    async def _dispatch(request, payload, task_id):
        del request, payload, task_id
        ledger.events.append("dispatch")
        if case.dispatch_error is not None:
            raise case.dispatch_error

    monkeypatch.setattr(enqueue_request, "_dispatch_extract_bounded", _dispatch)
    outcome, heartbeat, response = await _claim_or_response(
        ledger, "idem-key", _REQUEST_HASH, claim
    )
    assert response is None
    assert outcome is not None and outcome.claim is not None
    assert heartbeat is not None
    await _await_pre_commit(ledger, case.pre_commit)

    inputs = _AdmissionInputs(ledger, kwargs, claim, outcome, heartbeat)
    result = await _admit_and_dispatch(_admission(inputs))
    if case.post_dispatch_delay:
        await asyncio.sleep(case.post_dispatch_delay)
    assert result.status_code == 202
    assert ledger.events == case.expected_events
    assert ledger.heartbeat_calls == case.expected_heartbeat_calls
    assert ledger.finalize_calls == 1
    assert ledger.release_calls == 0
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_replay_and_conflict_never_start_a_heartbeat() -> None:
    _, claim = _enqueue_request()
    replay_ledger = _RecordingLedger(
        ClaimOutcome(kind="replay", status=202, response=b'{"task_id":"cached"}'),
        interval=0.01,
    )
    outcome, heartbeat, response = await _claim_or_response(
        replay_ledger, "idem-key", _REQUEST_HASH, claim
    )
    assert outcome is None
    assert heartbeat is None
    assert response is not None
    assert response.status_code == 202
    assert replay_ledger.heartbeat_calls == 0

    conflict_ledger = _RecordingLedger(ClaimOutcome(kind="conflict"), interval=0.01)
    outcome, heartbeat, response = await _claim_or_response(
        conflict_ledger, "idem-key", _REQUEST_HASH, claim
    )
    assert outcome is None
    assert heartbeat is None
    assert response is not None
    assert response.status_code == 409
    assert conflict_ledger.heartbeat_calls == 0
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("claim_outcome", "expected_status", "expected_body"),
    [
        pytest.param(
            ClaimOutcome(kind="terminal_failed"),
            409,
            b'{"error":"idempotency_terminal_failure"}',
            id="terminal-failed",
        ),
        pytest.param(
            ClaimOutcome(kind="owned", claim=None),
            503,
            b'{"error":"idempotency_unavailable"}',
            id="owned-without-claim",
        ),
    ],
)
async def test_claim_rejection_without_heartbeat(
    claim_outcome: ClaimOutcome,
    expected_status: int,
    expected_body: bytes,
) -> None:
    _, claim = _enqueue_request()
    ledger = _RecordingLedger(claim_outcome, interval=0.01)
    outcome, heartbeat, response = await _claim_or_response(
        ledger, "idem-key", _REQUEST_HASH, claim
    )
    assert outcome is None
    assert heartbeat is None
    assert response is not None
    assert response.status_code == expected_status
    assert response.body == expected_body
    assert ledger.heartbeat_calls == 0
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_stop_heartbeat_none_is_noop() -> None:
    await enqueue_request._stop_heartbeat(None)


@pytest.mark.asyncio
async def test_cancellation_during_dispatch_propagates_after_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kwargs, claim = _enqueue_request()
    ledger = _RecordingLedger(
        _owned_outcome(claim, key="secret-enqueue-key"),
        interval=0.01,
        blocking=True,
    )
    dispatch_started = asyncio.Event()

    async def _dispatch(request, payload, task_id):
        del request, payload, task_id
        ledger.events.append("dispatch")
        dispatch_started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(enqueue_request, "_dispatch_extract_bounded", _dispatch)
    outcome, heartbeat, response = await _claim_or_response(
        ledger, "secret-enqueue-key", _REQUEST_HASH, claim
    )
    assert response is None
    assert outcome is not None and outcome.claim is not None
    assert heartbeat is not None
    await asyncio.wait_for(ledger.started.wait(), timeout=1.0)

    inputs = _AdmissionInputs(ledger, kwargs, claim, outcome, heartbeat)
    task = asyncio.create_task(_admit_and_dispatch(_admission(inputs)))
    await asyncio.wait_for(dispatch_started.wait(), timeout=1.0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert ledger.events == [
        "claim",
        "heartbeat",
        "heartbeat-cleanup",
        "commit",
        "finalize",
        "dispatch",
    ]
    assert ledger.release_calls == 0
    assert ledger.finalize_calls == 1
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_heartbeat_error_callback_logs_sanitized_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, claim = _enqueue_request()
    ledger = _RecordingLedger(
        _owned_outcome(claim, key="secret-enqueue-key"),
        interval=0.01,
        heartbeat_results=[RuntimeError("down")],
    )
    token = _owned_outcome(claim, key="secret-enqueue-key").claim
    assert token is not None

    with caplog.at_level("WARNING"):
        heartbeat = await _start_heartbeat(ledger, token, claim)
        assert heartbeat is not None
        await _wait_for_heartbeat(ledger)
        await heartbeat.stop()

    assert "worker_enqueue_heartbeat_failed" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "secret-enqueue-key" not in caplog.text
    assert "a" * 64 not in caplog.text
    assert _pending_heartbeat_tasks() == []
