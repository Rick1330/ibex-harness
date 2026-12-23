"""Integration tests — dead-letter persistence after retry exhaustion."""

from __future__ import annotations

import asyncio
import time
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from celery import Celery
from celery.result import AsyncResult
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import create_engine, create_session_factory, session_unpinned
from app.observability import (
    dead_letter_persist_failed_total_for_task,
    dead_letter_total_for_task,
)
from tests.integration.task_probes import TEST_FAILURE_PROBE
from tests.integration.tenant_pinning_support import seed_org

pytestmark = pytest.mark.integration


def _wait_for_failure(result: AsyncResult, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not result.ready():
        if time.monotonic() > deadline:
            msg = f"task {result.id!r} did not complete within {timeout}s"
            raise TimeoutError(msg)
        time.sleep(0.05)
    assert result.failed(), f"expected FAILURE, got {result.state!r}: {result.result!r}"


async def _fetch_failed_task_row(postgres_dsn: str, task_id: str) -> tuple[str, int, str | None]:
    # ``failed_tasks`` is owner-readable only: SELECT is revoked from ibex_app
    # and ibex_worker holds no grant, so the assertion uses the owner DSN.
    engine = create_engine(Settings(database_url=postgres_dsn))
    try:
        factory = create_session_factory(engine)
        async with session_unpinned(factory) as session:
            row = (
                await session.execute(
                    text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                        """
                        SELECT task_name, retry_count, left(traceback, 80) AS traceback_prefix
                        FROM ibex_core.failed_tasks
                        WHERE task_id = :task_id
                        """
                    ),
                    {"task_id": task_id},
                )
            ).one()
        return row.task_name, row.retry_count, row.traceback_prefix
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def dead_letter_org_id(
    owner_factory: async_sessionmaker[AsyncSession],
) -> UUID:
    """Organization referenced by the failure probe's ``org_id`` kwarg."""
    org_id = uuid4()
    await seed_org(owner_factory, org_id)
    return org_id


@pytest.mark.usefixtures("truncate_failed_tasks")
def test_dead_letter_persisted_after_retries_exhausted(
    eager_celery_app: Celery,
    postgres_dsn: str,
    dead_letter_org_id: UUID,
) -> None:
    baseline = dead_letter_total_for_task(TEST_FAILURE_PROBE)
    task = eager_celery_app.tasks[TEST_FAILURE_PROBE]
    result: AsyncResult = task.apply_async(kwargs={"org_id": str(dead_letter_org_id)})
    _wait_for_failure(result, timeout=5.0)
    assert dead_letter_total_for_task(TEST_FAILURE_PROBE) == baseline + 1

    task_name, retry_count, traceback_prefix = asyncio.run(
        _fetch_failed_task_row(postgres_dsn, result.id)
    )
    assert task_name == TEST_FAILURE_PROBE
    assert retry_count == 3
    assert traceback_prefix == "[redacted]"


@pytest.mark.usefixtures("truncate_failed_tasks")
def test_dead_letter_counter_increments_when_db_unavailable(
    eager_celery_app: Celery,
    monkeypatch: pytest.MonkeyPatch,
    dead_letter_org_id: UUID,
) -> None:
    from sqlalchemy.exc import SQLAlchemyError

    baseline = dead_letter_persist_failed_total_for_task(TEST_FAILURE_PROBE)

    def _raise_db_error(*_args: object, **_kwargs: object) -> None:
        raise SQLAlchemyError("simulated db outage")

    monkeypatch.setattr("app.observability._persist_dead_letter", _raise_db_error)
    task = eager_celery_app.tasks[TEST_FAILURE_PROBE]
    result: AsyncResult = task.apply_async(kwargs={"org_id": str(dead_letter_org_id)})
    _wait_for_failure(result, timeout=5.0)
    assert (
        dead_letter_persist_failed_total_for_task(TEST_FAILURE_PROBE)
        == baseline + 1
    )
