"""Celery application factory, queue topology, and beat schedule."""

from __future__ import annotations

from celery import Celery
from celery.schedules import schedule
from kombu import Exchange, Queue

from app.config import Settings, get_settings, queue_names
from app.logging import configure_logging
from app.task_names import (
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

EXTRACTION_MAX_PRIORITY = 10

TASK_ROUTES: dict[str, dict[str, str]] = {
    TASK_EXTRACT_SESSION_MEMORIES: {"queue": "extraction"},
    TASK_MAINTENANCE_RETENTION_SWEEP: {"queue": "maintenance"},
    TASK_RECONCILE_IDEMPOTENCY: {"queue": "maintenance"},
    TASK_ORG_DELETE_ORGANIZATION: {"queue": "maintenance"},
    TASK_LIFECYCLE_ERASE_MEMORY: {"queue": "maintenance"},
    TASK_RECONCILE_USAGE_ACTUALS: {"queue": "maintenance"},
    TASK_BUDGET_SPENT_ROLLUP: {"queue": "maintenance"},
    TASK_BUDGET_RESERVATION_SWEEP: {"queue": "maintenance"},
    TASK_DELIVER_USAGE_EXPORT: {"queue": "maintenance"},
    TASK_APPLY_CAPTURE_REDACTION: {"queue": "maintenance"},
    TASK_DISPATCH_WORKER_ENQUEUE: {"queue": "maintenance"},
}

DEFAULT_QUEUE_NAME = "celery"


def _build_task_queues() -> tuple[Queue, ...]:
    queues: list[Queue] = []
    for name in queue_names():
        exchange = Exchange(name, type="direct")
        max_priority = EXTRACTION_MAX_PRIORITY - 1 if name == "extraction" else None
        queues.append(
            Queue(
                name,
                exchange,
                routing_key=name,
                max_priority=max_priority,
            )
        )
    return tuple(queues)


_BEAT_TASKS: tuple[tuple[str, str], ...] = (
    ("reconcile-usage-actuals", TASK_RECONCILE_USAGE_ACTUALS),
    ("budget-spent-rollup", TASK_BUDGET_SPENT_ROLLUP),
    ("budget-reservation-sweep", TASK_BUDGET_RESERVATION_SWEEP),
    ("usage-export-delivery", TASK_DELIVER_USAGE_EXPORT),
    ("worker-enqueue-dispatch", TASK_DISPATCH_WORKER_ENQUEUE),
    # Same cadence as the reservation reaper: an undelivered erasure is
    # work that has to converge, and a slower beat only delays the retry
    # the outbox row already scheduled for itself.
    # Retention is a window, not a deadline: a slow beat only delays
    # the scrub, and the sweep is idempotent, so the shared cadence is
    # enough. It runs on every deployment, including one with no
    # ClickHouse DSN (the Postgres windows still apply).
    ("retention-sweep", TASK_MAINTENANCE_RETENTION_SWEEP),
    ("reconcile-idempotency", TASK_RECONCILE_IDEMPOTENCY),
    ("lifecycle-erase-memory", TASK_LIFECYCLE_ERASE_MEMORY),
)


def _beat_schedule(seconds: float) -> dict[str, dict[str, object]]:
    return {
        name: {
            "task": task,
            "schedule": schedule(run_every=seconds),
            "options": {"queue": "maintenance"},
        }
        for name, task in _BEAT_TASKS
    }


def _celery_conf(cfg: Settings) -> dict[str, object]:
    return {
        "broker_url": cfg.resolved_broker_url,
        "result_backend": cfg.resolved_result_backend,
        "task_serializer": "json",
        "result_serializer": "json",
        "accept_content": ["json"],
        "task_ignore_result": True,
        "result_expires": cfg.result_expires_seconds,
        "task_acks_late": True,
        "task_reject_on_worker_lost": True,
        "worker_concurrency": cfg.worker_concurrency,
        "worker_prefetch_multiplier": cfg.worker_prefetch_multiplier,
        "worker_max_tasks_per_child": cfg.worker_max_tasks_per_child,
        "worker_hostname": cfg.worker_hostname,
        "task_queues": _build_task_queues(),
        "task_routes": TASK_ROUTES,
        "task_default_queue": "maintenance",
        "task_create_missing_queues": False,
        "broker_transport_options": {
            "priority_steps": list(range(EXTRACTION_MAX_PRIORITY)),
            "queue_order_strategy": "priority",
        },
        "task_queue_max_priority": EXTRACTION_MAX_PRIORITY,
        "beat_schedule": _beat_schedule(cfg.maintenance_beat_seconds),
        "imports": ("app.tasks",),
    }


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Build a configured Celery app (broker, queues, routes, beat)."""
    configure_logging()
    cfg = settings or get_settings()
    celery = Celery("ibex_worker")
    celery.conf.update(_celery_conf(cfg))
    celery.set_default()
    return celery


def registered_task_names(celery_app: Celery) -> tuple[str, ...]:
    """Return sorted registered Ibex task names (excluding Celery builtins)."""
    return tuple(sorted(name for name in celery_app.tasks if name.startswith("ibex.")))


def route_for_task(celery_app: Celery, task_name: str) -> str:
    """Resolve the queue a task name routes to (raises if unmapped)."""
    routes = celery_app.conf.task_routes or {}
    entry = routes.get(task_name)
    if entry is None:
        msg = f"no route for task {task_name!r}"
        raise KeyError(msg)
    queue = entry.get("queue")
    if not queue:
        msg = f"route for {task_name!r} missing queue"
        raise KeyError(msg)
    return str(queue)


celery_app = create_celery_app()

# Register task modules (decorators bind to celery_app above).
import app.observability  # registers worker_ready, task_failure, metrics
import app.task_lifecycle
import app.tasks  # noqa: F401
