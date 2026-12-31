"""Integration: the API startup login assertion against real PostgreSQL.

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

from app.config import Settings
from app.db import assert_capability_login, create_engine
from tests.integration.conftest import capability_runtime_dsn, require_dsn

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_capability_startup_login_assertion() -> None:
    await prove_capability_startup(
        CapabilityStartupSpec(
            service="api",
            expected_login="ibex_runtime",
            owner_dsn=require_dsn(),
            capability_dsn=capability_runtime_dsn(),
            settings_factory=lambda dsn: Settings(database_url=dsn),
            create_engine=create_engine,
            assert_login=assert_capability_login,
        )
    )
