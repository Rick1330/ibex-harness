-- GAP-011 relay projection cleanup backlog index.
--
-- 000090 counts evidence_outbox rows where projection_cleanup_pending is
-- TRUE. This partial index on org_id carries the predicate in its definition,
-- so the count reads only the matching pending rows per tenant instead of
-- scanning the outbox.
--
-- Single statement on purpose: golang-migrate sends one file through one
-- ExecContext, and a multi-statement string is an implicit transaction, in
-- which CREATE INDEX CONCURRENTLY is illegal. It is CONCURRENTLY so the build
-- does not block evidence_outbox writes; a failed build leaves an INVALID
-- index — drop and retry, or rely on 000092 to refuse it.
--
-- This is an index only: it changes no RLS policy, no table grant, and no
-- function body.

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_evidence_outbox_cleanup_pending
    ON ibex_core.evidence_outbox (org_id)
    WHERE projection_cleanup_pending;
