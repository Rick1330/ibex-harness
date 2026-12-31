-- RQ3 / #1148 / ADR-0108: partial index for the managed per-agent memory
-- token sweep and lookup added by 000103.
--
-- Single statement on purpose: golang-migrate sends one file through one
-- ExecContext, and a multi-statement string is an implicit transaction, in
-- which CREATE INDEX CONCURRENTLY is illegal (same pattern as 000066/000071).
-- CONCURRENTLY keeps token writes unblocked; a failed build leaves an INVALID
-- index — drop it and rerun this migration.
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_tokens_agent_memory_managed
    ON ibex_core.tokens (org_id, agent_id)
    WHERE type = 'service_token'
      AND name = 'memory-agent-service'
      AND is_revoked = false;
