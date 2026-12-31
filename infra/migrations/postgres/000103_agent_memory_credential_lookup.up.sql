-- RQ3 / #1148 / ADR-0108: DB-distributed per-agent memory credentials.
--
-- The context assembly service resolves a per-(org, agent) memory credential
-- from a sealed row in `ibex_core.agent_memory_credentials` instead of an
-- environment map. The table stores only ciphertext and a wrapped DEK; no
-- plaintext token or key material is ever written here.
--
-- Contents:
--   1. `ibex_context` capability login: LOGIN, no memberships, no table grants,
--      USAGE on ibex_core and EXECUTE on lookup_agent_memory_credential only.
--   2. `ibex_core.agent_memory_credentials` sealed credential table, RLS and
--      grants (ibex_service is the definer owner; ibex_purge may delete rows
--      for one org and read only org_id).
--   3. Four SECURITY DEFINER functions owned by ibex_service:
--        bootstrap_upsert_agent_memory_token          (ibex_bootstrap)
--        bootstrap_upsert_agent_memory_credential     (ibex_bootstrap)
--        bootstrap_reconcile_agent_memory_credentials (ibex_bootstrap)
--        lookup_agent_memory_credential               (ibex_context, ibex_worker)
--
-- The partial tokens index for the managed per-agent token lookup is in
-- 000104 so it can be built CONCURRENTLY outside this migration transaction.
--
-- Migration numbers: 000102 is reserved by another branch; this pair is 000103.

SET LOCAL lock_timeout = '5s';

-- ================================================================
-- 1. Capability login: ibex_context
-- ================================================================
-- The role is created inert (no password, CONNECTION LIMIT 0); `migrate
-- provision` is its only credential writer. NOINHERIT means it cannot carry
-- any assumed identity without an explicit SET ROLE, and it is granted no
-- membership at all. A pre-existing role with privileged attributes or any
-- membership edge is foreign: refuse rather than normalise it silently.
DO $$
DECLARE
    context_invalid boolean;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_context') THEN -- NOSONAR: ALTER ROLE attributes cannot be parameterised; the role restates the capability attribute set deliberately
        CREATE ROLE ibex_context LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT CONNECTION LIMIT 0;
    ELSE
        SELECT (
            r.rolsuper OR r.rolbypassrls OR r.rolcreatedb OR r.rolcreaterole
            OR NOT r.rolcanlogin OR r.rolinherit
            OR EXISTS (
                SELECT 1
                  FROM pg_auth_members m
                 WHERE m.member = r.oid OR m.roleid = r.oid
            )
        )
          INTO context_invalid
          FROM pg_roles r
         WHERE r.rolname = 'ibex_context';

        IF context_invalid THEN
            RAISE EXCEPTION
                'ibex_context pre-exists with privileged attributes or role memberships outside the capability role model; revoke its memberships and drop the foreign role, then re-run the migration'
                USING ERRCODE = 'insufficient_privilege';
        END IF;

        ALTER ROLE ibex_context LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
    END IF;
END
$$;

-- Explicit denials in both directions. Absence is not a control: a future GRANT
-- must not turn the context login into another capability identity, or let a
-- tenant identity assume the context login.
REVOKE ibex_service, ibex_purge, ibex_app, ibex_runtime, ibex_worker,
       ibex_bootstrap, ibex_auth, ibex_evidence_relay, ibex_erasure,
       ibex_usage_export, ibex_idempotency_reconcile
    FROM ibex_context;
REVOKE ibex_context
    FROM ibex_app, ibex_runtime, ibex_worker, ibex_bootstrap, ibex_auth,
         ibex_service, ibex_purge, ibex_evidence_relay, ibex_erasure,
         ibex_usage_export, ibex_idempotency_reconcile;

-- Needed to resolve the schema-qualified lookup function as the login. No table
-- grant: the only read path is the SECURITY DEFINER lookup below.
GRANT USAGE ON SCHEMA ibex_core TO ibex_context;

COMMENT ON ROLE ibex_context IS
    'Capability login for the context assembly service: EXECUTE on lookup_agent_memory_credential only; no table grants, no memberships.';

