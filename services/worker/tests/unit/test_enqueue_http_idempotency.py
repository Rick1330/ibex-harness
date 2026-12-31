"""Idempotency and outbox semantics of the worker enqueue HTTP surface."""

from __future__ import annotations

import threading
import time
from uuid import uuid4

import pytest
from _enqueue_http_test_helpers import (
    _client,
    _enqueue_headers,
    _ledger,
    _outbox,
    _post_enqueue,
    _valid_body,
    reset_enqueue_state,
)

from app.enqueue_outbox import OutboxReplay
from app.idempotency_ledger import fingerprint_enqueue


@pytest.fixture(autouse=True)
def _reset_enqueue_state() -> None:
    reset_enqueue_state()


def _capture(calls: list[dict]) -> object:
    def _apply(kwargs: dict, task_id: str | None = None) -> None:
        calls.append({"kwargs": kwargs, "task_id": task_id})

    return _apply


def _key_of(body: dict) -> tuple[str, str, str]:
    return (body["org_id"], body["agent_id"], body["session_id"])


def _seed_replay(body: dict, *, task_id, request_hash: str | None = None) -> None:
    _outbox.rows[_key_of(body)] = OutboxReplay(
        task_id=task_id,
        status="pending",
        request_hash=request_hash or fingerprint_enqueue(body),
    )


def test_enqueue_claim_passes_server_assigned_operation() -> None:
    calls: list[dict] = []
    response = _post_enqueue(_client(apply_async=_capture(calls)), _valid_body())
    assert response.status_code == 202
    assert _ledger.claim_operations == ["worker.extraction.enqueue"]


def test_enqueue_out_of_domain_payload_is_400_without_lookup_or_claim() -> None:
    calls: list[dict] = []
    body = _valid_body(turns=[{"turn_index": 1 << 53, "role": "user", "content": "x"}])
    response = _post_enqueue(_client(apply_async=_capture(calls)), body)
    assert response.status_code == 400
    assert response.json() == {"error": "invalid_payload"}
    assert calls == []
    assert _outbox.lookup_calls == []
    assert _ledger.claim_operations == []


@pytest.mark.parametrize(
    "turns",
    [
        pytest.param(
            [{"turn_index": 0, "role": "user", "content": "bad\x00content"}],
            id="content-nul",
        ),
        pytest.param(
            [{"turn_index": 0, "role": "us\x00er", "content": "hello world xx"}],
            id="role-nul",
        ),
    ],
)
def test_enqueue_rejects_nul_character_without_lookup_or_claim(
    turns: list[dict],
) -> None:
    calls: list[dict] = []
    response = _post_enqueue(_client(apply_async=_capture(calls)), _valid_body(turns=turns))
    assert response.status_code == 400
    assert response.json() == {"error": "invalid_payload"}
    assert calls == []
    assert _outbox.lookup_calls == []
    assert _outbox.commit_calls == []
    assert _ledger.claim_operations == []


def test_enqueue_accepts_non_nul_unicode_payload() -> None:
    calls: list[dict] = []
    content = "héllo 日本語 😀"
    body = _valid_body(
        turns=[{"turn_index": 0, "role": "user", "content": content}]
    )
    response = _post_enqueue(_client(apply_async=_capture(calls)), body)
    assert response.status_code == 202
    assert calls[0]["kwargs"]["turns"][0]["content"] == content


@pytest.mark.parametrize(
    ("target", "attribute", "value", "release_calls"),
    [
        pytest.param(
            "ledger",
            "claim_error",
            RuntimeError("database down"),
            0,
            id="claim-failure",
        ),
        pytest.param(
            "ledger",
            "finalize_error",
            RuntimeError("database write failed"),
            1,
            id="finalize-failure",
        ),
        pytest.param(
            "outbox",
            "commit_conflict",
            True,
            1,
            id="outbox-conflict",
        ),
        pytest.param(
            "outbox",
            "commit_error",
            RuntimeError("connection reset"),
            1,
            id="outbox-commit-error",
        ),
    ],
)
def test_enqueue_write_fault_returns_503_without_dispatch(
    target: str,
    attribute: str,
    value: object,
    release_calls: int,
) -> None:
    calls: list[dict] = []
    double = _ledger if target == "ledger" else _outbox
    default = False if attribute == "commit_conflict" else None
    setattr(double, attribute, value)
    try:
        response = _post_enqueue(_client(apply_async=_capture(calls)), _valid_body())
    finally:
        setattr(double, attribute, default)
    assert response.status_code == 503
    assert response.json() == {"error": "idempotency_unavailable"}
    assert calls == []
    assert _outbox.rows == {}
    assert _ledger.records == {}
    assert _ledger.release_calls == release_calls


