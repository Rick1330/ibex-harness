-- GAP-011 relay tenant/agent allowlist.
--
-- Rollout: 000087 sorts after 000084_retention_sweep_legal_hold and the
-- 000085/000086 idempotency retention migrations (000085/000086 must merge
-- first), and requires 000082_service_credentials; a database that records a
-- higher version skips lower ones, so never apply it out of order. Stop or
-- disable the relay while this migration applies; it revokes the pre-000087
-- relay-callable helpers, so an old relay binary fails with 42883 until it is
-- upgraded. A database rollback restores those helpers for the old binary;
-- do not mix binaries across that rollback.
--
-- The evidence relay is cross-tenant by design, so every outbox row it claims,
-- recovers, or marks must be bounded by an explicit tenant allowlist AND must
-- still bind to an evidence run whose agent belongs to that same tenant. The
-- unfiltered functions remain only as owner-callable internals; no capability
-- role can execute them, and ibex_evidence_relay gets EXECUTE only on the four
-- filtered definers below plus its existing fence checker. No table grants are
-- added to the relay role: all row access stays behind these functions.
--
-- Allowlist parsing fails closed with SQLSTATE 22023 (invalid_parameter_value)
-- for NULL/empty/oversized arrays, NULL/empty/malformed UUID text,
-- non-canonical (non-lower-case-hyphenated) UUIDs, the nil UUID, and
-- duplicates. Both org and agent lists are canonical UUIDs. A row whose
-- evidence_runs row is missing, has NULL agent_id, or names an agent from a
-- different organization is never claimable or markable.

SET LOCAL lock_timeout = '5s';

-- ================================================================
-- 1. Remove the unfiltered functions from relay reach
-- ================================================================
ALTER FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER)
    RENAME TO evidence_outbox_claim_pending_unfiltered;
ALTER FUNCTION ibex_core.evidence_outbox_recover_in_flight(DOUBLE PRECISION)
    RENAME TO evidence_outbox_recover_in_flight_unfiltered;
ALTER FUNCTION ibex_core.evidence_outbox_mark_delivered(UUID, INTEGER)
    RENAME TO evidence_outbox_mark_delivered_unfiltered;
