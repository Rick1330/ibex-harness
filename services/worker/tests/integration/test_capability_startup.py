"""Integration: the worker startup login assertion against real PostgreSQL.

``assert_capability_login`` must reject the migration owner login (superuser,
bypasses RLS) and accept the ``ibex_worker`` capability login the profile
connects as. The assertion runs against a real engine so the probe SQL and the
provisioned role are exercised, not a stub.
"""

from __future__ import annotations

import pytest
from infra.testing.capability_startup import (
    CapabilityStartupSpec,
    prove_capability_startup,
)

from app.config import Settings
from app.db import assert_capability_login, create_engine

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_capability_startup_login_assertion(
    postgres_dsn: str, capability_worker_dsn: str
) -> None:
    await prove_capability_startup(
        CapabilityStartupSpec(
            service="worker",
            expected_login="ibex_worker",
            owner_dsn=postgres_dsn,
            capability_dsn=capability_worker_dsn,
            settings_factory=lambda dsn: Settings(database_url=dsn),
            create_engine=create_engine,
            assert_login=assert_capability_login,
        )
    )
