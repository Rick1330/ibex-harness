"""Stable Celery task names (shared by routing, tests, registry, and future proxy enqueue)."""

TASK_EXTRACT_SESSION_MEMORIES = "ibex.worker.extraction.extract_session_memories"
TASK_MAINTENANCE_RETENTION_SWEEP = "ibex.worker.maintenance.retention_sweep"
TASK_RECONCILE_IDEMPOTENCY = "ibex.worker.maintenance.reconcile_idempotency"
TASK_ORG_DELETE_ORGANIZATION = "ibex.worker.org.delete_organization"
TASK_LIFECYCLE_ERASE_MEMORY = "ibex.worker.lifecycle.erase_memory"
TASK_RECONCILE_USAGE_ACTUALS = "ibex.worker.billing.reconcile_usage_actuals"
TASK_BUDGET_SPENT_ROLLUP = "ibex.worker.billing.budget_spent_rollup"
TASK_BUDGET_RESERVATION_SWEEP = "ibex.worker.billing.budget_reservation_sweep"
TASK_DELIVER_USAGE_EXPORT = "ibex.worker.billing.deliver_usage_export"
TASK_APPLY_CAPTURE_REDACTION = "ibex.privacy.apply_capture_redaction"
TASK_DISPATCH_WORKER_ENQUEUE = "ibex.worker.extraction.dispatch_worker_enqueue"

ALL_TASK_NAMES: tuple[str, ...] = (
    TASK_EXTRACT_SESSION_MEMORIES,
    TASK_MAINTENANCE_RETENTION_SWEEP,
    TASK_RECONCILE_IDEMPOTENCY,
    TASK_ORG_DELETE_ORGANIZATION,
    TASK_LIFECYCLE_ERASE_MEMORY,
    TASK_RECONCILE_USAGE_ACTUALS,
    TASK_BUDGET_SPENT_ROLLUP,
    TASK_BUDGET_RESERVATION_SWEEP,
    TASK_DELIVER_USAGE_EXPORT,
    TASK_APPLY_CAPTURE_REDACTION,
    TASK_DISPATCH_WORKER_ENQUEUE,
)