ALTER FUNCTION ibex_core.evidence_outbox_mark_failure(UUID, INTEGER, TEXT, TEXT, INTEGER)
    RENAME TO evidence_outbox_mark_failure_unfiltered;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_claim_pending_unfiltered(INTEGER)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_recover_in_flight_unfiltered(DOUBLE PRECISION)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_delivered_unfiltered(UUID, INTEGER)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_failure_unfiltered(
    UUID, INTEGER, TEXT, TEXT, INTEGER
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_claim_pending_legacy(INTEGER)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;

-- ================================================================
-- 2. Allowlist parser and row-binding predicate (SECURITY INVOKER)
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.evidence_outbox_parse_allowlist_ids(
    p_ids TEXT[],
    p_label TEXT
) RETURNS UUID[]
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_raw TEXT;
    v_id UUID;
    v_ids UUID[] := ARRAY[]::UUID[];
BEGIN
    IF p_ids IS NULL THEN
        RAISE EXCEPTION '%: allowlist array is required', p_label
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF cardinality(p_ids) < 1 OR cardinality(p_ids) > 256 THEN
        RAISE EXCEPTION '%: allowlist must contain between 1 and 256 ids', p_label
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    FOREACH v_raw IN ARRAY p_ids LOOP
        IF v_raw IS NULL OR v_raw = '' THEN
            RAISE EXCEPTION '%: allowlist element must not be NULL or empty', p_label
                USING ERRCODE = 'invalid_parameter_value';
        END IF;

        BEGIN
            v_id := v_raw::UUID;
        EXCEPTION
            WHEN invalid_text_representation THEN
                RAISE EXCEPTION '%: allowlist element % is not a valid UUID', p_label, v_raw
                    USING ERRCODE = 'invalid_parameter_value';
        END;

        IF v_raw <> v_id::TEXT THEN
            RAISE EXCEPTION '%: allowlist element % is not a canonical lower-case UUID',
                p_label, v_raw
                USING ERRCODE = 'invalid_parameter_value';
        END IF;
        IF v_raw = '00000000-0000-0000-0000-000000000000' THEN
            RAISE EXCEPTION '%: allowlist element must not be the nil UUID', p_label
                USING ERRCODE = 'invalid_parameter_value';
        END IF;
        IF v_id = ANY (v_ids) THEN
            RAISE EXCEPTION '%: allowlist element % is duplicated', p_label, v_raw
                USING ERRCODE = 'invalid_parameter_value';
        END IF;

        v_ids := array_append(v_ids, v_id);
    END LOOP;

    RETURN v_ids;
END;
$$;

ALTER FUNCTION ibex_core.evidence_outbox_parse_allowlist_ids(TEXT[], TEXT)
    OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_parse_allowlist_ids(TEXT[], TEXT)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;

-- Callers pass evidence_outbox.aggregate_id as p_request_id: the outbox writer
-- stores the evidence run's request_id in aggregate_id, and the binding below
-- requires that tenant's evidence run and an agent owned by the same tenant.
CREATE OR REPLACE FUNCTION ibex_core.evidence_outbox_row_allowed(
    p_org_id UUID,
    p_request_id TEXT,
    p_org_ids UUID[],
    p_agent_ids UUID[]
) RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ibex_core, pg_temp
AS $$
    SELECT
        p_org_id IS NOT NULL
        AND p_org_ids IS NOT NULL
        AND p_agent_ids IS NOT NULL
        AND p_org_id = ANY (p_org_ids)
        AND p_request_id IS NOT NULL
        AND EXISTS (
            SELECT 1
            FROM ibex_core.evidence_runs AS r
            WHERE r.org_id = p_org_id
              AND r.request_id = p_request_id
              AND r.agent_id IS NOT NULL
              AND r.agent_id = ANY (p_agent_ids)
              AND EXISTS (
                  SELECT 1
                  FROM ibex_core.agents AS a
                  WHERE a.id = r.agent_id
                    AND a.org_id = r.org_id
              )
        );
$$;

ALTER FUNCTION ibex_core.evidence_outbox_row_allowed(UUID, TEXT, UUID[], UUID[])
    OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_row_allowed(UUID, TEXT, UUID[], UUID[])
    FROM PUBLIC, ibex_app, ibex_evidence_relay;

-- ================================================================
-- 3. Filtered relay API (SECURITY DEFINER, relay EXECUTE only)
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.evidence_outbox_claim_pending(
    p_limit INTEGER,
    p_org_ids TEXT[],
    p_agent_ids TEXT[]
)
RETURNS TABLE (
    id UUID,
    org_id UUID,
    event_id UUID,
    aggregate_id TEXT,
    aggregate_seq BIGINT,
    schema_version TEXT,
    event_type TEXT,
    payload JSONB,
    payload_digest TEXT,
    payload_digest_scheme TEXT,
    delivery_status TEXT,
    attempts INTEGER,
    available_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ,
    delivered_at TIMESTAMPTZ
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_org_ids UUID[];
    v_agent_ids UUID[];
BEGIN
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 256 THEN
        RAISE EXCEPTION 'evidence_outbox_claim_pending: p_limit must be between 1 and 256'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids');
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids');

    RETURN QUERY
    UPDATE ibex_core.evidence_outbox AS o
    SET delivery_status = 'in_flight',
        attempts = o.attempts + 1,
        claimed_at = NOW()
    WHERE o.id IN (
        SELECT e.id
        FROM ibex_core.evidence_outbox AS e
        WHERE e.delivery_status IN ('pending', 'failed')
          AND e.available_at <= NOW()
          AND e.org_id = ANY (v_org_ids)
          AND ibex_core.evidence_outbox_row_allowed(
              e.org_id, e.aggregate_id, v_org_ids, v_agent_ids
          )
        ORDER BY e.available_at, e.created_at
        FOR UPDATE SKIP LOCKED
        LIMIT p_limit
    )
    RETURNING
        o.id, o.org_id, o.event_id, o.aggregate_id, o.aggregate_seq,
        o.schema_version, o.event_type, o.payload, o.payload_digest,
        o.payload_digest_scheme, o.delivery_status, o.attempts, o.available_at,
        COALESCE(o.last_error, ''), o.created_at, o.delivered_at;
END;
$$;

ALTER FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[])
    OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[])
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[])
    TO ibex_evidence_relay;

CREATE OR REPLACE FUNCTION ibex_core.evidence_outbox_recover_in_flight(
    p_secs DOUBLE PRECISION,
    p_org_ids TEXT[],
    p_agent_ids TEXT[]
) RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_org_ids UUID[];
    v_agent_ids UUID[];
    v_rows BIGINT;