-- ================================================================
-- 2. Sealed credential table
-- ================================================================
CREATE TABLE ibex_core.agent_memory_credentials (
    token_id    UUID PRIMARY KEY
                REFERENCES ibex_core.tokens(id) ON DELETE CASCADE,
    org_id      UUID NOT NULL
                REFERENCES ibex_core.organizations(id) ON DELETE CASCADE,
    agent_id    UUID NOT NULL,
    key_id      TEXT NOT NULL
                CHECK (length(key_id) BETWEEN 1 AND 64
                       AND key_id ~ '^[a-z0-9][a-z0-9._-]*$'),
    wrapped_dek BYTEA NOT NULL
                CHECK (octet_length(wrapped_dek) = 60),
    ciphertext  BYTEA NOT NULL
                CHECK (octet_length(ciphertext) BETWEEN 29 AND 512),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT agent_memory_credentials_org_agent_unique UNIQUE (org_id, agent_id),
    CONSTRAINT agent_memory_credentials_agent_org_fk
        FOREIGN KEY (agent_id, org_id)
        REFERENCES ibex_core.agents (id, org_id)
        ON DELETE CASCADE
);

-- The unique (org_id, agent_id) constraint already provides an org_id-leading
-- index for the org-scoped purge sweep, and token_id is the primary key. No
-- further index is needed.

CREATE TRIGGER agent_memory_credentials_updated_at
    BEFORE UPDATE ON ibex_core.agent_memory_credentials
    FOR EACH ROW EXECUTE FUNCTION ibex_core.set_updated_at();

ALTER TABLE ibex_core.agent_memory_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.agent_memory_credentials FORCE ROW LEVEL SECURITY;

CREATE POLICY agent_memory_credentials_isolation
    ON ibex_core.agent_memory_credentials
    USING (ibex_core.rls_org_visible(org_id))
    WITH CHECK (ibex_core.rls_org_visible(org_id));

COMMENT ON TABLE ibex_core.agent_memory_credentials IS
    'Per-(org, agent) sealed memory credentials (ADR-0108): wrapped DEK and ciphertext only, never plaintext; one row per managed memory-agent-service token.';

-- The definer owner holds the table privileges. Capability logins reach the
-- table only through the SECURITY DEFINER functions below; the org-deletion
-- saga deletes by org_id under the org GUC and never reads sealed columns.
REVOKE ALL ON TABLE ibex_core.agent_memory_credentials FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON ibex_core.agent_memory_credentials TO ibex_service;
GRANT SELECT (org_id), DELETE ON ibex_core.agent_memory_credentials TO ibex_purge;