def test_enqueue_commit_failure_survives_release_failure() -> None:
    _outbox.commit_error = RuntimeError("connection reset")
    _ledger.release_error = RuntimeError("database release failed")
    try:
        response = _post_enqueue(_client(apply_async=_capture([])), _valid_body())
    finally:
        _ledger.release_error = None
    assert response.status_code == 503
    assert response.json() == {"error": "idempotency_unavailable"}
    assert _ledger.release_calls == 1


def test_enqueue_retry_converges_after_commit_failure() -> None:
    calls: list[dict] = []
    client = _client(apply_async=_capture(calls))
    body = _valid_body()
    headers = _enqueue_headers(body, key="converge-key")
    _outbox.commit_error = RuntimeError("connection reset")
    first = client.post("/internal/extraction/enqueue", headers=headers, json=body)
    _outbox.commit_error = None
    second = client.post("/internal/extraction/enqueue", headers=headers, json=body)
    assert first.status_code == 503
    assert second.status_code == 202
    assert len(_outbox.rows) == 1
    assert calls[0]["task_id"] == second.json()["task_id"]
    assert len(calls) == 1


def test_enqueue_broker_failure_still_returns_202_and_keeps_outbox_row() -> None:
    def boom(_kwargs: dict, task_id: str | None = None) -> None:
        raise RuntimeError("broker down")

    body = _valid_body()
    response = _post_enqueue(_client(apply_async=boom), body)
    assert response.status_code == 202
    assert response.json()["task_id"]
    assert len(_outbox.rows) == 1
    assert _outbox.rows[_key_of(body)].status == "pending"
    assert _ledger.release_calls == 0
    assert next(iter(_ledger.records.values()))[2] == 202


def test_enqueue_replay_after_dispatch_failure_keeps_original_task() -> None:
    calls: list[dict] = []

    def boom(kwargs: dict, task_id: str | None = None) -> None:
        calls.append({"kwargs": kwargs, "task_id": task_id})
        raise RuntimeError("broker down")

    client = _client(apply_async=boom)
    body = _valid_body()
    headers = _enqueue_headers(body, key="after-failure")
    first = client.post("/internal/extraction/enqueue", headers=headers, json=body)
    replay = client.post("/internal/extraction/enqueue", headers=headers, json=body)
    assert first.status_code == replay.status_code == 202
    assert first.json()["task_id"] == replay.json()["task_id"]
    assert replay.content == first.content
    assert len(calls) == 1
    assert len(_outbox.rows) == 1


