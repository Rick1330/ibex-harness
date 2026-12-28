-- A down must not raise before the index cleanup. 000086 changes no state; its
-- down drops the index it guarded so the next `migrate up` (000085) rebuilds a
-- fresh, valid one. 000085's down is idempotent and will find it already gone.
DROP INDEX CONCURRENTLY IF EXISTS ibex_core.idx_idempotency_ledger_finalized_updated;
