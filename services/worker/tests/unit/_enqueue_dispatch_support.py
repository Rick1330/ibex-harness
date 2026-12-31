"""Shared test doubles and row builders for the worker outbox dispatch tests."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import pytest

from app import enqueue_dispatch as mod

_FIELDS = ("org_id", "agent_id", "session_id")
_TURN_TEXT = "private turn text"
_DEDUPE_KEY = "private-dedupe-key"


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
        self.calls: list[tuple[str, object]] = []

    async def execute(self, statement: object, params: object = None) -> _Result:
        self.calls.append((str(statement), params))
        if self.results:
            return self.results.pop(0)
        return _Result()


def _payload(row: dict[str, Any]) -> dict[str, Any]:
    raw = row["payload"]
    return json.loads(raw) if isinstance(raw, str) else dict(raw)


def _row(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    ids = {field: str(uuid4()) for field in _FIELDS}
    payload = {
        **ids,
        "turns": [{"turn_index": 0, "role": "user", "content": _TURN_TEXT}],
    }
    row: dict[str, Any] = {
        "task_id": str(uuid4()),
        **ids,
        "payload": json.dumps(payload),
        "attempts": 1,
    }
    row.update(overrides or {})
    return row


def _install_sessions(monkeypatch: pytest.MonkeyPatch, sessions: list[_Session]) -> None:
    @asynccontextmanager
    async def _scope(_factory: object):
        yield sessions.pop(0)

    monkeypatch.setattr(mod, "session_as_enqueue_dispatch", _scope)


def _sessions_for(
    rows: list[dict[str, Any]],
    delivery: list[_Session],
    pruned: int = 0,
) -> list[_Session]:
    sessions: list[_Session] = []
    for row, delivery_session in zip(rows, delivery, strict=True):
        sessions.append(_Session(_Result(rows=[row])))
        sessions.append(delivery_session)
    sessions.append(_Session(_Result(rows=[])))
    sessions.append(_Session(_Result(scalar=pruned)))
    return sessions


def _unexpected_publish(_kwargs: object, _task_id: object) -> None:
    raise AssertionError("publish must not be called")


def _recording_publisher(calls: list[tuple[dict[str, Any], str]]):
    def _publish(kwargs: dict[str, Any], task_id: str) -> None:
        calls.append((kwargs, task_id))

    return _publish


async def _run_single_row(
    monkeypatch: pytest.MonkeyPatch,
    row: dict[str, Any],
    results: list[_Result],
    publisher: Any = _unexpected_publish,
) -> tuple[dict[str, int], _Session]:
    session = _Session(*results)
    out = await _run_dispatch(monkeypatch, [row], [session], {"publisher": publisher})
    return out, session


async def _run_dispatch(
    monkeypatch: pytest.MonkeyPatch,
    rows: list[dict[str, Any]],
    delivery: list[_Session],
    options: dict[str, Any] | None = None,
) -> dict[str, int]:
    options = options or {}
    sessions = _sessions_for(rows, delivery, int(options.get("pruned", 0)))
    _install_sessions(monkeypatch, sessions)
    return await mod.deliver_pending_worker_enqueues(
        object(),  # type: ignore[arg-type]
        config=mod.DispatchConfig(
            publisher=options.get("publisher", _unexpected_publish),
            rng=lambda: 0.0,
            now=options.get("now"),
        ),
    )


def _invalid_row(case: str) -> dict[str, Any]:
    row = _row()
    if case == "invalid_json":
        row["payload"] = "{not-json"
        return row
    if case == "not_object":
        row["payload"] = "[]"
        return row
    payload = _payload(row)
    if case == "bad_turns":
        payload["turns"] = "not-a-list"
    elif case in {"nul_content", "nul_role"}:
        field = "content" if case == "nul_content" else "role"
        payload["turns"][0][field] = f"bad\x00{field}"
    else:
        payload[case] = str(uuid4())
    row["payload"] = json.dumps(payload)
    return row
