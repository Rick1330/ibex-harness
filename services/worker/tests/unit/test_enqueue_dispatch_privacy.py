"""Privacy tests: errors, logs, results, and counters carry no raw payload data."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from _enqueue_dispatch_support import (
    _DEDUPE_KEY,
    _TURN_TEXT,
    _install_sessions,
    _invalid_row,
    _Result,
    _row,
    _run_dispatch,
    _run_single_row,
    _Session,
)
from _enqueue_dispatch_task_support import _install_task_fakes
from celery.exceptions import SoftTimeLimitExceeded

from app import enqueue_dispatch as mod
from app.enqueue_dispatch import DISPATCH_OUTCOMES
from app.tasks import enqueue_dispatch as task_module


@pytest.mark.asyncio
async def test_publish_error_marks_failed_with_sanitized_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _row()

    def _publish(_kwargs: dict[str, Any], _task_id: str) -> None:
        raise TypeError(f"{_TURN_TEXT} {row['task_id']}")

    out, session = await _run_single_row(
        monkeypatch, row, [_Result(scalar=True), _Result()], _publish
    )
    assert out["failed"] == 1
    assert out["dispatched"] == 0
    sql, params = session.calls[1]
    assert "worker_enqueue_outbox_mark_failure" in sql
    assert params["error"] == "publish_failed:TypeError"
    assert params["delay_seconds"] == 30.0
    assert _TURN_TEXT not in str(params)
    assert row["task_id"] not in params["error"]
    assert row["org_id"] not in params["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "invalid_json",
        "not_object",
        "org_id",
        "agent_id",
        "session_id",
        "bad_turns",
        "nul_content",
        "nul_role",
    ],
)
async def test_invalid_payload_marks_validation_error_without_publish(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    row = _invalid_row(case)
    session = _Session(_Result(scalar=True), _Result())
    out = await _run_dispatch(monkeypatch, [row], [session])
    assert out["failed"] == 1
    assert out["dispatched"] == 0
    sql, params = session.calls[1]
    assert "worker_enqueue_outbox_mark_failure" in sql
    assert params["error"] == "validation_error"
    assert _TURN_TEXT not in str(params)


@pytest.mark.asyncio
async def test_soft_time_limit_propagates_without_marking_or_continuing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    row = _row()
    calls: list[tuple[dict[str, Any], str]] = []

    def _publish(kwargs: dict[str, Any], task_id: str) -> None:
        calls.append((kwargs, task_id))
        raise SoftTimeLimitExceeded()

    claim_session = _Session(_Result(rows=[row]))
    delivery_session = _Session(_Result(scalar=True))
    second_claim_session = _Session(_Result(rows=[_row()]))
    prune_session = _Session(_Result(scalar=0))
    _install_sessions(
        monkeypatch,
        [claim_session, delivery_session, second_claim_session, prune_session],
    )
    with (
        caplog.at_level(logging.WARNING, logger=mod.logger.name),
        pytest.raises(SoftTimeLimitExceeded),
    ):
        await mod.deliver_pending_worker_enqueues(
            object(),  # type: ignore[arg-type]
            config=mod.DispatchConfig(publisher=_publish, rng=lambda: 0.0),
        )
    assert len(calls) == 1
    assert len(delivery_session.calls) == 1
    assert "worker_enqueue_outbox_begin_delivery" in delivery_session.calls[0][0]
    assert second_claim_session.calls == []
    assert prune_session.calls == []
    assert all(_TURN_TEXT not in record.getMessage() for record in caplog.records)


def test_task_degraded_result_and_logs_carry_only_counts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    events: list[tuple[str, asyncio.AbstractEventLoop]] = []

    async def _deliver(**_kwargs: object) -> dict[str, int]:
        return {
            "claimed": 2,
            "dispatched": 0,
            "failed": 1,
            "poisoned": 1,
            "skipped": 0,
            "pruned_poison": 0,
        }

    _install_task_fakes(monkeypatch, events, _deliver)
    with caplog.at_level(logging.WARNING, logger=task_module.logger.name):
        result = task_module.dispatch_worker_enqueue.run()
    assert result["status"] == "degraded"
    assert set(result) == {"status", *DISPATCH_OUTCOMES}
    assert _TURN_TEXT not in str(result)
    assert _DEDUPE_KEY not in str(result)
    record = next(
        r for r in caplog.records if r.message == "worker_enqueue_dispatch_incomplete"
    )
    assert record.failed == 1
    assert record.poisoned == 1
    assert _TURN_TEXT not in record.getMessage()
    assert not hasattr(record, "org_id")
    assert not hasattr(record, "task_id")


def test_task_outer_exception_is_sanitized(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    events: list[tuple[str, asyncio.AbstractEventLoop]] = []

    async def _deliver(**_kwargs: object) -> dict[str, int]:
        raise RuntimeError(f"{_TURN_TEXT} {_DEDUPE_KEY} secret-org")

    _install_task_fakes(monkeypatch, events, _deliver)
    with caplog.at_level(logging.WARNING, logger=task_module.logger.name):
        result = task_module.dispatch_worker_enqueue.run()
    assert result == {
        "status": "degraded",
        "reason": "dispatch_failed",
        "error": "RuntimeError",
        "claimed": 0,
        "dispatched": 0,
        "failed": 0,
        "poisoned": 0,
        "skipped": 0,
        "pruned_poison": 0,
    }
    assert _TURN_TEXT not in str(result)
    assert all(_TURN_TEXT not in r.getMessage() for r in caplog.records)
    assert [name for name, _loop in events] == ["dispose"]
