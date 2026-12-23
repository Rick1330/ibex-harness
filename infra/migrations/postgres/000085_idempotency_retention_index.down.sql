-- Dev/rollback only. Production migrations are forward-only (ADR-0098).
--
-- Drops exactly the index 000085 created; the ledger table, its RLS policies,
-- and its grants pre-date 000085 and are untouched.

DROP INDEX IF EXISTS ibex_core.idx_idempotency_ledger_finalized_updated;
