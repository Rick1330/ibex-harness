"""Content must not survive handled store failures in receipts or formatted logs."""

from __future__ import annotations

import json
import logging
import time
from unittest.mock import AsyncMock

import pytest

from app.logging import JsonFormatter
from app.tasks.lifecycle_erasure import decisions, sweep
from app.tasks.lifecycle_erasure.constants import _ERROR_MAX_CHARS
from app.tasks.lifecycle_erasure.model import (
    PermanentErasureFailure,
    _StoreOutcome,
    _StoreTarget,
)
from tests.unit.lifecycle_erasure_fakes import erasure

_OUTER = "S14-SYNTHETIC-OUTER-CONTENT"
_CAUSE = "S14-SYNTHETIC-CAUSE-CONTENT"
_NOTE = "S14-SYNTHETIC-EXCEPTION-NOTE"
_TARGET = _StoreTarget("objectstore", ("s3://synthetic-bucket/synthetic-key",))


def _store_failure(error_type: type[Exception] = RuntimeError) -> Exception:
    try:
        raise ValueError(_CAUSE)
    except ValueError as cause:
        error = error_type(_OUTER)
        error.__cause__ = cause
        error.add_note(_NOTE)
        return error


def _assert_private_warning(
    caplog: pytest.LogCaptureFixture, event: str
) -> logging.LogRecord:
    records = [record for record in caplog.records if record.name == sweep.logger.name]
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.WARNING
    assert event in record.getMessage()
    assert "error_type=" in record.getMessage()
    assert record.exc_info is None
    assert record.stack_info is None
    rendered = JsonFormatter().format(record)
    assert "exception" not in json.loads(rendered)
    for marker in (_OUTER, _CAUSE, _NOTE):
        assert marker not in record.getMessage()
        assert marker not in caplog.text
        assert marker not in rendered
    return record


@pytest.mark.parametrize("error_type", [RuntimeError, PermanentErasureFailure])
def test_receipt_reason_omits_exception_text_and_chain(error_type: type[Exception]) -> None:
    assert decisions._error_reason(_store_failure(error_type)) == error_type.__name__


def test_receipt_reason_is_bounded() -> None:
    error_type = type("E" * (_ERROR_MAX_CHARS + 1), (RuntimeError,), {})
    assert decisions._error_reason(error_type(_OUTER)) == "E" * _ERROR_MAX_CHARS


def test_receipt_reason_never_formats_the_exception() -> None:
    class UnformattableError(RuntimeError):
        def __str__(self) -> str:
            raise AssertionError("the diagnostic must not stringify an exception")

    assert decisions._error_reason(UnformattableError(_OUTER)) == "UnformattableError"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        (RuntimeError, False),
        (RuntimeError, True),
        (PermanentErasureFailure, False),
        (PermanentErasureFailure, True),
    ],
)
async def test_failed_stage_keeps_private_diagnostics_and_failure_semantics(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    case: tuple[type[Exception], bool],
) -> None:
    error_type, invalidated = case
    operation = erasure()
    stage = AsyncMock(side_effect=_store_failure(error_type))
    monkeypatch.setattr(sweep, "_stage", stage)

    with caplog.at_level(logging.WARNING, logger=sweep.logger.name):
        outcome = await sweep._stage_store(
            operation, _TARGET, time.monotonic() + 5, invalidated
        )

    assert outcome.status == "failed"
    assert outcome.permanent is (error_type is PermanentErasureFailure)
    assert outcome.invalidates_proof is invalidated
    assert outcome.covered_addresses is None
    assert decisions._receipt_params(operation, outcome)["error"] == error_type.__name__
    stage.assert_awaited_once()
    record = _assert_private_warning(caplog, "memory erasure store failed")
    message = record.getMessage()
    assert f"store={_TARGET.store}" in message
    assert f"org_id={operation.row.org_id}" in message
    assert f"memory_id={operation.row.memory_id}" in message
    assert f"revision={operation.row.revision}" in message
    assert f"error_type={error_type.__name__}" in message


@pytest.mark.asyncio
async def test_failed_stored_proof_check_is_private_and_unanswered(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    operation = erasure()
    probe = AsyncMock(side_effect=_store_failure())
    monkeypatch.setattr(sweep, "_object_reappeared", probe)

    with caplog.at_level(logging.WARNING, logger=sweep.logger.name):
        result = await sweep._object_returned(operation, _TARGET)

    assert result is None
    probe.assert_awaited_once()
    record = _assert_private_warning(
        caplog, "memory erasure object-store proof re-check failed"
    )
    message = record.getMessage()
    assert f"org_id={operation.row.org_id}" in message
    assert f"memory_id={operation.row.memory_id}" in message
    assert f"revision={operation.row.revision}" in message


@pytest.mark.asyncio
async def test_failed_final_proof_check_is_private_and_cannot_certify_absence(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    operation = erasure()
    probe = AsyncMock(side_effect=_store_failure())
    monkeypatch.setattr(sweep, "_object_reappeared", probe)
    previously_verified = _StoreOutcome("objectstore", "verified")

    with caplog.at_level(logging.WARNING, logger=sweep.logger.name):
        outcome = await sweep._recheck_outcome(
            operation, previously_verified, _TARGET.locators, _TARGET.locators
        )

    assert outcome.status == "failed"
    assert outcome.error == "object-store re-check failed"
    assert outcome.invalidates_proof is False
    assert decisions._receipt_params(operation, outcome)["error"] == outcome.error
    probe.assert_awaited_once()
    record = _assert_private_warning(caplog, "memory erasure object-store re-check failed")
    message = record.getMessage()
    assert f"org_id={operation.row.org_id}" in message
    assert f"memory_id={operation.row.memory_id}" in message
    assert f"revision={operation.row.revision}" in message
