-- P0-05: durable audit event per applied operator agent lifecycle mutation
-- (ADR-0107 section 5).
--
-- One append-only ibex_core.privacy_audit_ledger row is written for each applied
-- operator-session activate/pause/archive mutation, in the same transaction as
-- the status transition and the idempotency finalize. The caller-facing API runs
-- as ibex_app, which holds SELECT only on the ledger and lost EXECUTE on
-- privacy_audit_append in 000064. This narrow SECURITY DEFINER wrapper is the
-- only write path opened to ibex_app: it closes over the three operator agent
-- actions and their paired status_after, validates that the actor is a live user
-- in the audited organization and that the agent belongs to it, and emits a
-- fixed payload containing identifiers and result metadata only (no request
-- body, token, TOTP, PAT, config, or memory content).
--
-- Ordering: 000093 sorts after 000092. Rollback: apply 000093 down, which drops
-- the wrapper only; existing audit rows are preserved (the ledger is
-- append-only). The API must be reverted before the wrapper is dropped.
--
-- Ownership: ibex_service (NOLOGIN, NOBYPASSRLS since 000063). The wrapper's
-- body runs as ibex_service, which has SELECT/INSERT on the ledger and EXECUTE
-- on privacy_audit_append; it reaches agents through the explicit org_id filter
-- (and the current_user = 'ibex_service' policy branch), never by caller-supplied
-- trust.

CREATE OR REPLACE FUNCTION ibex_core.operator_agent_audit_append(
    p_org_id            UUID,
    p_actor_user_id     UUID,
    p_action            TEXT,
    p_agent_id          UUID,
    p_status_after      TEXT,
    p_step_up_jti       TEXT,
    p_idempotency_keyed BOOLEAN,
    p_request_id        TEXT
)
RETURNS TABLE (
    id UUID,
    org_id UUID,
    seq BIGINT,
    prev_hash TEXT,
    row_hash TEXT,
    created_at TIMESTAMPTZ
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, public, pg_temp
AS $$
DECLARE
    v_caller_org   TEXT;
    v_actor_exists BOOLEAN;
    v_agent_exists BOOLEAN;
    v_payload      JSONB;
BEGIN
    IF p_org_id IS NULL THEN
        RAISE EXCEPTION 'operator_agent_audit_append: org_id required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_actor_user_id IS NULL THEN
        RAISE EXCEPTION 'operator_agent_audit_append: actor_user_id required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_agent_id IS NULL THEN
        RAISE EXCEPTION 'operator_agent_audit_append: agent_id required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_request_id IS NULL
       OR char_length(p_request_id) < 1
       OR char_length(p_request_id) > 128 THEN
        RAISE EXCEPTION 'operator_agent_audit_append: request_id invalid'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_action IS NULL
       OR p_action NOT IN (
           'operator.agent.activate',
           'operator.agent.pause',
           'operator.agent.archive'
       ) THEN
        RAISE EXCEPTION 'operator_agent_audit_append: action invalid'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_status_after IS NULL
       OR p_status_after NOT IN ('active', 'paused', 'archived') THEN
        RAISE EXCEPTION 'operator_agent_audit_append: status_after invalid'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF (p_action = 'operator.agent.activate' AND p_status_after <> 'active')
       OR (p_action = 'operator.agent.pause' AND p_status_after <> 'paused')
       OR (p_action = 'operator.agent.archive' AND p_status_after <> 'archived') THEN
        RAISE EXCEPTION 'operator_agent_audit_append: action/status pairing invalid'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_step_up_jti IS NULL
       OR char_length(p_step_up_jti) < 1
       OR char_length(p_step_up_jti) > 128 THEN
        RAISE EXCEPTION 'operator_agent_audit_append: step_up_jti invalid'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_idempotency_keyed IS NULL THEN
        RAISE EXCEPTION 'operator_agent_audit_append: idempotency_keyed required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    -- Same fail-closed tenant binding as privacy_audit_append: the caller's
    -- transaction GUC must name the organization being audited.
    v_caller_org := NULLIF(current_setting('app.current_org_id', true), '');
    IF v_caller_org IS NULL OR v_caller_org::UUID IS DISTINCT FROM p_org_id THEN
        RAISE EXCEPTION 'operator_agent_audit_append: org_id must match app.current_org_id'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    -- Explicit org predicate: the definer identity is not a tenant scoping
    -- shortcut, so a foreign, missing, or soft-deleted actor is refused rather
    -- than audited.
    SELECT EXISTS (
        SELECT 1
        FROM ibex_core.users u
        WHERE u.id = p_actor_user_id
          AND u.org_id = p_org_id
          AND u.deleted_at IS NULL
    ) INTO v_actor_exists;
    IF NOT v_actor_exists THEN
        RAISE EXCEPTION 'operator_agent_audit_append: actor not found in org'
            USING ERRCODE = 'no_data_found';
    END IF;

    -- Explicit org predicate: the definer identity is not a tenant scoping
    -- shortcut, so a foreign agent id is refused rather than audited.
    SELECT EXISTS (
        SELECT 1
        FROM ibex_core.agents a
        WHERE a.id = p_agent_id
          AND a.org_id = p_org_id
    ) INTO v_agent_exists;
    IF NOT v_agent_exists THEN
        RAISE EXCEPTION 'operator_agent_audit_append: agent not found in org'
            USING ERRCODE = 'no_data_found';
    END IF;

    v_payload := jsonb_build_object(
        'agent_id', p_agent_id::text,
        'action', p_action,
        'status_after', p_status_after,
        'step_up_jti', p_step_up_jti,
        'idempotency_keyed', p_idempotency_keyed
    );

    RETURN QUERY
    SELECT *
    FROM ibex_core.privacy_audit_append(
        p_org_id,
        p_actor_user_id,
        p_action,
        'operator_agent_lifecycle'::TEXT,
        'allow'::TEXT,
        'agent'::TEXT,
        p_agent_id::TEXT,
        ARRAY[]::TEXT[],
        NULL::TEXT,
        NULL::TEXT,
        NULL::TEXT,
        p_request_id,
        p_request_id,
        v_payload
    );
END;
$$;

ALTER FUNCTION ibex_core.operator_agent_audit_append(
    UUID, UUID, TEXT, UUID, TEXT, TEXT, BOOLEAN, TEXT
) OWNER TO ibex_service;

REVOKE ALL ON FUNCTION ibex_core.operator_agent_audit_append(
    UUID, UUID, TEXT, UUID, TEXT, TEXT, BOOLEAN, TEXT
) FROM PUBLIC, ibex_app, ibex_purge, ibex_runtime, ibex_worker, ibex_bootstrap;
GRANT EXECUTE ON FUNCTION ibex_core.operator_agent_audit_append(
    UUID, UUID, TEXT, UUID, TEXT, TEXT, BOOLEAN, TEXT
) TO ibex_app;
