"""Unit tests for ADR-0104 idempotency reconciliation worker core and task."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app import idempotency_reconcile as mod
from app.idempotency_reconcile import (
    DEFAULT_RECONCILE_HOOKS,
    OUTCOME_LABELS,
    RECONCILE_BACKOFF_BASE_SECONDS,
    RECONCILE_BACKOFF_CAP_SECONDS,
    RECONCILE_BATCH_LIMIT,
    RECONCILE_LEASE_SECONDS,
    RECONCILE_MAX_ATTEMPTS,
    RECONCILE_OUTCOME_COUNTER,
    RECONCILE_TASK_SOFT_TIME_LIMIT_SECONDS,
    ReconcileCandidate,
    ReconcileConfig,
    ReconcileDecision,
    retry_delay,
    run_reconcile_batch,
    zero_counts,
)
from app.tasks import idempotency_reconcile as task_module

_NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


def _metric(label: str) -> float:
    return float(RECONCILE_OUTCOME_COUNTER.labels(outcome=label)._value.get())
_SECRET_KEY = "secret-dedupe-key-do-not-log"
_SECRET_HASH = "a" * 64
_SECRET_CONTENT = "secret-response-content-do-not-log"


class _Result:
    def __init__(
        self, *, rows: list[dict[str, Any]] | None = None, scalar: object = False
    ) -> None:
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self) -> _Result:
        return self

    def all(self) -> list[dict[str, Any]]:
        return self._rows

    def scalar_one(self) -> object:
        return self._scalar


class _Session:
    def __init__(self, *results: _Result) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, Any]] = []

    async def execute(self, statement: object, params: object = None) -> _Result:
        self.calls.append((str(statement), params))
        if self.results:
            return self.results.pop(0)
        return _Result()


def _row(**overrides: object) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": str(uuid4()),
        "organization_id": str(uuid4()),
        "agent_id": str(uuid4()),
        "dedupe_key": _SECRET_KEY,
        "request_hash": _SECRET_HASH,
        "operation_scope": "memory.create",
        "version": 1,
        "reconcile_attempts": 1,
    }
    row.update(overrides)
    return row


def _install_sessions(monkeypatch: pytest.MonkeyPatch, sessions: list[_Session]) -> None:
    @asynccontextmanager
    async def _scope(_factory: object):
        yield sessions.pop(0)

    monkeypatch.setattr(mod, "session_as_idempotency_reconcile", _scope)


def _action_sessions(scalars: list[object]) -> list[_Session]:
    return [_Session(_Result(scalar=value)) for value in scalars]


@dataclass(slots=True)
class _RunSpec:
    rows: list[dict[str, Any]]
    actions: list[object]
    hooks: dict[str, Any]
    options: dict[str, Any] = field(default_factory=dict)


async def _run(monkeypatch: pytest.MonkeyPatch, spec: _RunSpec):
    claim_session = _Session(_Result(rows=spec.rows))
    action_sessions = _action_sessions(spec.actions)
    sessions = [claim_session, *action_sessions]
    _install_sessions(monkeypatch, sessions)
    config = ReconcileConfig(hooks=spec.hooks, **spec.options)
    report = await run_reconcile_batch(object(), config)  # type: ignore[arg-type]
    return report, claim_session, action_sessions


def _release_hook(_candidate: ReconcileCandidate) -> ReconcileDecision:
    return ReconcileDecision.release()


# ---------------------------------------------------------------------------
# Constants, decisions, retry delay, registry
# ---------------------------------------------------------------------------


def test_constants_match_the_recorded_policy() -> None:
    assert RECONCILE_BATCH_LIMIT == 10
    assert RECONCILE_LEASE_SECONDS == 60.0
    assert RECONCILE_MAX_ATTEMPTS == 5
    assert RECONCILE_TASK_SOFT_TIME_LIMIT_SECONDS == 120
    assert RECONCILE_BACKOFF_BASE_SECONDS == 30.0
    assert RECONCILE_BACKOFF_CAP_SECONDS == 3600.0
    assert tuple(OUTCOME_LABELS) == (
        "claimed",
        "released",
        "held",
        "retried",
        "terminal",
        "finalized",
        "stale",
        "error",
        "skipped",
    )
    assert RECONCILE_OUTCOME_COUNTER._labelnames == ("outcome",)


def test_default_hooks_only_cover_atomic_registered_operations() -> None:
    assert set(DEFAULT_RECONCILE_HOOKS) == {
        "memory.create",
        "management.agent.mutation",
        "worker.extraction.enqueue",
    }
    for excluded in ("chat.completion", "session.terminate"):
        assert excluded not in DEFAULT_RECONCILE_HOOKS


def test_default_enqueue_hook_releases_candidate() -> None:
    hook = DEFAULT_RECONCILE_HOOKS["worker.extraction.enqueue"]
    candidate = ReconcileCandidate.from_row(
        _row(operation_scope="worker.extraction.enqueue")
    )
    assert hook(candidate) == ReconcileDecision(kind="release")


@pytest.mark.asyncio
async def test_default_registry_releases_enqueue_candidate_without_outbox_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [_row(operation_scope="worker.extraction.enqueue")]
    report, claim_session, action_sessions = await _run(
        monkeypatch, _RunSpec(rows, ["deleted"], None)
    )
    assert report == {**zero_counts(), "claimed": 1, "released": 1}
    statement, params = claim_session.calls[0]
    assert "ibex_core.idempotency_reconcile_claim" in statement
    assert params["operations"] == sorted(DEFAULT_RECONCILE_HOOKS)
    assert len(action_sessions) == 1
    statements = [call[0] for call in action_sessions[0].calls]
    assert len(statements) == 1
    assert "ibex_core.idempotency_reconcile_release" in statements[0]
    assert all("worker_enqueue_outbox" not in sql for sql in statements)


def test_decision_constructors_set_kind_and_fields() -> None:
    release = ReconcileDecision.release()
    retry = ReconcileDecision.retry(next_attempt=_NOW, error="RuntimeError", reason="x")
    terminal = ReconcileDecision.terminal(reason="attempts_exhausted", error="exhausted")
    finalized = ReconcileDecision.finalized(status=201, response=b'{"ok":true}')
    assert release.kind == "release"
    assert (retry.kind, retry.next_attempt, retry.error, retry.reason) == (
        "retry",
        _NOW,
        "RuntimeError",
        "x",
    )
    assert (terminal.kind, terminal.reason, terminal.error) == (
        "terminal",
        "attempts_exhausted",
        "exhausted",
    )
    assert (finalized.kind, finalized.status, finalized.response) == (
        "finalized",
        201,
        b'{"ok":true}',
    )


@pytest.mark.parametrize(
    ("attempts", "jitter", "expected"),
    [
        (0, 0.0, 30.0),
        (1, 0.0, 30.0),
        (2, 0.0, 60.0),
        (7, 0.0, 1920.0),
        (8, 0.0, 3600.0),
        (99, 0.0, 3600.0),
        (1, 1.0, 37.5),
        (99, 1.0, 3600.0),
    ],
)
def test_retry_delay_is_bounded(attempts: int, jitter: float, expected: float) -> None:
    delay = retry_delay(attempts, jitter)
    assert delay == expected
    assert 0 < delay <= RECONCILE_BACKOFF_CAP_SECONDS


# ---------------------------------------------------------------------------
# Batch behavior
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_empty_hooks_skip_without_a_database_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_scope(_factory: object) -> object:
        raise AssertionError("no session must be opened when hooks are empty")

    monkeypatch.setattr(mod, "session_as_idempotency_reconcile", _fail_scope)
    report = await run_reconcile_batch(  # type: ignore[arg-type]
        object(), ReconcileConfig(hooks={})
    )
    assert report == {**zero_counts(), "skipped": 1}


@pytest.mark.asyncio
async def test_claim_passes_sorted_operations_and_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hooks = {"memory.create": _release_hook, "management.agent.mutation": _release_hook}
    report, claim_session, _ = await _run(
        monkeypatch,
        _RunSpec(
            [],
            [],
            hooks,
            {"limit": 3, "lease_seconds": 12.5, "max_attempts": 4},
        ),
    )
    assert report == zero_counts()
    statement, params = claim_session.calls[0]
    assert "ibex_core.idempotency_reconcile_claim" in statement
    assert "CAST(:operations AS text[])" in statement
    assert params == {
        "operations": ["management.agent.mutation", "memory.create"],
        "limit": 3,
        "lease_seconds": 12.5,
        "max_attempts": 4,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("release_result", "outcome"),
    [
        ("deleted", "released"),
        ("held", "held"),
        ("stale", "stale"),
        ("unexpected", "stale"),
    ],
)
async def test_release_maps_sql_result_to_outcome(
    monkeypatch: pytest.MonkeyPatch, release_result: str, outcome: str
) -> None:
    rows = [_row()]
    report, _, action_sessions = await _run(
        monkeypatch,
        _RunSpec(rows, [release_result], {"memory.create": _release_hook}),
    )
    assert report == {**zero_counts(), "claimed": 1, outcome: 1}
    statement, params = action_sessions[0].calls[0]
    assert "ibex_core.idempotency_reconcile_release" in statement
    assert params == {
        "id": UUID(rows[0]["id"]),
        "org_id": UUID(rows[0]["organization_id"]),
        "version": 1,
    }


@pytest.mark.asyncio
async def test_hook_exception_retries_with_sanitized_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _explode(_candidate: ReconcileCandidate) -> ReconcileDecision:
        raise RuntimeError(f"{_SECRET_KEY} boom {_SECRET_CONTENT}")

    rows = [_row()]
    with caplog.at_level(logging.WARNING, logger=mod.__name__):
        report, _, action_sessions = await _run(
            monkeypatch,
            _RunSpec(
                rows,
                [True],
                {"memory.create": _explode},
                {"now": _NOW, "jitter": 0.0},
            ),
        )
    assert report == {**zero_counts(), "claimed": 1, "retried": 1}
    statement, params = action_sessions[0].calls[0]
    assert "ibex_core.idempotency_reconcile_retry" in statement
    assert params["error"] == "RuntimeError"
    assert params["next_attempt"] == _NOW + timedelta(seconds=30)
    assert _SECRET_KEY not in caplog.text
    assert _SECRET_CONTENT not in caplog.text
    assert _SECRET_HASH not in caplog.text
    assert _SECRET_KEY not in repr(params)


@pytest.mark.asyncio
async def test_attempts_over_max_fails_terminal_without_hook_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[ReconcileCandidate] = []

    def _hook(candidate: ReconcileCandidate) -> ReconcileDecision:
        calls.append(candidate)
        return ReconcileDecision.release()

    rows = [_row(reconcile_attempts=6)]
    report, _, action_sessions = await _run(
        monkeypatch,
        _RunSpec(
            rows,
            [True],
            {"memory.create": _hook},
            {"max_attempts": 5},
        ),
    )
    assert calls == []
    assert report == {**zero_counts(), "claimed": 1, "terminal": 1}
    statement, params = action_sessions[0].calls[0]
    assert "ibex_core.idempotency_reconcile_fail_terminal" in statement
    assert params["reason"] == "attempts_exhausted"
    assert params["error"] == "attempts_exhausted"


@pytest.mark.asyncio
async def test_missing_hook_fails_closed_as_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [_row(operation_scope="chat.completion")]
    report, _, action_sessions = await _run(
        monkeypatch,
        _RunSpec(rows, [True], {"memory.create": _release_hook}),
    )
    assert report == {**zero_counts(), "claimed": 1, "terminal": 1}
    statement, params = action_sessions[0].calls[0]
    assert "ibex_core.idempotency_reconcile_fail_terminal" in statement
    assert params["reason"] == "no_hook"
    assert params["error"] == "no_hook"


@pytest.mark.asyncio
async def test_retry_decision_clamps_backoff_and_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _hook(_candidate: ReconcileCandidate) -> ReconcileDecision:
        return ReconcileDecision.retry(error="e" * 400)

    rows = [_row(reconcile_attempts=99)]
    report, _, action_sessions = await _run(
        monkeypatch,
        _RunSpec(
            rows,
            [True],
            {"memory.create": _hook},
            {"max_attempts": 100, "now": _NOW, "jitter": lambda: 1.0},
        ),
    )
    assert report == {**zero_counts(), "claimed": 1, "retried": 1}
    _, params = action_sessions[0].calls[0]
    assert params["next_attempt"] == _NOW + timedelta(seconds=3600)
    assert len(params["error"]) == 256


@pytest.mark.asyncio
@pytest.mark.parametrize(("applied", "outcome"), [(True, "finalized"), (False, "stale")])
async def test_finalized_decision_applies_fence(
    monkeypatch: pytest.MonkeyPatch, applied: bool, outcome: str
) -> None:
    def _hook(_candidate: ReconcileCandidate) -> ReconcileDecision:
        return ReconcileDecision.finalized(status=201, response=b'{"ok":true}')

    rows = [_row()]
    report, _, action_sessions = await _run(
        monkeypatch,
        _RunSpec(rows, [applied], {"memory.create": _hook}),
    )
    assert report == {**zero_counts(), "claimed": 1, outcome: 1}
    statement, params = action_sessions[0].calls[0]
    assert "ibex_core.idempotency_reconcile_finalize" in statement
    assert params["status"] == 201
    assert params["response"] == b'{"ok":true}'


@pytest.mark.asyncio
async def test_async_hook_supported_and_logs_are_sanitized(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def _async_release(_candidate: ReconcileCandidate) -> ReconcileDecision:
        await asyncio.sleep(0)
        return ReconcileDecision.release()

    rows = [_row()]
    with caplog.at_level(logging.INFO, logger=mod.__name__):
        report, _, _ = await _run(
            monkeypatch,
            _RunSpec(rows, ["deleted"], {"memory.create": _async_release}),
        )
    assert report == {**zero_counts(), "claimed": 1, "released": 1}
    for secret in (_SECRET_KEY, _SECRET_HASH, _SECRET_CONTENT):
        assert secret not in caplog.text


@pytest.mark.asyncio
async def test_per_row_sql_failure_counts_error_and_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ExplodingSession(_Session):
        async def execute(self, statement: object, params: object = None) -> _Result:
            del statement, params
            raise RuntimeError(f"db failed {_SECRET_KEY}")

    sessions = [_Session(_Result(rows=[_row(), _row()])), _ExplodingSession(), _Session(_Result(scalar="deleted"))]
    _install_sessions(monkeypatch, sessions)
    report = await run_reconcile_batch(  # type: ignore[arg-type]
        object(), ReconcileConfig(hooks={"memory.create": _release_hook})
    )
    assert report == {**zero_counts(), "claimed": 2, "error": 1, "released": 1}


@pytest.mark.asyncio
async def test_metrics_count_outcomes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = {
        label: _metric(label) for label in ("claimed", "released", "terminal")
    }
    report, _, _ = await _run(
        monkeypatch,
        _RunSpec(
            [_row(), _row(operation_scope="unknown")],
            ["deleted", True],
            {"memory.create": _release_hook},
        ),
    )
    assert report["claimed"] == 2
    assert _metric("claimed") - before["claimed"] == 2
    assert _metric("released") - before["released"] == 1
    assert _metric("terminal") - before["terminal"] == 1


# ---------------------------------------------------------------------------
# Celery task
# ---------------------------------------------------------------------------


def _task_settings(database_url: str | None) -> SimpleNamespace:
    return SimpleNamespace(database_url=database_url)


def test_task_skips_without_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        task_module, "get_settings", lambda: _task_settings(None)
    )
    result = task_module.reconcile_idempotency()
    assert result == {"status": "skipped", "reason": "missing_dsn"}


def test_task_runs_batch_and_disposes_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = MagicMock()
    engine.dispose = AsyncMock()
    counts = {**zero_counts(), "claimed": 2, "released": 2}
    run = AsyncMock(return_value=counts)
    with (
        patch.object(task_module, "get_settings", return_value=_task_settings("postgresql+asyncpg://u@h/db")),
        patch.object(task_module, "create_engine", return_value=engine),
        patch.object(task_module, "create_session_factory", return_value="factory"),
        patch.object(task_module, "run_reconcile_batch", run),
    ):
        result = task_module.reconcile_idempotency()
    assert result == {"status": "ok", **counts}
    engine.dispose.assert_awaited_once()
    run.assert_awaited_once_with("factory")


def test_task_reports_degraded_and_sanitizes_db_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    engine = MagicMock()
    engine.dispose = AsyncMock()
    run = AsyncMock(side_effect=RuntimeError(f"connection failed {_SECRET_KEY}"))
    with (
        patch.object(task_module, "get_settings", return_value=_task_settings("postgresql+asyncpg://u@h/db")),
        patch.object(task_module, "create_engine", return_value=engine),
        patch.object(task_module, "create_session_factory", return_value="factory"),
        patch.object(task_module, "run_reconcile_batch", run),
        caplog.at_level(logging.WARNING, logger=task_module.__name__),
    ):
        result = task_module.reconcile_idempotency()
    assert result == {
        "status": "degraded",
        "reason": "reconcile_failed",
        "error": "RuntimeError",
        **zero_counts(),
    }
    assert _SECRET_KEY not in json.dumps(result)
    assert _SECRET_KEY not in caplog.text
    engine.dispose.assert_awaited_once()


def test_task_reports_degraded_when_outcome_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = MagicMock()
    engine.dispose = AsyncMock()
    counts = {**zero_counts(), "claimed": 1, "error": 1}
    with (
        patch.object(task_module, "get_settings", return_value=_task_settings("postgresql+asyncpg://u@h/db")),
        patch.object(task_module, "create_engine", return_value=engine),
        patch.object(task_module, "create_session_factory", return_value="factory"),
        patch.object(task_module, "run_reconcile_batch", AsyncMock(return_value=counts)),
    ):
        result = task_module.reconcile_idempotency()
    assert result == {"status": "degraded", **counts}
