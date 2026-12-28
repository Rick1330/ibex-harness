-- RQ3 residual for #1148: bootstrap-managed per-agent memory service tokens.
--
-- Merge order: this migration must apply after 000087 from #1576. Do not merge
-- this branch before 000087 is on main; if another migration lands ahead of
-- publish, renumber this pair and its bootstrapDefiners entry together.
--
-- `bootstrap_upsert_service_token` manages one `type = 'service_token'` /
-- `name = 'memory-service'` row per organization. Multi-agent deployments need
-- one scoped memory credential per agent, bound to that agent so a token for
-- agent A cannot be used for agent B. This migration adds the per-agent
-- reconcile definer the bootstrap command calls when the operator supplies
-- `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`:
--
--   outcome          meaning
--   ---------------  -----------------------------------------------------
--   inserted         no managed row existed; one was created
--   updated          the managed row was re-bound to the new hash/prefix
--   org_missing      organization does not exist or is soft-deleted
--   agent_invalid    agent is not an active, non-deleted agent of the org
--   prefix_conflict  another token row already carries this prefix
--   revoked_refused  the managed row is revoked and must not be resurrected
--
-- The function is owned by `ibex_service`, is SECURITY DEFINER with a pinned
-- search_path, and is executable by `ibex_bootstrap` only, matching the other
-- bootstrap definers in 000069.
--
-- Residual capability: a stolen `ibex_bootstrap` login can mint mask-3
-- memory tokens (`MemoryRead|MemoryWrite`) for any active agent in any
-- organization whose ids it knows, just as the bootstrap definer can create
-- tenants or write the organization's managed service row. It cannot write
-- PATs, legacy `memory-service` rows, arbitrary token names, or masks other
-- than 3; it cannot resurrect a revoked row for the target `(org, agent)`; and
-- the duplicate sweep is scoped to the same `(org, agent)`, so it cannot revoke
-- another agent's managed row. The login is a one-shot installation credential
-- and is never given to a long-running service.

SET LOCAL lock_timeout = '5s';

