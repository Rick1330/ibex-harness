-- GAP-011 relay projection cleanup obligation.
--
-- Ordering and rollout: 000089 sorts after 000088 and requires 000087; a
-- database that records a higher version skips lower ones, so never apply it
-- out of order. Stop or disable the relay before this migration applies, then
-- apply 000089 and start the new relay binary. Rollback: stop the relay,
-- apply 000089 down, then start the previous binary. Never run the two
-- binaries mixed across the rollback.
--
-- The new column records that a delivered/failed row still owes a projection
-- cleanup to the sink (for example a tombstone). The old binary cannot read
-- the column, so down appends the marker
-- 'evidenceoutbox: projection cleanup pending' to last_error; re-applying
-- 000089 recovers the flag from that marker.
--
-- The filtered relay API keeps all 000087 allowlist validation, row binding,
-- SECURITY DEFINER ownership, pinned search_path, and least-privilege grants.
-- claim_pending returns the flag as a seventeenth column; mark_delivered
-- clears it; mark_failure sets it from the caller's boolean. The unfiltered
-- internals and the legacy claim function are untouched.
--
-- The four 000087 filtered helpers are renamed to *_v87_rollback rather than
-- dropped, so 000089 down restores their exact bodies by renaming them back
-- instead of copying the function bodies into the down migration. The backups
-- exist only for a lossless rollback and are not relay-callable: they keep
-- their ibex_service ownership, SECURITY DEFINER flag, pinned search_path,
-- and body, with every grant revoked.

SET LOCAL lock_timeout = '5s';

ALTER TABLE ibex_core.evidence_outbox
    ADD COLUMN projection_cleanup_pending BOOLEAN NOT NULL DEFAULT FALSE;

UPDATE ibex_core.evidence_outbox
SET projection_cleanup_pending = TRUE
WHERE last_error IS NOT NULL
  AND position('evidenceoutbox: projection cleanup pending' in last_error) > 0;

-- ================================================================
-- 1. Park the 000087 filtered helpers as internal rollback backups
-- ================================================================
ALTER FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[])
    RENAME TO evidence_outbox_claim_pending_v87_rollback;
ALTER FUNCTION ibex_core.evidence_outbox_recover_in_flight(DOUBLE PRECISION, TEXT[], TEXT[])
    RENAME TO evidence_outbox_recover_in_flight_v87_rollback;
ALTER FUNCTION ibex_core.evidence_outbox_mark_delivered(UUID, INTEGER, TEXT[], TEXT[])
    RENAME TO evidence_outbox_mark_delivered_v87_rollback;
ALTER FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) RENAME TO evidence_outbox_mark_failure_v87_rollback;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_claim_pending_v87_rollback(
    INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_recover_in_flight_v87_rollback(
    DOUBLE PRECISION, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_delivered_v87_rollback(
    UUID, INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_failure_v87_rollback(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;

-- ================================================================
-- 2. Cleanup-flag-aware filtered relay API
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
    delivered_at TIMESTAMPTZ,
    projection_cleanup_pending BOOLEAN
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
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;

    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids'); -- NOSONAR: PL/pgSQL cannot declare a shared literal in a migration body; the parameter label is part of the validation contract.
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids'); -- NOSONAR: PL/pgSQL cannot declare a shared literal in a migration body; the parameter label is part of the validation contract.

    RETURN QUERY
    UPDATE ibex_core.evidence_outbox AS o
    SET delivery_status = 'in_flight', -- NOSONAR: SQL status vocabulary is a fixed literal repeated across helpers; PostgreSQL has no shared constant here.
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
        COALESCE(o.last_error, ''), o.created_at, o.delivered_at,
        o.projection_cleanup_pending;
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
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;

    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids'); -- NOSONAR: PL/pgSQL cannot declare a shared literal in a migration body; the parameter label is part of the validation contract.
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids'); -- NOSONAR: PL/pgSQL cannot declare a shared literal in a migration body; the parameter label is part of the validation contract.

    UPDATE ibex_core.evidence_outbox AS o
    SET delivery_status = 'pending'
    WHERE o.delivery_status = 'in_flight' -- NOSONAR: SQL status vocabulary is a fixed literal repeated across helpers; PostgreSQL has no shared constant here.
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
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;
    IF p_attempts IS NULL OR p_attempts < 1 THEN
        RAISE EXCEPTION 'evidence_outbox_mark_delivered: p_attempts must be positive'
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;

    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids'); -- NOSONAR: PL/pgSQL cannot declare a shared literal in a migration body; the parameter label is part of the validation contract.
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids'); -- NOSONAR: PL/pgSQL cannot declare a shared literal in a migration body; the parameter label is part of the validation contract.

    UPDATE ibex_core.evidence_outbox AS o
    SET delivery_status = 'delivered',
        delivered_at = NOW(),
        last_error = NULL,
        projection_cleanup_pending = FALSE
    WHERE o.id = p_id
      AND o.delivery_status = 'in_flight' -- NOSONAR: SQL status vocabulary is a fixed literal repeated across helpers; PostgreSQL has no shared constant here.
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
    p_cleanup_pending BOOLEAN,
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
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;
    IF p_attempts IS NULL OR p_attempts < 1 THEN
        RAISE EXCEPTION 'evidence_outbox_mark_failure: p_attempts must be positive'
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;
    IF p_status IS NULL OR p_status NOT IN ('failed', 'poison') THEN
        RAISE EXCEPTION 'evidence_outbox_mark_failure: p_status must be failed or poison'
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;
    IF p_delay_secs IS NULL OR p_delay_secs <= 0 THEN
        RAISE EXCEPTION 'evidence_outbox_mark_failure: p_delay_secs must be positive'
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;
    IF p_cleanup_pending IS NULL THEN
        RAISE EXCEPTION 'evidence_outbox_mark_failure: p_cleanup_pending is required'
            USING ERRCODE = 'invalid_parameter_value'; -- NOSONAR: PL/pgSQL error codes are fixed literals; each bounded helper repeats the validation contract.
    END IF;

    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids'); -- NOSONAR: PL/pgSQL cannot declare a shared literal in a migration body; the parameter label is part of the validation contract.
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids'); -- NOSONAR: PL/pgSQL cannot declare a shared literal in a migration body; the parameter label is part of the validation contract.

    UPDATE ibex_core.evidence_outbox AS o
    SET delivery_status = p_status,
        last_error = p_error,
        available_at = NOW() + make_interval(secs => p_delay_secs),
        projection_cleanup_pending = p_cleanup_pending
    WHERE o.id = p_id
      AND o.delivery_status = 'in_flight' -- NOSONAR: SQL status vocabulary is a fixed literal repeated across helpers; PostgreSQL has no shared constant here.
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
    UUID, INTEGER, TEXT, TEXT, INTEGER, BOOLEAN, TEXT[], TEXT[]
) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, BOOLEAN, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, BOOLEAN, TEXT[], TEXT[]
) TO ibex_evidence_relay;

RESET lock_timeout;