def test_enqueue_dispatch_busy_still_returns_202(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import enqueue_request as mod

    class _BusySem:
        def acquire(self, blocking: bool = True) -> bool:
            assert blocking is False
            return False

        def release(self) -> None:
            raise AssertionError("release must not run when admit fails")

    monkeypatch.setattr(mod, "_dispatch_sem", _BusySem())
    body = _valid_body()
    resp = _post_enqueue(_client(apply_async=_capture([])), body)
    assert resp.status_code == 202
    assert resp.json()["task_id"]
    assert len(_outbox.rows) == 1
    assert _ledger.release_calls == 0


def test_enqueue_lookup_replay_returns_stored_task_without_claim_or_dispatch() -> None:
    calls: list[dict] = []
    body = _valid_body()
    stored = uuid4()
    _seed_replay(body, task_id=stored)
    response = _post_enqueue(_client(apply_async=_capture(calls)), body)
    assert response.status_code == 202
    assert response.json() == {"task_id": str(stored)}
    assert _ledger.claim_operations == []
    assert _ledger.records == {}
    assert calls == []


def test_enqueue_lookup_conflict_returns_409_without_claim() -> None:
    calls: list[dict] = []
    body = _valid_body()
    _seed_replay(body, task_id=uuid4(), request_hash="b" * 64)
    response = _post_enqueue(_client(apply_async=_capture(calls)), body)
    assert response.status_code == 409
    assert response.json() == {"error": "idempotency_conflict"}
    assert _ledger.claim_operations == []
    assert calls == []


def test_enqueue_lookup_error_returns_503_without_claim() -> None:
    calls: list[dict] = []
    _outbox.lookup_error = RuntimeError("lookup failed")
    response = _post_enqueue(_client(apply_async=_capture(calls)), _valid_body())
    assert response.status_code == 503
    assert response.json() == {"error": "idempotency_unavailable"}
    assert _ledger.claim_operations == []
    assert calls == []


def test_enqueue_conflicts_when_full_payload_changes() -> None:
    calls: list[dict] = []
    client = _client(apply_async=_capture(calls))
    body = _valid_body()
    key = body["session_id"]
    first = client.post(
        "/internal/extraction/enqueue",
        headers=_enqueue_headers(body, key=key),
        json=body,
    )
    changed = dict(body)
    changed["turns"] = [{"turn_index": 0, "role": "user", "content": "different"}]
    second = client.post(
        "/internal/extraction/enqueue",
        headers=_enqueue_headers(changed, key=key),
        json=changed,
    )
    assert first.status_code == 202
    assert second.status_code == 409
    assert second.json() == {"error": "idempotency_conflict"}
    assert len(calls) == 1


def test_enqueue_fingerprint_covers_every_turn_field() -> None:
    body = _valid_body()
    changed = dict(body)
    changed["turns"] = [{"turn_index": 0, "role": "assistant", "content": "hello world xx"}]
    assert fingerprint_enqueue(body) != fingerprint_enqueue(changed)


def test_enqueue_concurrent_requests_share_one_row_and_task_id() -> None:
    calls: list[dict] = []
    lock = threading.Lock()

    def slow_capture(kwargs: dict, task_id: str | None = None) -> None:
        with lock:
            calls.append({"kwargs": kwargs, "task_id": task_id})
        time.sleep(0.15)

    client = _client(apply_async=slow_capture)
    body = _valid_body()
    headers = _enqueue_headers(body, key="concurrent-sess")
    barrier = threading.Barrier(8)
    outcomes: list[tuple[int, str]] = []
    out_lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        resp = client.post("/internal/extraction/enqueue", headers=headers, json=body)
        with out_lock:
            outcomes.append((resp.status_code, resp.json().get("task_id", "")))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=5)
        assert not th.is_alive()
    accepted = {task_id for status, task_id in outcomes if status == 202}
    assert all(status in {202, 409} for status, _ in outcomes)
    assert len(accepted) == 1
    assert len(calls) == 1
    assert len(_outbox.rows) == 1
    assert len(_outbox.commit_calls) == 1


@pytest.mark.parametrize("key_mode", ["explicit", "session_id"])
@pytest.mark.parametrize("delay", [0.0, 0.05], ids=["immediate", "delayed"])
def test_enqueue_idempotent_replay_returns_original_task(
    key_mode: str, delay: float
) -> None:
    calls: list[dict] = []
    client = _client(apply_async=_capture(calls))
    body = _valid_body()
    key = body["session_id"] if key_mode == "session_id" else "explicit-key"
    headers = _enqueue_headers(body, key=key)
    first = client.post("/internal/extraction/enqueue", headers=headers, json=body)
    if delay:
        time.sleep(delay)
    replay = client.post("/internal/extraction/enqueue", headers=headers, json=body)
    assert first.status_code == replay.status_code == 202
    assert first.json()["task_id"] == replay.json()["task_id"]
    assert replay.content == first.content
    assert len(calls) == 1
