"""Integration: the memory startup login assertion against real PostgreSQL.

``assert_capability_login`` must reject the migration owner login (superuser,
bypasses RLS) and accept the ``ibex_runtime`` capability login the profile
connects as. The assertion runs against a real engine so the probe SQL and the
provisioned role are exercised, not a stub.
"""

from __future__ import annotations

import pytest
from infra.testing.capability_startup import (
    CapabilityStartupSpec,
    prove_capability_startup,
)

from app.capability_login import assert_capability_login
from app.config import Settings
from app.db import create_engine

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_capability_startup_login_assertion(
    memory_database_url: str, settings: Settings
) -> None:
    capability_dsn = settings.database_url
    assert capability_dsn is not None
    await prove_capability_startup(
        CapabilityStartupSpec(
            service="memory",
            expected_login="ibex_runtime",
            owner_dsn=memory_database_url,
            capability_dsn=capability_dsn,
            settings_factory=lambda dsn: Settings(database_url=dsn),
            create_engine=create_engine,
            assert_login=assert_capability_login,
        )
    )
