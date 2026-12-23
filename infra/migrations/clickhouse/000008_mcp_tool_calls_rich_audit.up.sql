-- GAP-009: durable rich-field MCP tool-call audit for ibex.mcp_tool_calls.
-- Additive columns only, with defaults, so existing writers that insert the
-- original metadata-only columns (services/mcp-memory) keep working.
-- Never add content, prompt, argument, or result columns here.
ALTER TABLE ibex.mcp_tool_calls
    ADD COLUMN IF NOT EXISTS tool_version LowCardinality(String) DEFAULT '',
    ADD COLUMN IF NOT EXISTS descriptor_hash String DEFAULT '',
    ADD COLUMN IF NOT EXISTS scope LowCardinality(String) DEFAULT '',
    ADD COLUMN IF NOT EXISTS scope_ok Bool DEFAULT false,
    ADD COLUMN IF NOT EXISTS decision LowCardinality(String) DEFAULT '',
    ADD COLUMN IF NOT EXISTS principal_id String DEFAULT '',
    ADD COLUMN IF NOT EXISTS token_id String DEFAULT '',
    ADD COLUMN IF NOT EXISTS policy_source LowCardinality(String) DEFAULT '',
    ADD COLUMN IF NOT EXISTS policy_snapshot_id String DEFAULT '',
    ADD COLUMN IF NOT EXISTS policy_snapshot_digest String DEFAULT '',
    ADD COLUMN IF NOT EXISTS policy_epoch Int64 DEFAULT 0;
