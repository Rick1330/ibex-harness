"""Transaction contract of the corpus seeding helpers.

``_exec_in_tx`` used to write the retired service-account GUC before running its
body, and ``seed_org`` wrote it before its inserts. Migration 000063 made that
write a no-op, so both lost it. These pin what replaced it: one transaction, the
body's own statements only, and nothing the caller did not ask for.

The fakes are deliberate. The contract under test is "which statements leave the
helper", and a real engine would answer a different question (whether Postgres
accepts them) at the cost of a database.
"""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import corpus
from sqlalchemy import text


class _RecordingConnection:
    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, statement: Any, params: Any = None) -> None:
        del params
        self.statements.append(str(statement))


class _Transaction:
    def __init__(self, target: Any) -> None:
        self._target = target

    async def __aenter__(self) -> Any:
        return self._target

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _RecordingEngine:
    def __init__(self) -> None:
        self.connection = _RecordingConnection()
        self.begins = 0

    def begin(self) -> _Transaction:
        self.begins += 1
        return _Transaction(self.connection)


class _RecordingSession(_RecordingConnection):
    def __init__(self) -> None:
        super().__init__()
        self.begins = 0

    def begin(self) -> _Transaction:
        self.begins += 1
        return _Transaction(self)

    async def __aenter__(self) -> _RecordingSession:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _RecordingFactory:
    def __init__(self) -> None:
        self.session = _RecordingSession()

    def __call__(self) -> _RecordingSession:
        return self.session


def _bypass_writes(statements: list[str]) -> list[str]:
    return [statement for statement in statements if "is_service_account" in statement]


def test_exec_in_tx_runs_the_body_inside_one_transaction() -> None:
    """The body runs, its return value survives, and the helper adds no statement."""
    engine = _RecordingEngine()
    seen: list[str] = []

    async def body(connection: Any) -> str:
        seen.append("body")
        await connection.execute(text("SELECT 1"))
        return "sentinel"

    assert asyncio.run(corpus._exec_in_tx(engine, body)) == "sentinel"
    assert seen == ["body"]
    assert engine.begins == 1
    assert engine.connection.statements == ["SELECT 1"]
    assert _bypass_writes(engine.connection.statements) == []


def test_exec_in_tx_emits_nothing_before_the_body() -> None:
    """The retired GUC write is gone: an idle body leaves the stream empty."""
    engine = _RecordingEngine()

    async def body(connection: Any) -> None:
        del connection

    assert asyncio.run(corpus._exec_in_tx(engine, body)) is None
    assert engine.connection.statements == []


def test_seed_org_emits_only_its_three_inserts() -> None:
    """Seeding writes organizations, users and agents, and no bypass."""
    factory = _RecordingFactory()

    org_id, agent_id = asyncio.run(corpus.seed_org(factory))

    assert isinstance(org_id, UUID)
    assert isinstance(agent_id, UUID)
    assert factory.session.begins == 1
    statements = factory.session.statements
    assert len(statements) == 3
    assert [name for name in ("organizations", "users", "agents") if any(name in s for s in statements)] == [
        "organizations",
        "users",
        "agents",
    ]
    assert _bypass_writes(statements) == []