CREATE OR REPLACE FUNCTION ibex_core.bootstrap_upsert_agent_service_token(
    p_org_id      uuid,
    p_agent_id    uuid,
    p_hash        text,
    p_prefix      text,
    p_permissions bigint
) RETURNS TABLE (
    outcome  text,
    token_id uuid
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    -- permissions.MemoryRead | permissions.MemoryWrite, the only mask this
    -- definer may write.
    c_service_token_permissions constant bigint := 3;
    c_token_type                constant text := 'service_token';
    c_token_name                constant text := 'memory-agent-service';
    c_check_violation           constant text := 'check_violation';
    c_invalid_parameter         constant text := 'invalid_parameter_value';
    v_token_id uuid;
    v_agent_id uuid;
    v_revoked  boolean;
BEGIN
    IF p_permissions IS DISTINCT FROM c_service_token_permissions THEN
        RAISE EXCEPTION
            'bootstrap_upsert_agent_service_token: permissions % is not the memory-agent-service grant %; this function writes that mask only',
            p_permissions, c_service_token_permissions
            USING ERRCODE = c_check_violation;
    END IF;

    IF p_hash IS NULL OR p_hash = '' OR p_prefix IS NULL OR p_prefix = '' THEN
        RAISE EXCEPTION
            'bootstrap_upsert_agent_service_token: hash and prefix must be non-empty'
            USING ERRCODE = c_invalid_parameter;
    END IF;

    -- Lock order: org advisory, then prefix advisory, then the agent row
    -- FOR SHARE. The agent row lock mirrors repository lockActiveTokenAgent:
    -- archive/delete updates the agents row (exclusive) before revoking that
    -- agent's tokens, so it serializes with this definer. If the archive/delete
    -- commits first, the re-evaluated FOR SHARE predicate sees the row is no
    -- longer active and returns agent_invalid; if this definer locks first, the
    -- archive waits until the token insert commits and then revokes it in the
    -- same transaction. No cycle: the archive does not take the org/prefix
    -- advisory locks, and this body touches no token row until the agent share
    -- lock is held.
    PERFORM pg_advisory_xact_lock(hashtext(p_org_id::text));
    PERFORM pg_advisory_xact_lock(hashtext(p_prefix));

    IF NOT EXISTS (
        SELECT 1
          FROM ibex_core.organizations o
         WHERE o.id = p_org_id
           AND o.deleted_at IS NULL
    ) THEN
        RETURN QUERY SELECT 'org_missing'::text, NULL::uuid;
        RETURN;
    END IF;

    SELECT a.id
      INTO v_agent_id
      FROM ibex_core.agents a
     WHERE a.id = p_agent_id
       AND a.org_id = p_org_id
       AND a.status = 'active'
       AND a.deleted_at IS NULL
     FOR SHARE;

    IF NOT FOUND THEN
        RETURN QUERY SELECT 'agent_invalid'::text, NULL::uuid;
        RETURN;
    END IF;

    -- The managed row for this agent: an active row wins over a revoked one so
    -- a stray revoked duplicate cannot mask the live row; otherwise the oldest
    -- row is used so a revoked row is still found and refused.
    SELECT t.id, t.is_revoked
      INTO v_token_id, v_revoked
      FROM ibex_core.tokens t
     WHERE t.org_id = p_org_id
       AND t.agent_id = p_agent_id
       AND t.type = c_token_type
       AND t.name = c_token_name
     ORDER BY t.is_revoked ASC, t.created_at, t.id
     LIMIT 1;

    IF NOT FOUND THEN
        IF EXISTS (
            SELECT 1 FROM ibex_core.tokens t WHERE t.prefix = p_prefix
        ) THEN
            RETURN QUERY SELECT 'prefix_conflict'::text, NULL::uuid;
            RETURN;
        END IF;

        INSERT INTO ibex_core.tokens
            (id, org_id, user_id, agent_id, type, hash, prefix, name,
             permissions, is_revoked, expires_at)
        VALUES
            (gen_random_uuid(), p_org_id, NULL, p_agent_id, c_token_type,
             p_hash, p_prefix, c_token_name, c_service_token_permissions,
             false, NULL)
        RETURNING id INTO v_token_id;

        RETURN QUERY SELECT 'inserted'::text, v_token_id;
        RETURN;
    END IF;

    IF v_revoked THEN
        RETURN QUERY SELECT 'revoked_refused'::text, v_token_id;
        RETURN;
    END IF;

    IF EXISTS (
        SELECT 1
          FROM ibex_core.tokens t
         WHERE t.prefix = p_prefix
           AND t.id <> v_token_id
    ) THEN
        RETURN QUERY SELECT 'prefix_conflict'::text, NULL::uuid;
        RETURN;
    END IF;

    UPDATE ibex_core.tokens
       SET hash = p_hash,
           prefix = p_prefix,
           permissions = c_service_token_permissions,
           user_id = NULL,
           agent_id = p_agent_id,
           expires_at = NULL,
           updated_at = NOW()
     WHERE id = v_token_id
       AND org_id = p_org_id;

    -- Disable any later managed row for this same agent only.
    UPDATE ibex_core.tokens
       SET is_revoked = true,
           revoked_at = NOW(),
           revoke_reason = 'duplicate memory-agent-service row',
           updated_at = NOW()
     WHERE org_id = p_org_id
       AND agent_id = p_agent_id
       AND type = c_token_type
       AND name = c_token_name
       AND id <> v_token_id
       AND NOT is_revoked;

    RETURN QUERY SELECT 'updated'::text, v_token_id;
END;
$$;

ALTER FUNCTION ibex_core.bootstrap_upsert_agent_service_token(uuid, uuid, text, text, bigint) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.bootstrap_upsert_agent_service_token(uuid, uuid, text, text, bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ibex_core.bootstrap_upsert_agent_service_token(uuid, uuid, text, text, bigint) TO ibex_bootstrap;

-- DELIBERATE, do not remove: measured on PostgreSQL 16, `SELECT ... FOR SHARE`
-- on ibex_core.agents requires UPDATE privilege on at least one column of the
-- locked table (the same reason 000069 grants UPDATE (id) on organizations for
-- FOR UPDATE) and never writes that column. `id` is already SELECT-granted by
-- 000069; the FOR SHARE lock serializes this definer against agent archive or
-- delete, which update the agents row before revoking its tokens.
GRANT UPDATE (id) ON ibex_core.agents TO ibex_service;

-- The migration connection is reused for later steps: do not leak the
-- five-second lock budget past this file (000082 does the same).
RESET lock_timeout;
