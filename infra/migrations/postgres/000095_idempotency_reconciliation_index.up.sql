-- GAP-001 follow-up: partial index for due reconciling ledger rows.
--
-- The reconciliation worker selects rows where state = 'reconciling' and
-- reconcile_next_attempt_at is due, so this partial index carries the state
-- predicate in its definition and serves the due-row scan in next-attempt
-- order instead of scanning the ledger.
--
-- Single statement on purpose: golang-migrate sends one file through one
-- ExecContext, and a multi-statement string is an implicit transaction, in
-- which CREATE INDEX CONCURRENTLY is illegal. It is CONCURRENTLY so the build
-- does not block idempotency_ledger writes; a failed build leaves an INVALID
-- index — drop and retry, or rely on 000096 to refuse it.
--
-- This is an index only: it changes no RLS policy, no table grant, and no
-- function body.

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_idempotency_ledger_reconcile_due
    ON ibex_core.idempotency_ledger (reconcile_next_attempt_at)
    WHERE state = 'reconciling';
