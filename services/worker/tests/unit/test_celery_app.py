"""Unit tests for Celery app factory and queue topology."""

from __future__ import annotations

from kombu import Exchange, Queue

from app.celery_app import (
    DEFAULT_QUEUE_NAME,
    EXTRACTION_MAX_PRIORITY,
    TASK_ROUTES,
    celery_app,
    create_celery_app,
    registered_task_names,
    route_for_task,
)
from app.config import Settings
from app.task_names import (
    ALL_TASK_NAMES,
    TASK_APPLY_CAPTURE_REDACTION,
    TASK_BUDGET_RESERVATION_SWEEP,
    TASK_BUDGET_SPENT_ROLLUP,
    TASK_DELIVER_USAGE_EXPORT,
    TASK_DISPATCH_WORKER_ENQUEUE,
    TASK_EXTRACT_SESSION_MEMORIES,
    TASK_LIFECYCLE_ERASE_MEMORY,
    TASK_MAINTENANCE_RETENTION_SWEEP,
    TASK_ORG_DELETE_ORGANIZATION,
    TASK_RECONCILE_IDEMPOTENCY,
    TASK_RECONCILE_USAGE_ACTUALS,
)

_EXPECTED_ROUTES = {
    TASK_EXTRACT_SESSION_MEMORIES: "extraction",
    TASK_MAINTENANCE_RETENTION_SWEEP: "maintenance",
    TASK_RECONCILE_IDEMPOTENCY: "maintenance",
    TASK_ORG_DELETE_ORGANIZATION: "maintenance",
    TASK_LIFECYCLE_ERASE_MEMORY: "maintenance",
    TASK_RECONCILE_USAGE_ACTUALS: "maintenance",
    TASK_BUDGET_SPENT_ROLLUP: "maintenance",
    TASK_BUDGET_RESERVATION_SWEEP: "maintenance",
    TASK_DELIVER_USAGE_EXPORT: "maintenance",
    TASK_APPLY_CAPTURE_REDACTION: "maintenance",
    TASK_DISPATCH_WORKER_ENQUEUE: "maintenance",
}
_EXPECTED_REAL_TASKS = set(_EXPECTED_ROUTES)
_EXPECTED_REGISTERED_TASK_QUEUES = _EXPECTED_ROUTES
_EXPECTED_REGISTERED_TASKS = set(_EXPECTED_REGISTERED_TASK_QUEUES)
_REMOVED_TASK_NAMES = (
    "ibex.worker.extraction.noop",
    "ibex.worker.embedding.noop",
    "ibex.worker.mcp_audit.noop",
    "ibex.worker.maintenance.noop_sweep",
    "ibex.worker.maintenance.always_fail",
    "ibex.worker.maintenance.result_probe",
)


def _test_settings() -> Settings:
    return Settings(
        broker_url="redis://localhost:6379/1",
        result_backend="redis://localhost:6379/3",
        env="development",
    )


def test_celery_app_queues() -> None:
    app = create_celery_app(_test_settings())
    queues = app.conf.task_queues
    assert queues is not None
    names = {q.name for q in queues}
    assert names == {"extraction", "embedding", "maintenance", "mcp_audit"}
    assert DEFAULT_QUEUE_NAME not in names
    assert app.conf.task_default_queue == "maintenance"
    assert app.conf.task_create_missing_queues is False
    for q in queues:
        assert isinstance(q, Queue)
        assert isinstance(q.exchange, Exchange)
        assert q.routing_key == q.name
        assert q.exchange.name == q.name
        assert not q.queue_arguments
        if q.name == "extraction":
            assert q.max_priority == EXTRACTION_MAX_PRIORITY - 1
        else:
            assert q.max_priority is None


def test_extraction_queue_priority_config() -> None:
    app = create_celery_app(_test_settings())
    assert app.conf.task_queue_max_priority == EXTRACTION_MAX_PRIORITY
    transport = app.conf.broker_transport_options or {}
    assert transport.get("priority_steps") == list(range(EXTRACTION_MAX_PRIORITY))
    assert transport.get("queue_order_strategy") == "priority"


