-- GAP-001 follow-up: index the retention ledger predicate.
--
-- ibex_core.retention_delete_finalized_idempotency (000076, hold-aware since
-- 000084) deletes exactly the rows that are state = 'finalized' and older than
-- the cutoff, so this partial index on updated_at carries the state predicate
-- in its definition and the sweep reads the matching rows in window order
-- instead of scanning the ledger.
--
-- Single statement on purpose: golang-migrate sends one file through one
-- ExecContext, and a multi-statement string is an implicit transaction, in
-- which CREATE INDEX CONCURRENTLY is illegal. It is CONCURRENTLY so the build
-- does not block idempotency_ledger writes; a failed build leaves an INVALID
-- index — drop and retry.
--
-- This is an index only: it changes no RLS policy, no table grant, and no
-- function body.

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_idempotency_ledger_finalized_updated
    ON ibex_core.idempotency_ledger (updated_at)
    WHERE state = 'finalized';
