"""Integration: the worker startup login assertion against real PostgreSQL.

``assert_capability_login`` must reject the migration owner login (superuser,
bypasses RLS) and accept the ``ibex_worker`` capability login the profile
connects as. The assertion runs against a real engine so the probe SQL and the
provisioned role are exercised, not a stub.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest

from app.config import Settings
from app.db import (
    OWNER_LOGIN,
    CapabilityLoginError,
    assert_capability_login,
    create_engine,
)

pytestmark = pytest.mark.integration


def _assert_owner_refusal(message: str, *, service: str, dsn: str) -> None:
    assert message.startswith(f"{service}: "), message
    assert "ibex_worker" in message
    assert "the owner login" in message
    assert dsn not in message
    assert "://" not in message
    password = urlsplit(dsn).password
    if password:
        assert f":{password}@" not in message
        # The owner login name is the literal "ibex"; when the local test
        # password happens to equal it, that fixed label is not a secret echo.
        if password not in (OWNER_LOGIN, "ibex_worker"):
            assert password not in message


@pytest.mark.asyncio
async def test_owner_dsn_fails_the_worker_login_assertion(postgres_dsn: str) -> None:
    engine = create_engine(Settings(database_url=postgres_dsn))
    try:
        with pytest.raises(CapabilityLoginError) as excinfo:
            await assert_capability_login(engine)
    finally:
        await engine.dispose()
    _assert_owner_refusal(str(excinfo.value), service="worker", dsn=postgres_dsn)


@pytest.mark.asyncio
async def test_worker_capability_dsn_passes_the_login_assertion(
    capability_worker_dsn: str,
) -> None:
    engine = create_engine(Settings(database_url=capability_worker_dsn))
    try:
        await assert_capability_login(engine)
    finally:
        await engine.dispose()