BEGIN
    IF p_secs IS NULL OR p_secs <= 0 THEN
        RAISE EXCEPTION 'evidence_outbox_recover_in_flight: p_secs must be positive'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids');
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids');

    UPDATE ibex_core.evidence_outbox AS o
    SET delivery_status = 'pending'
    WHERE o.delivery_status = 'in_flight'
      AND o.claimed_at IS NOT NULL
      AND o.claimed_at < NOW() - make_interval(secs => p_secs)
      AND o.org_id = ANY (v_org_ids)
      AND ibex_core.evidence_outbox_row_allowed(
          o.org_id, o.aggregate_id, v_org_ids, v_agent_ids
      );
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    RETURN v_rows;
END;
$$;

ALTER FUNCTION ibex_core.evidence_outbox_recover_in_flight(
    DOUBLE PRECISION, TEXT[], TEXT[]
) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_recover_in_flight(
    DOUBLE PRECISION, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_recover_in_flight(
    DOUBLE PRECISION, TEXT[], TEXT[]
) TO ibex_evidence_relay;

CREATE OR REPLACE FUNCTION ibex_core.evidence_outbox_mark_delivered(
    p_id UUID,
    p_attempts INTEGER,
    p_org_ids TEXT[],
    p_agent_ids TEXT[]
) RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_org_ids UUID[];
    v_agent_ids UUID[];
    v_rows BIGINT;
BEGIN
    IF p_id IS NULL THEN
        RAISE EXCEPTION 'evidence_outbox_mark_delivered: p_id is required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_attempts IS NULL OR p_attempts < 1 THEN
        RAISE EXCEPTION 'evidence_outbox_mark_delivered: p_attempts must be positive'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids');
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids');

    UPDATE ibex_core.evidence_outbox AS o
    SET delivery_status = 'delivered',
        delivered_at = NOW(),
        last_error = NULL
    WHERE o.id = p_id
      AND o.delivery_status = 'in_flight'
      AND o.attempts = p_attempts
      AND o.org_id = ANY (v_org_ids)
      AND ibex_core.evidence_outbox_row_allowed(
          o.org_id, o.aggregate_id, v_org_ids, v_agent_ids
      );
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    RETURN v_rows;
END;
$$;

ALTER FUNCTION ibex_core.evidence_outbox_mark_delivered(
    UUID, INTEGER, TEXT[], TEXT[]
) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_delivered(
    UUID, INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_mark_delivered(
    UUID, INTEGER, TEXT[], TEXT[]
) TO ibex_evidence_relay;

CREATE OR REPLACE FUNCTION ibex_core.evidence_outbox_mark_failure(
    p_id UUID,
    p_attempts INTEGER,
    p_status TEXT,
    p_error TEXT,
    p_delay_secs INTEGER,
    p_org_ids TEXT[],
    p_agent_ids TEXT[]
) RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_org_ids UUID[];
    v_agent_ids UUID[];
    v_rows BIGINT;
BEGIN
    IF p_id IS NULL THEN
        RAISE EXCEPTION 'evidence_outbox_mark_failure: p_id is required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_attempts IS NULL OR p_attempts < 1 THEN
        RAISE EXCEPTION 'evidence_outbox_mark_failure: p_attempts must be positive'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_status IS NULL OR p_status NOT IN ('failed', 'poison') THEN
        RAISE EXCEPTION 'evidence_outbox_mark_failure: p_status must be failed or poison'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_delay_secs IS NULL OR p_delay_secs <= 0 THEN
        RAISE EXCEPTION 'evidence_outbox_mark_failure: p_delay_secs must be positive'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids');
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids');

    UPDATE ibex_core.evidence_outbox AS o
    SET delivery_status = p_status,
        last_error = p_error,
        available_at = NOW() + make_interval(secs => p_delay_secs)
    WHERE o.id = p_id
      AND o.delivery_status = 'in_flight'
      AND o.attempts = p_attempts
      AND o.org_id = ANY (v_org_ids)
      AND ibex_core.evidence_outbox_row_allowed(
          o.org_id, o.aggregate_id, v_org_ids, v_agent_ids
      );
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    RETURN v_rows;
END;
$$;

ALTER FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) TO ibex_evidence_relay;
