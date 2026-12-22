"""Test-only Celery probe tasks for integration tests.

These probes are deliberately registered on the app a test creates, never on the
production ``app.celery_app.celery_app``. Production task names live in
``app.task_names``; nothing in ``app`` imports this module.
"""

from __future__ import annotations

from typing import Any

from celery import Celery

from app.tasks.base import IbexTask

TEST_PROBE_EXTRACTION = "tests.integration.probe.extraction"
TEST_PROBE_EMBEDDING = "tests.integration.probe.embedding"
TEST_PROBE_MAINTENANCE = "tests.integration.probe.maintenance"
TEST_PROBE_MCP_AUDIT = "tests.integration.probe.mcp_audit"
TEST_RESULT_PROBE = "tests.integration.probe.result"
TEST_FAILURE_PROBE = "tests.integration.probe.failing"

TEST_QUEUE_PROBES: tuple[tuple[str, str], ...] = (
    (TEST_PROBE_EXTRACTION, "extraction"),
    (TEST_PROBE_EMBEDDING, "embedding"),
    (TEST_PROBE_MAINTENANCE, "maintenance"),
    (TEST_PROBE_MCP_AUDIT, "mcp_audit"),
)


class IntegrationProbeError(RuntimeError):
    """Intentional failure for dead-letter integration tests."""


def _register_queue_probe(app: Celery, task_name: str, queue: str) -> None:
    def probe(self: IbexTask, **kwargs: Any) -> dict[str, str]:
        del self, kwargs
        return {"status": "probe", "queue": queue}

    probe.__name__ = f"probe_{queue}"
    app.task(bind=True, base=IbexTask, name=task_name, queue=queue, shared=False)(probe)


def register_integration_probes(app: Celery) -> None:
    """Register test-only probes and routes on a test-created Celery app."""
    for task_name, queue in TEST_QUEUE_PROBES:
        _register_queue_probe(app, task_name, queue)

    @app.task(
        bind=True,
        base=IbexTask,
        name=TEST_RESULT_PROBE,
        queue="maintenance",
        ignore_result=False,
        shared=False,
    )
    def tracked_result_probe(self: IbexTask, **kwargs: Any) -> dict[str, str]:
        del self, kwargs
        return {"status": "probe", "queue": "maintenance"}

    @app.task(
        bind=True,
        base=IbexTask,
        name=TEST_FAILURE_PROBE,
        queue="maintenance",
        autoretry_for=(IntegrationProbeError,),
        max_retries=3,
        retry_backoff=False,
        retry_jitter=False,
        default_retry_delay=0,
        shared=False,
    )
    def failing_probe(self: IbexTask, **kwargs: Any) -> None:
        del self, kwargs
        raise IntegrationProbeError("forced failure for dead-letter test")

    routes = dict(app.conf.task_routes or {})
    for task_name, queue in TEST_QUEUE_PROBES:
        routes[task_name] = {"queue": queue}
    routes[TEST_RESULT_PROBE] = {"queue": "maintenance"}
    routes[TEST_FAILURE_PROBE] = {"queue": "maintenance"}
    app.conf.task_routes = routes
