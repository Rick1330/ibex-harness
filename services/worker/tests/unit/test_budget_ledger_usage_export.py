"""Unit coverage for invalid usage-export payload handling in finalize (GAP-006)."""

from __future__ import annotations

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
async def test_finalize_legacy_row_without_claim_time_fields_skips_outbox(org_session) -> None:
    install, _ = org_session
    claim = _claim_token()
    legacy = _claim_row(claim, provider=None, model=None, rate_card_version=None)
    session = _Session(_Result(legacy), _Result(rowcount=1))
    install(session)
    ledger = mod._AsyncBudgetLedger(object())
    assert (
        await ledger.finalize(claim, input_tokens=100, output_tokens=200)
        == mod.COMPLETENESS_COMPLETE
    )
    assert len(session.calls) == 3  # org lock + load + finalize update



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
