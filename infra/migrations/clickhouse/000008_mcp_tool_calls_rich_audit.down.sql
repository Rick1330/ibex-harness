ALTER TABLE ibex.mcp_tool_calls
    DROP COLUMN IF EXISTS tool_version,
    DROP COLUMN IF EXISTS descriptor_hash,
    DROP COLUMN IF EXISTS scope,
    DROP COLUMN IF EXISTS scope_ok,
    DROP COLUMN IF EXISTS decision,
    DROP COLUMN IF EXISTS principal_id,
    DROP COLUMN IF EXISTS token_id,
    DROP COLUMN IF EXISTS policy_source,
    DROP COLUMN IF EXISTS policy_snapshot_id,
    DROP COLUMN IF EXISTS policy_snapshot_digest,
    DROP COLUMN IF EXISTS policy_epoch;
