"""Integration: the API startup login assertion against real PostgreSQL.

``assert_capability_login`` must reject the migration owner login (superuser,
bypasses RLS) and accept the ``ibex_runtime`` capability login the profile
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
from tests.integration.conftest import capability_runtime_dsn, require_dsn

pytestmark = pytest.mark.integration


def _assert_owner_refusal(message: str, *, service: str, dsn: str) -> None:
    assert message.startswith(f"{service}: "), message
    assert "ibex_runtime" in message
    assert "the owner login" in message
    assert dsn not in message
    assert "://" not in message
    password = urlsplit(dsn).password
    if password:
        assert f":{password}@" not in message
        # The owner login name is the literal "ibex"; when the local test
        # password happens to equal it, that fixed label is not a secret echo.
        if password not in (OWNER_LOGIN, "ibex_runtime"):
            assert password not in message


@pytest.mark.asyncio
async def test_owner_dsn_fails_the_runtime_login_assertion() -> None:
    dsn = require_dsn()
    engine = create_engine(Settings(database_url=dsn))
    try:
        with pytest.raises(CapabilityLoginError) as excinfo:
            await assert_capability_login(engine)
    finally:
        await engine.dispose()
    _assert_owner_refusal(str(excinfo.value), service="api", dsn=dsn)


@pytest.mark.asyncio
async def test_runtime_capability_dsn_passes_the_login_assertion() -> None:
    dsn = capability_runtime_dsn()
    engine = create_engine(Settings(database_url=dsn))
    try:
        await assert_capability_login(engine)
    finally:
        await engine.dispose()
