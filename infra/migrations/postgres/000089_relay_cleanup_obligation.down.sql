-- 000089 down: restore the 000087 filtered relay API (16-column claim,
-- delivered without flag clear, 7-argument mark_failure) and remove the
-- projection_cleanup_pending column.
--
-- Rollback order: stop the relay before running this migration, then start the
-- previous binary. The down file appends 'evidenceoutbox: projection cleanup
-- pending' to last_error for rows whose cleanup obligation is set, so the old
-- binary still retries the cleanup. Re-applying 000089 recovers the flag from
-- that marker. Never run the new binary against the down schema.

SET LOCAL lock_timeout = '5s';

DROP FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, BOOLEAN, TEXT[], TEXT[]
);
DROP FUNCTION IF EXISTS ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
);
DROP FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[]);

UPDATE ibex_core.evidence_outbox
SET last_error = CASE
    WHEN last_error IS NULL OR last_error = ''
        THEN 'evidenceoutbox: projection cleanup pending'
    ELSE last_error || E'\n' || 'evidenceoutbox: projection cleanup pending'
END
WHERE projection_cleanup_pending
  AND (
      last_error IS NULL
      OR position('evidenceoutbox: projection cleanup pending' in last_error) = 0
  );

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

ALTER TABLE ibex_core.evidence_outbox
    DROP COLUMN projection_cleanup_pending;

RESET lock_timeout;