def test_task_routes_cover_all_task_names() -> None:
    assert len(ALL_TASK_NAMES) == 11
    assert set(ALL_TASK_NAMES) == _EXPECTED_REAL_TASKS
    assert TASK_ROUTES == {
        name: {"queue": queue} for name, queue in _EXPECTED_ROUTES.items()
    }
    app = create_celery_app(_test_settings())
    for name, queue in _EXPECTED_ROUTES.items():
        assert TASK_ROUTES[name]["queue"] == queue != DEFAULT_QUEUE_NAME
        assert route_for_task(app, name) == queue
    for removed in _REMOVED_TASK_NAMES:
        assert removed not in TASK_ROUTES


def test_task_routes_no_default_queue() -> None:
    app = create_celery_app(_test_settings())
    for name in ALL_TASK_NAMES:
        queue = route_for_task(app, name)
        assert queue != DEFAULT_QUEUE_NAME


def test_registered_task_queues_match_routes() -> None:
    app = create_celery_app(_test_settings())
    for name, queue in _EXPECTED_REGISTERED_TASK_QUEUES.items():
        task = app.tasks[name]
        assert task.queue == queue, f"{name} queue mismatch"
        assert name in ALL_TASK_NAMES
        assert route_for_task(app, name) == queue


def test_default_registered_tasks_are_real_tasks_only() -> None:
    app = create_celery_app(_test_settings())
    ibex_names = {name for name in app.tasks if name.startswith("ibex.")}
    assert ibex_names == _EXPECTED_REGISTERED_TASKS
    assert ibex_names == set(ALL_TASK_NAMES)
    assert ibex_names <= set(TASK_ROUTES)
    assert registered_task_names(app) == tuple(sorted(_EXPECTED_REAL_TASKS))
    assert set(ALL_TASK_NAMES) == _EXPECTED_REAL_TASKS
    assert {name for name in celery_app.tasks if name.startswith("ibex.")} == (
        _EXPECTED_REGISTERED_TASKS
    )
    for removed in _REMOVED_TASK_NAMES:
        assert removed not in app.tasks
    assert not any(name.startswith("tests.") for name in app.tasks)
    assert not any(name.startswith("tests.") for name in celery_app.tasks)


def test_integration_probes_are_fixture_local() -> None:
    from tests.integration.task_probes import (
        TEST_FAILURE_PROBE,
        TEST_QUEUE_PROBES,
        TEST_RESULT_PROBE,
        register_integration_probes,
    )

    probe_names = {name for name, _ in TEST_QUEUE_PROBES} | {
        TEST_RESULT_PROBE,
        TEST_FAILURE_PROBE,
    }
    fixture_app = create_celery_app(_test_settings())
    register_integration_probes(fixture_app)

    assert {name for name in fixture_app.tasks if name.startswith("tests.")} == probe_names
    assert not any(name.startswith("tests.") for name in celery_app.tasks)
    assert not probe_names & set(celery_app.tasks)

    later_app = create_celery_app(_test_settings())
    assert not any(name.startswith("tests.") for name in later_app.tasks)
    assert not probe_names & set(later_app.tasks)


def test_result_policy_defaults() -> None:
    app = create_celery_app(_test_settings())
    assert app.conf.task_ignore_result is True
    assert app.conf.result_expires == 3600
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    assert app.conf.worker_concurrency == 4


def test_task_default_queue_is_not_celery_named_queue() -> None:
    """Negative guard: Celery's stock default queue name must not exist in topology."""
    app = create_celery_app(_test_settings())
    queue_names_set = {q.name for q in app.conf.task_queues or ()}
    assert DEFAULT_QUEUE_NAME not in queue_names_set
    assert app.conf.task_default_queue != DEFAULT_QUEUE_NAME
    assert app.conf.task_create_missing_queues is False
