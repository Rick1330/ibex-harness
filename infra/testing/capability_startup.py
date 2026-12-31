"""Shared proof that a service start-up login assertion holds.

Each service's integration suite proves the same contract against real
PostgreSQL: the start-up assertion rejects the migration owner login (superuser,
bypasses RLS) and accepts the service's capability login. The spec below carries
the service-specific pieces; the flow lives here so the proofs cannot drift.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import pytest
from ibex_async_db.capability_login import OWNER_LOGIN, CapabilityLoginError


@dataclass(frozen=True)
class CapabilityStartupSpec:
    service: str
    expected_login: str
    owner_dsn: str
    capability_dsn: str
    settings_factory: Callable[[str], Any]
    create_engine: Callable[[Any], Any]
    assert_login: Callable[[Any], Awaitable[None]]


def _assert_owner_refusal(message: str, spec: CapabilityStartupSpec) -> None:
    assert message.startswith(f"{spec.service}: "), message
    assert spec.expected_login in message
    assert "the owner login" in message
    assert spec.owner_dsn not in message
    assert "://" not in message
    password = urlsplit(spec.owner_dsn).password
    if password:
        assert f":{password}@" not in message
        # The owner login name is the literal "ibex"; when the local test
        # password happens to equal it, that fixed label is not a secret echo.
        if password not in (OWNER_LOGIN, spec.expected_login):
            assert password not in message


async def prove_capability_startup(spec: CapabilityStartupSpec) -> None:
    """Owner DSN must be refused; the capability DSN must start the service."""
    owner_engine = spec.create_engine(spec.settings_factory(spec.owner_dsn))
    try:
        with pytest.raises(CapabilityLoginError) as excinfo:
            await spec.assert_login(owner_engine)
    finally:
        await owner_engine.dispose()
    _assert_owner_refusal(str(excinfo.value), spec)

    capability_engine = spec.create_engine(spec.settings_factory(spec.capability_dsn))
    try:
        await spec.assert_login(capability_engine)
    finally:
        await capability_engine.dispose()
