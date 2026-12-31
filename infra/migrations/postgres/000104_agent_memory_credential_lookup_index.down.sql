-- Dev/rollback only. Production migrations are forward-only (ADR-0098).
--
-- Single statement for CONCURRENTLY, like the up (same pattern as 000066).
DROP INDEX CONCURRENTLY IF EXISTS ibex_core.idx_tokens_agent_memory_managed;
