-- Dev/rollback only. Production migrations are forward-only (ADR-0098).
--
-- Drops exactly the index 000091 created; the outbox table, its RLS policies,
-- and its grants pre-date 000091 and are untouched.
--
-- CONCURRENTLY for the same single-statement reason as the up migration.

DROP INDEX CONCURRENTLY IF EXISTS ibex_core.idx_evidence_outbox_cleanup_pending;
