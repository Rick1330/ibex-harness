-- GAP-001 follow-up: index the retention ledger predicate.
--
-- ibex_core.retention_delete_finalized_idempotency (000076, hold-aware since
-- 000084) deletes exactly the rows that are state = 'finalized' and older than
-- the cutoff, so this partial index on updated_at carries the state predicate
-- in its definition and the sweep reads the matching rows in window order
-- instead of scanning the ledger.
--
-- The build is plain CREATE INDEX, not CONCURRENTLY: migrations run in a
-- maintenance window with no live traffic (ADR-0098), so the brief write lock
-- on idempotency_ledger is acceptable and the non-transactional CONCURRENTLY
-- form, which cannot run inside the migration transaction, is not needed.
--
-- This is an index only: it changes no RLS policy, no table grant, and no
-- function body.

CREATE INDEX IF NOT EXISTS idx_idempotency_ledger_finalized_updated
    ON ibex_core.idempotency_ledger (updated_at)
    WHERE state = 'finalized';
