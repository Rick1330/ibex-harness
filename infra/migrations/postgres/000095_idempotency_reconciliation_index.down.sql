-- Dev/rollback only. Production migrations are forward-only (ADR-0098).
--
-- Drops exactly the index 000095 created; the ledger table, its RLS policies,
-- its grants, and the reconciliation columns pre-date 000095 and are untouched.
--
-- CONCURRENTLY for the same single-statement reason as the up migration.

DROP INDEX CONCURRENTLY IF EXISTS ibex_core.idx_idempotency_ledger_reconcile_due;
