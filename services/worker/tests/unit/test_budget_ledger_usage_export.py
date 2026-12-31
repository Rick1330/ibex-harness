"""Unit coverage for invalid usage-export payload handling in finalize (GAP-006)."""

from __future__ import annotations

import logging

import pytest

from app import budget_ledger as mod
from tests.unit._budget_ledger_support import _claim_row, _claim_token, _Result, _Session


@pytest.mark.asyncio
async def test_finalize_invalid_payload_raises_instead_of_silent_commit(org_session) -> None:
    install, _ = org_session
    claim = _claim_token()
    invalid = _claim_row(claim, provider=" ")
    session = _Session(_Result(invalid), _Result(rowcount=1))
    install(session)
    ledger = mod._AsyncBudgetLedger(object())
    with pytest.raises(mod.BudgetLedgerError, match="invalid usage export payload"):
        await ledger.finalize(claim, input_tokens=100, output_tokens=200)


@pytest.mark.asyncio
async def test_finalize_legacy_row_without_claim_time_fields_skips_outbox(
    org_session, caplog: pytest.LogCaptureFixture
) -> None:
    install, _ = org_session
    claim = _claim_token()
    legacy = _claim_row(claim, provider=None, model=None, rate_card_version=None)
    session = _Session(_Result(legacy), _Result(rowcount=1))
    install(session)
    ledger = mod._AsyncBudgetLedger(object())
    skipped_before = mod.USAGE_EXPORT_LEGACY_SKIPPED_COUNTER._value.get()  # type: ignore[attr-defined]
    with caplog.at_level(logging.INFO, logger=mod.logger.name):
        assert (
            await ledger.finalize(claim, input_tokens=100, output_tokens=200)
            == mod.COMPLETENESS_COMPLETE
        )
    skipped_after = mod.USAGE_EXPORT_LEGACY_SKIPPED_COUNTER._value.get()  # type: ignore[attr-defined]
    assert skipped_after - skipped_before == 1
    assert len(session.calls) == 3  # org lock + load + finalize update
    assert any(
        record.message == "usage_export_legacy_skipped"
        and getattr(record, "org_id", None) == str(claim.org_id)
        and getattr(record, "reason", None) == "missing_claim_time_fields"
        for record in caplog.records
    )



@pytest.mark.asyncio
async def test_finalize_estimated_maps_to_partial_outbox(org_session) -> None:
    install, _ = org_session
    claim = _claim_token()
    session = _Session(_Result(_claim_row(claim)), _Result(rowcount=1))
    install(session)
    ledger = mod._AsyncBudgetLedger(object())
    assert (
        await ledger.finalize(claim, input_tokens=0, output_tokens=0)
        == mod.COMPLETENESS_ESTIMATED
    )
    params = session.calls[3][1]  # type: ignore[index]
    assert params["completeness"] == "partial"
    assert params["estimated_cost_cents"] == 5


@pytest.mark.asyncio
async def test_finalize_logs_when_outbox_insert_skips_for_inactive_org(
    org_session, caplog: pytest.LogCaptureFixture
) -> None:
    install, _ = org_session
    claim = _claim_token()
    session = _Session(
        _Result(_claim_row(claim)), _Result(rowcount=1), _Result(rowcount=0)
    )
    install(session)
    ledger = mod._AsyncBudgetLedger(object())
    with caplog.at_level(logging.INFO, logger=mod.logger.name):
        result = await ledger.finalize(claim, input_tokens=100, output_tokens=200)
    assert result == mod.COMPLETENESS_COMPLETE
    assert any(
        record.message == "usage_export_org_inactive_skipped"
        for record in caplog.records
    )


def test_row_value_falls_back_to_indexing_and_returns_none_on_miss() -> None:
    class _IndexableRow:
        def __getitem__(self, key: str) -> str:
            if key == "provider":
                return "openai"
            raise KeyError(key)

    row = _IndexableRow()
    assert mod._row_value(row, "provider") == "openai"
    assert mod._row_value(row, "missing") is None