-- ================================================================
-- 3a. bootstrap_upsert_agent_memory_token
-- ================================================================
-- Reconciles the managed per-agent token row: one active
-- type='service_token'/name='memory-agent-service' row per (org, agent), with
-- user_id NULL and permissions 3. It writes no sealed credential; the sealed
-- row is written separately by bootstrap_upsert_agent_memory_credential once
-- the token id exists.
--
-- Outcomes:
--   inserted         no managed row existed; one was created
--   updated          the managed row was re-bound to the new hash/prefix
--   org_missing      organization does not exist, is not active, or is soft-deleted
--   agent_invalid    agent is missing or belongs to another organization
--   agent_inactive   agent exists in the org but is archived, soft-deleted,
--                    paused, or suspended
--   prefix_conflict  another token row already carries this prefix
--   revoked_refused  the managed row is revoked and must not be resurrected
--
-- On agent_inactive the function returns the existing managed token id when
-- one exists. For an archived or soft-deleted agent the active managed row for
-- (org, agent) is revoked with a fixed reason and its sealed credential rows are
-- deleted. For a paused or suspended agent the managed token and sealed row
-- are left intact so reactivation resolves the same credential; lookups still
-- return zero rows because lookup_agent_memory_credential requires an active
-- agent. On revoked_refused the sealed row for the revoked managed token is
-- deleted.
CREATE OR REPLACE FUNCTION ibex_core.bootstrap_upsert_agent_memory_token(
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
    c_permissions     constant bigint := 3;
    c_token_type      constant text := 'service_token';
    c_token_name      constant text := 'memory-agent-service';
    c_inactive_reason constant text := 'agent inactive at bootstrap reconcile';
    v_token_id        uuid;
    v_revoked         boolean;
    v_agent_status    text;
    v_agent_deleted   timestamptz;
BEGIN
    IF p_permissions IS DISTINCT FROM c_permissions THEN
        RAISE EXCEPTION
            'bootstrap_upsert_agent_memory_token: permissions is not the memory-agent-service grant; this function writes that mask only'
            USING ERRCODE = 'check_violation';
    END IF;

    IF p_hash IS NULL OR p_hash = '' OR p_prefix IS NULL OR p_prefix = '' THEN
        RAISE EXCEPTION
            'bootstrap_upsert_agent_memory_token: hash and prefix must be non-empty'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    IF p_org_id IS NULL THEN
        RETURN QUERY SELECT 'org_missing'::text, NULL::uuid;
        RETURN;
    END IF;

    -- Lock order: org advisory, then prefix advisory, then the agent row
    -- FOR SHARE, matching 000088 so the two bootstrap definers cannot deadlock.
    PERFORM pg_advisory_xact_lock(hashtext(p_org_id::text));
    PERFORM pg_advisory_xact_lock(hashtext(p_prefix));

    IF NOT EXISTS (
        SELECT 1
          FROM ibex_core.organizations o
         WHERE o.id = p_org_id
           AND o.deleted_at IS NULL
           AND o.status = 'active'
    ) THEN
        RETURN QUERY SELECT 'org_missing'::text, NULL::uuid;
        RETURN;
    END IF;

    SELECT a.status, a.deleted_at
      INTO v_agent_status, v_agent_deleted
      FROM ibex_core.agents a
     WHERE a.id = p_agent_id
       AND a.org_id = p_org_id
     FOR SHARE;

    IF NOT FOUND THEN
        RETURN QUERY SELECT 'agent_invalid'::text, NULL::uuid;
        RETURN;
    END IF;

    -- The managed row for this agent: an active row wins over a revoked one.
    SELECT t.id, t.is_revoked
      INTO v_token_id, v_revoked
      FROM ibex_core.tokens t
     WHERE t.org_id = p_org_id
       AND t.agent_id = p_agent_id
       AND t.type = c_token_type
       AND t.name = c_token_name
     ORDER BY t.is_revoked ASC, t.created_at, t.id
     LIMIT 1;

    IF v_agent_deleted IS NOT NULL OR v_agent_status = 'archived' THEN
        UPDATE ibex_core.tokens t
           SET is_revoked = true,
               revoked_at = NOW(),
               revoke_reason = c_inactive_reason,
               updated_at = NOW()
         WHERE t.org_id = p_org_id
           AND t.agent_id = p_agent_id
           AND t.type = c_token_type
           AND t.name = c_token_name
           AND NOT t.is_revoked;

        DELETE FROM ibex_core.agent_memory_credentials c
         WHERE c.org_id = p_org_id
           AND c.agent_id = p_agent_id
           AND c.token_id IN (
               SELECT t.id
                 FROM ibex_core.tokens t
                WHERE t.org_id = p_org_id
                  AND t.agent_id = p_agent_id
                  AND t.type = c_token_type
                  AND t.name = c_token_name
           );

        RETURN QUERY SELECT 'agent_inactive'::text, v_token_id;
        RETURN;
    END IF;

    -- Paused and suspended agents keep their managed token and sealed row;
    -- reactivation then resolves the same credential.
    IF v_agent_status IS DISTINCT FROM 'active' THEN
        RETURN QUERY SELECT 'agent_inactive'::text, v_token_id;
        RETURN;
    END IF;

    IF v_token_id IS NULL THEN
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
             p_hash, p_prefix, c_token_name, c_permissions, false, NULL)
        RETURNING id INTO v_token_id;

        RETURN QUERY SELECT 'inserted'::text, v_token_id;
        RETURN;
    END IF;

    IF v_revoked THEN
        DELETE FROM ibex_core.agent_memory_credentials c
         WHERE c.token_id = v_token_id;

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
           permissions = c_permissions,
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

    DELETE FROM ibex_core.agent_memory_credentials c
     WHERE c.org_id = p_org_id
       AND c.agent_id = p_agent_id
       AND c.token_id <> v_token_id;

    RETURN QUERY SELECT 'updated'::text, v_token_id;
END;
$$;

