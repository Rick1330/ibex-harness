"""Shared fakes and fixtures for budget-ledger unit tests (GAP-006)."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from uuid import uuid4

from app import budget_ledger as mod
from app.budget_ledger import BudgetClaim, BudgetClaimRequest


class _Result:
    def __init__(
        self,
        row: dict | None = None,
        *,
        scalar: object | None = None,
        rowcount: int = 1,
        all_rows: list | None = None,
    ) -> None:
        self._row = row
        self._scalar = scalar
        self._rowcount = rowcount
        self._all_rows = all_rows or []

    def mappings(self) -> _Result:
        return self

    def first(self) -> dict | None:
        return self._row

    def one(self) -> dict:
        assert self._row is not None
        return self._row

    def scalar_one(self) -> object | None:
        return self._scalar

    @property
    def rowcount(self) -> int:
        return self._rowcount

    def fetchall(self) -> list:
        return self._all_rows


class _NullTransaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _Session:
    def __init__(self, *results: _Result) -> None:
        self.results = list(results)
        self.calls: list[tuple[object, object]] = []

    def begin(self) -> _NullTransaction:
        return _NullTransaction()

    async def execute(self, statement: object, params: object = None) -> _Result:
        self.calls.append((statement, params))
        if str(statement).strip() == mod._USAGE_EXPORT_ORG_LOCK_SQL.strip():
            return _Result()
        if self.results:
            return self.results.pop(0)
        return _Result()


class _FailingSession:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def begin(self) -> _NullTransaction:
        return _NullTransaction()

    async def execute(self, statement: object, params: object = None) -> _Result:
        del statement, params
        raise self.error


def _factory_for(session: object):
    """Factory double for the sweep, which opens its own session."""

    @asynccontextmanager
    async def _cm():
        yield session

    return _cm


_CARD_JSON = json.dumps(
    [
        {
            "provider": "openai",
            "model_pattern": "gpt-4o*",
            "input_cents_per_1k": 10,
            "output_cents_per_1k": 30,
        }
    ]
)


def _period_row(*, cap_cents: int = 10_000, spent_cents: int = 0) -> _Result:
    return _Result(
        {"id": uuid4(), "cap_cents": cap_cents, "spent_cents_cached": spent_cents}
    )


def _card_row() -> _Result:
    return _Result({"version": "3", "prices": _CARD_JSON})


def _claim_request(**overrides) -> BudgetClaimRequest:
    base = {
        "org_id": uuid4(),
        "agent_id": uuid4(),
        "key": "extraction:00000000-0000-0000-0000-000000000001:3",
        "request_hash": "a" * 64,
        "provider": "openai",
        "model": "gpt-4o-mini",
        "input_tokens": 100,
        "output_tokens": 200,
    }
    base.update(overrides)
    return BudgetClaimRequest(**base)


def _claim_row(claim: BudgetClaim, **overrides) -> dict:
    base = {
        "id": claim.claim_id,
        "state": "claimed",
        "amount_estimated_cents": 5,
        "amount_final_cents": None,
        "finalized_completeness": None,
        "version": claim.version,
        "price_input_cents_per_1k": 10,
        "price_output_cents_per_1k": 30,
        "provider": "openai",
        "model": "gpt-4o-mini",
        "rate_card_version": "3",
    }
    base.update(overrides)
    return base


def _claim_token(**overrides) -> BudgetClaim:
    base = {
        "claim_id": uuid4(),
        "org_id": uuid4(),
        "agent_id": uuid4(),
        "key": "extraction:key",
        "request_hash": "a" * 64,
        "period_id": uuid4(),
        "provider": "openai",
        "model": "gpt-4o-mini",
        "version": 1,
    }
    base.update(overrides)
    return BudgetClaim(**base)
