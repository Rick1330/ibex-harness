"""The purge fixture's tenant scope writes the org GUC and nothing else.

The purge tests assert lifecycle behaviour; restoring the retired
service-account write would not fail them. This pins the fixture's own SQL, so
the removal is enforced rather than merely performed.
"""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

from tests.integration.test_memory_lifecycle_purge import _tenant_scope


class _RecordingSession:
    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, statement: Any, params: Any = None) -> None:
        del params
        self.statements.append(str(statement))


def test_tenant_scope_sets_only_the_org_guc() -> None:
    session = _RecordingSession()
    org_id = str(uuid4())

    asyncio.run(_tenant_scope(session, org_id))  # type: ignore[arg-type]

    assert len(session.statements) == 1, session.statements
    assert "app.current_org_id" in session.statements[0]
    assert "is_service_account" not in session.statements[0]
