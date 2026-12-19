"""Integration tests — worker startup and per-queue consumption."""

from __future__ import annotations

import pytest
from celery import Celery
from celery.result import AsyncResult

from tests.integration.task_probes import (
    TEST_PROBE_EMBEDDING,
    TEST_PROBE_EXTRACTION,
    TEST_PROBE_MAINTENANCE,
    TEST_PROBE_MCP_AUDIT,
)
from tests.integration.task_wait import wait_for_task_success

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("task_name", "queue"),
    [
        (TEST_PROBE_EXTRACTION, "extraction"),
        (TEST_PROBE_EMBEDDING, "embedding"),
        (TEST_PROBE_MAINTENANCE, "maintenance"),
        (TEST_PROBE_MCP_AUDIT, "mcp_audit"),
    ],
)
def test_probe_consumed_per_queue(
    celery_app: Celery,
    worker: object,
    task_name: str,
    queue: str,
) -> None:
    result: AsyncResult = celery_app.send_task(
        task_name,
        queue=queue,
        ignore_result=False,
    )
    wait_for_task_success(result)
    payload = result.get(timeout=1)
    assert payload == {"status": "probe", "queue": queue}


def test_extract_session_memories_registered_on_extraction_queue(
    celery_app: Celery,
    worker: object,
) -> None:
    """Live worker must register m3.5.B.2 extraction without calling a provider."""
    del worker
    from app.celery_app import TASK_ROUTES
    from app.task_names import TASK_EXTRACT_SESSION_MEMORIES

    assert TASK_EXTRACT_SESSION_MEMORIES in celery_app.tasks
    assert TASK_ROUTES[TASK_EXTRACT_SESSION_MEMORIES]["queue"] == "extraction"
    replies = celery_app.control.inspect().registered()
    assert replies
    registered = {name for names in replies.values() for name in names}
    assert TASK_EXTRACT_SESSION_MEMORIES in registered


def test_worker_starts_and_pings(celery_app: Celery, worker: object) -> None:
    replies = celery_app.control.ping(timeout=5.0)
    assert replies
    assert any(node.get("ok") == "pong" for reply in replies for node in reply.values())


def test_routed_task_without_explicit_queue_kwarg(
    celery_app: Celery,
    worker: object,
) -> None:
    """task_routes must deliver work without per-send queue= override."""
    result: AsyncResult = celery_app.send_task(
        TEST_PROBE_EXTRACTION,
        ignore_result=False,
    )
    wait_for_task_success(result)
    payload = result.get(timeout=1)
    assert payload == {"status": "probe", "queue": "extraction"}


def test_publish_to_stock_celery_queue_fails(celery_app: Celery, worker: object) -> None:
    """Negative: the stock ``celery`` queue is not declared — publish must fail closed."""
    with pytest.raises(KeyError, match="celery"):
        celery_app.send_task(
            TEST_PROBE_EXTRACTION,
            queue="celery",
            ignore_result=False,
        )
