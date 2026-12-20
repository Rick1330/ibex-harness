"""Shared fixtures for worker unit tests that need pinned-session fakes."""

from __future__ import annotations

from contextlib import asynccontextmanager

import pytest

from app import budget_ledger as mod


@pytest.fixture
def org_session(monkeypatch: pytest.MonkeyPatch):
    sessions: list[object] = []

    def install(session: object) -> None:
        sessions.append(session)

        @asynccontextmanager
        async def context(_factory, _org):
            yield session

        monkeypatch.setattr(mod, "session_as_app_org", context)

    return install, sessions


@pytest.fixture
def app_session(monkeypatch: pytest.MonkeyPatch):
    sessions: list[object] = []

    def install(session: object) -> None:
        sessions.append(session)

        @asynccontextmanager
        async def context(_factory):
            yield session

        monkeypatch.setattr(mod, "session_as_app", context)

    return install, sessions