ALTER FUNCTION ibex_core.bootstrap_upsert_agent_memory_token(uuid, uuid, text, text, bigint) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.bootstrap_upsert_agent_memory_token(uuid, uuid, text, text, bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ibex_core.bootstrap_upsert_agent_memory_token(uuid, uuid, text, text, bigint) TO ibex_bootstrap;

-- DELIBERATE, do not remove: SELECT ... FOR SHARE on ibex_core.agents needs an
-- UPDATE privilege on one column (measured on PostgreSQL 16; same reason as
-- 000069/000088). Already granted by 000088, restated so this migration's
-- dependency is explicit.
GRANT UPDATE (id) ON ibex_core.agents TO ibex_service;

-- ================================================================
-- 3b. bootstrap_upsert_agent_memory_credential
-- ================================================================
-- Writes the sealed credential row for one managed token. The token row must
-- be the exact active, unexpired managed memory-agent-service token for an
-- active agent in an active, non-deleted organization. Any stale sealed row
-- for the same (org, agent) with a different token id is deleted first; the
-- sealed row is keyed by token_id and upserted. Refusals write nothing; an
-- inactive agent (including paused or suspended) returns agent_inactive and
-- leaves any existing sealed row untouched.
CREATE OR REPLACE FUNCTION ibex_core.bootstrap_upsert_agent_memory_credential(
    p_token_id    uuid,
    p_org_id      uuid,
    p_agent_id    uuid,
    p_key_id      text,
    p_wrapped_dek bytea,
    p_ciphertext  bytea
) RETURNS TABLE (
    outcome              text,
    credential_token_id  uuid
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    c_token_type        constant text := 'service_token';
    c_token_name        constant text := 'memory-agent-service';
    c_permissions       constant bigint := 3;
    v_org_id            uuid;
    v_agent_id          uuid;
    v_user_id           uuid;
    v_type              text;
    v_name              text;
    v_permissions       bigint;
    v_is_revoked        boolean;
    v_agent_status      text;
    v_agent_deleted     timestamptz;
    v_existed           boolean;
BEGIN
    IF p_token_id IS NULL OR p_org_id IS NULL OR p_agent_id IS NULL THEN
        RETURN QUERY SELECT 'token_invalid'::text, NULL::uuid;
        RETURN;
    END IF;

    IF p_key_id IS NULL
       OR length(p_key_id) NOT BETWEEN 1 AND 64
       OR p_key_id !~ '^[a-z0-9][a-z0-9._-]*$' THEN
        RAISE EXCEPTION
            'bootstrap_upsert_agent_memory_credential: key_id is invalid'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    IF p_wrapped_dek IS NULL OR octet_length(p_wrapped_dek) <> 60 THEN
        RAISE EXCEPTION
            'bootstrap_upsert_agent_memory_credential: wrapped_dek must be 60 bytes'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    IF p_ciphertext IS NULL
       OR octet_length(p_ciphertext) NOT BETWEEN 29 AND 512 THEN
        RAISE EXCEPTION
            'bootstrap_upsert_agent_memory_credential: ciphertext must be between 29 and 512 bytes'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtext(p_org_id::text));

    IF NOT EXISTS (
        SELECT 1
          FROM ibex_core.organizations o
         WHERE o.id = p_org_id
           AND o.deleted_at IS NULL
           AND o.status = 'active'
    ) THEN
        RETURN QUERY SELECT 'org_missing'::text, NULL::uuid;
        RETURN;
    END IF;

    SELECT t.org_id, t.agent_id, t.user_id, t.type, t.name,
           t.permissions, t.is_revoked
      INTO v_org_id, v_agent_id, v_user_id, v_type, v_name,
           v_permissions, v_is_revoked
      FROM ibex_core.tokens t
     WHERE t.id = p_token_id
       AND (t.expires_at IS NULL OR t.expires_at > NOW())
     FOR UPDATE;

    IF NOT FOUND
       OR v_org_id IS DISTINCT FROM p_org_id
       OR v_agent_id IS DISTINCT FROM p_agent_id
       OR v_user_id IS NOT NULL
       OR v_type IS DISTINCT FROM c_token_type
       OR v_name IS DISTINCT FROM c_token_name
       OR v_permissions IS DISTINCT FROM c_permissions
       OR v_is_revoked IS DISTINCT FROM false THEN
        RETURN QUERY SELECT 'token_invalid'::text, NULL::uuid;
        RETURN;
    END IF;

    SELECT a.status, a.deleted_at
      INTO v_agent_status, v_agent_deleted
      FROM ibex_core.agents a
     WHERE a.id = p_agent_id
       AND a.org_id = p_org_id;

    IF NOT FOUND THEN
        RETURN QUERY SELECT 'token_invalid'::text, NULL::uuid;
        RETURN;
    END IF;

    IF v_agent_status IS DISTINCT FROM 'active' OR v_agent_deleted IS NOT NULL THEN
        RETURN QUERY SELECT 'agent_inactive'::text, NULL::uuid;
        RETURN;
    END IF;

    DELETE FROM ibex_core.agent_memory_credentials c
     WHERE c.org_id = p_org_id
       AND c.agent_id = p_agent_id
       AND c.token_id <> p_token_id;

    v_existed := EXISTS (
        SELECT 1
          FROM ibex_core.agent_memory_credentials c
         WHERE c.token_id = p_token_id
    );

    INSERT INTO ibex_core.agent_memory_credentials
        (token_id, org_id, agent_id, key_id, wrapped_dek, ciphertext)
    VALUES
        (p_token_id, p_org_id, p_agent_id, p_key_id, p_wrapped_dek, p_ciphertext)
    ON CONFLICT (token_id) DO UPDATE
       SET org_id = EXCLUDED.org_id,
           agent_id = EXCLUDED.agent_id,
           key_id = EXCLUDED.key_id,
           wrapped_dek = EXCLUDED.wrapped_dek,
           ciphertext = EXCLUDED.ciphertext,
           updated_at = NOW();

    IF v_existed THEN
        RETURN QUERY SELECT 'updated'::text, p_token_id;
    ELSE
        RETURN QUERY SELECT 'inserted'::text, p_token_id;
    END IF;
END;
$$;

ALTER FUNCTION ibex_core.bootstrap_upsert_agent_memory_credential(uuid, uuid, uuid, text, bytea, bytea) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.bootstrap_upsert_agent_memory_credential(uuid, uuid, uuid, text, bytea, bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ibex_core.bootstrap_upsert_agent_memory_credential(uuid, uuid, uuid, text, bytea, bytea) TO ibex_bootstrap;

-- ================================================================
-- 3c. bootstrap_reconcile_agent_memory_credentials
-- ================================================================
-- Org-scoped, set-based, idempotent sweep:
--   * revoke active managed memory-agent-service tokens in the org whose agent
--     is missing, belongs to another org, is soft-deleted, or is archived;
--   * delete sealed rows in the org that are not backed by an active managed
--     token for an active, paused, or suspended agent in an active org.
-- Paused and suspended agents keep their active managed token and sealed row
-- so reactivation resolves the same credential; lookups still return zero rows
-- because lookup_agent_memory_credential requires an active agent. Active
-- agents' active managed tokens, non-managed tokens, and other orgs are never
-- touched. A missing org is a no-op returning zero counts.
CREATE OR REPLACE FUNCTION ibex_core.bootstrap_reconcile_agent_memory_credentials(
    p_org_id uuid
) RETURNS TABLE (
    revoked_count       integer,
    deleted_credentials integer
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    c_token_type      constant text := 'service_token';
    c_token_name      constant text := 'memory-agent-service';
    c_permissions     constant bigint := 3;
    c_inactive_reason constant text := 'agent inactive at bootstrap reconcile';
    v_revoked         bigint := 0;
    v_deleted         bigint := 0;
BEGIN
    IF p_org_id IS NULL THEN
        RETURN QUERY SELECT 0, 0;
        RETURN;
    END IF;

    PERFORM pg_advisory_xact_lock(hashtext(p_org_id::text));

    UPDATE ibex_core.tokens t
       SET is_revoked = true,
           revoked_at = NOW(),
           revoke_reason = c_inactive_reason,
           updated_at = NOW()
     WHERE t.org_id = p_org_id
       AND t.type = c_token_type
       AND t.name = c_token_name
       AND NOT t.is_revoked
       AND NOT EXISTS (
           SELECT 1
             FROM ibex_core.agents a
            WHERE a.id = t.agent_id
              AND a.org_id = p_org_id
              AND a.status IN ('active', 'paused', 'suspended')
              AND a.deleted_at IS NULL
       );
    GET DIAGNOSTICS v_revoked = ROW_COUNT;

    DELETE FROM ibex_core.agent_memory_credentials c
     WHERE c.org_id = p_org_id
       AND NOT EXISTS (
           SELECT 1
             FROM ibex_core.tokens t
             JOIN ibex_core.agents a
               ON a.id = t.agent_id
              AND a.org_id = p_org_id
             JOIN ibex_core.organizations o
               ON o.id = p_org_id
            WHERE t.id = c.token_id
              AND t.org_id = p_org_id
              AND t.agent_id = c.agent_id
              AND t.agent_id IS NOT NULL
              AND t.type = c_token_type
              AND t.name = c_token_name
              AND t.permissions = c_permissions
              AND t.user_id IS NULL
              AND t.is_revoked = false
              AND (t.expires_at IS NULL OR t.expires_at > NOW())
              AND a.status IN ('active', 'paused', 'suspended')
              AND a.deleted_at IS NULL
              AND o.deleted_at IS NULL
              AND o.status = 'active'
       );
    GET DIAGNOSTICS v_deleted = ROW_COUNT;

    RETURN QUERY SELECT v_revoked::integer, v_deleted::integer;
END;
$$;

ALTER FUNCTION ibex_core.bootstrap_reconcile_agent_memory_credentials(uuid) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.bootstrap_reconcile_agent_memory_credentials(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ibex_core.bootstrap_reconcile_agent_memory_credentials(uuid) TO ibex_bootstrap;

-- ================================================================
-- 3d. lookup_agent_memory_credential
-- ================================================================
-- Exact (org, agent) lookup for an active sealed credential. NULL inputs
-- return zero rows. Every exact predicate from the schema and token model is
-- checked; more than one matching row raises cardinality_violation with a
-- constant message that names no identifier or secret.
CREATE OR REPLACE FUNCTION ibex_core.lookup_agent_memory_credential(
    p_org_id   uuid,
    p_agent_id uuid
) RETURNS TABLE (
    token_id     uuid,
    token_prefix text,
    key_id       text,
    wrapped_dek  bytea,
    ciphertext   bytea
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_count        bigint;
    v_token_id     uuid;
    v_token_prefix text;
    v_key_id       text;
    v_wrapped_dek  bytea;
    v_ciphertext   bytea;
BEGIN
    IF p_org_id IS NULL OR p_agent_id IS NULL THEN
        RETURN;
    END IF;

    SELECT count(*)
      INTO v_count
      FROM ibex_core.agent_memory_credentials c
      JOIN ibex_core.organizations o ON o.id = p_org_id
      JOIN ibex_core.agents a ON a.id = p_agent_id
      JOIN ibex_core.tokens t ON t.id = c.token_id
     WHERE o.deleted_at IS NULL
       AND o.status = 'active'
       AND a.org_id = p_org_id
       AND a.status = 'active'
       AND a.deleted_at IS NULL
       AND t.org_id = p_org_id
       AND t.agent_id = p_agent_id
       AND t.agent_id IS NOT NULL
       AND t.type = 'service_token'
       AND t.name = 'memory-agent-service'
       AND t.permissions = 3
       AND t.user_id IS NULL
       AND t.is_revoked = false
       AND (t.expires_at IS NULL OR t.expires_at > NOW())
       AND c.org_id = p_org_id
       AND c.agent_id = p_agent_id;

    IF v_count = 0 THEN
        RETURN;
    END IF;

    IF v_count > 1 THEN
        RAISE EXCEPTION 'lookup_agent_memory_credential: ambiguous credential row'
            USING ERRCODE = 'cardinality_violation';
    END IF;

    SELECT t.id, t.prefix, c.key_id, c.wrapped_dek, c.ciphertext
      INTO STRICT v_token_id, v_token_prefix, v_key_id, v_wrapped_dek, v_ciphertext
      FROM ibex_core.agent_memory_credentials c
      JOIN ibex_core.organizations o ON o.id = p_org_id
      JOIN ibex_core.agents a ON a.id = p_agent_id
      JOIN ibex_core.tokens t ON t.id = c.token_id
     WHERE o.deleted_at IS NULL
       AND o.status = 'active'
       AND a.org_id = p_org_id
       AND a.status = 'active'
       AND a.deleted_at IS NULL
       AND t.org_id = p_org_id
       AND t.agent_id = p_agent_id
       AND t.agent_id IS NOT NULL
       AND t.type = 'service_token'
       AND t.name = 'memory-agent-service'
       AND t.permissions = 3
       AND t.user_id IS NULL
       AND t.is_revoked = false
       AND (t.expires_at IS NULL OR t.expires_at > NOW())
       AND c.org_id = p_org_id
       AND c.agent_id = p_agent_id;

    RETURN QUERY SELECT v_token_id, v_token_prefix, v_key_id, v_wrapped_dek, v_ciphertext;
END;
$$;

ALTER FUNCTION ibex_core.lookup_agent_memory_credential(uuid, uuid) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.lookup_agent_memory_credential(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ibex_core.lookup_agent_memory_credential(uuid, uuid) TO ibex_context, ibex_worker;

RESET lock_timeout;
