-- GAP-006 durable worker extraction usage-export outbox (ADR-0101).
--
-- Worker extraction settlement and its immutable usage-fact event commit in one
-- PostgreSQL transaction. The outbox is a delivery worklist, not an authority:
-- ClickHouse remains the projection, and delivery is at-least-once with exact
-- query-time dedupe on the worker event identity (org_id, event_id); legacy
-- usage_facts rows are preserved unchanged. See ADR-0101.
--
-- Claim-time provider/model/rate-card fields on budget_reservations are nullable
-- only because pre-migration rows cannot be reconstructed. New claims populate
-- them and finalize emits an event only when all three are present; legacy rows
-- settle/replay without an event (documented residual, no invented facts).

SET lock_timeout = '5s';

ALTER TABLE ibex_core.budget_reservations
    ADD COLUMN provider TEXT CHECK (provider IS NULL OR char_length(provider) BETWEEN 1 AND 64),
    ADD COLUMN model TEXT CHECK (model IS NULL OR char_length(model) BETWEEN 1 AND 256),
    ADD COLUMN rate_card_version TEXT CHECK (
        rate_card_version IS NULL OR char_length(rate_card_version) BETWEEN 1 AND 64
    );

COMMENT ON COLUMN ibex_core.budget_reservations.provider IS
    'Claim-time provider for worker usage export (ADR-0101); NULL only on pre-000081 rows.';
COMMENT ON COLUMN ibex_core.budget_reservations.model IS
    'Claim-time model for worker usage export (ADR-0101); NULL only on pre-000081 rows.';
COMMENT ON COLUMN ibex_core.budget_reservations.rate_card_version IS
    'Claim-time published rate-card version for worker usage export (ADR-0101); NULL only on pre-000081 rows.';

CREATE TABLE ibex_core.usage_export_outbox (
    event_id UUID PRIMARY KEY,
    org_id UUID NOT NULL,
    agent_id UUID NOT NULL,
    request_id TEXT NOT NULL CHECK (char_length(request_id) BETWEEN 1 AND 128),
    provider TEXT NOT NULL CHECK (char_length(provider) BETWEEN 1 AND 64),
    model TEXT NOT NULL CHECK (char_length(model) BETWEEN 1 AND 256),
    original_model TEXT CHECK (original_model IS NULL OR char_length(original_model) <= 256),
    fallback_model TEXT CHECK (fallback_model IS NULL OR char_length(fallback_model) <= 256),
    fallback_reason TEXT NOT NULL DEFAULT '' CHECK (char_length(fallback_reason) <= 128),
    input_tokens BIGINT NOT NULL CHECK (input_tokens >= 0 AND input_tokens <= 4294967295),
    output_tokens BIGINT NOT NULL CHECK (output_tokens >= 0 AND output_tokens <= 4294967295),
    total_tokens BIGINT NOT NULL CHECK (
        total_tokens = input_tokens + output_tokens AND total_tokens <= 4294967295
    ),
    estimated_cost_cents BIGINT NOT NULL CHECK (estimated_cost_cents >= 0),
    rate_card_version TEXT NOT NULL CHECK (char_length(rate_card_version) BETWEEN 1 AND 64),
    completeness TEXT NOT NULL CHECK (completeness IN ('partial', 'complete')),
    occurred_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_flight', 'failed', 'poison')), -- NOSONAR: PostgreSQL DDL cannot declare a constant; the outbox status vocabulary is restated verbatim in the CHECK constraint, index predicates, and bounded functions
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_until TIMESTAMPTZ,
    last_error TEXT CHECK (last_error IS NULL OR char_length(last_error) <= 256),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, request_id),
    CHECK (
        (status = 'in_flight' AND locked_until IS NOT NULL)
        OR (status <> 'in_flight' AND locked_until IS NULL)
    )
);

CREATE INDEX idx_usage_export_outbox_pending
    ON ibex_core.usage_export_outbox (available_at, occurred_at, event_id)
    WHERE status IN ('pending', 'failed');
CREATE INDEX idx_usage_export_outbox_in_flight
    ON ibex_core.usage_export_outbox (locked_until)
    WHERE status = 'in_flight';
CREATE INDEX idx_usage_export_outbox_org_status
    ON ibex_core.usage_export_outbox (org_id, status);

ALTER TABLE ibex_core.usage_export_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.usage_export_outbox FORCE ROW LEVEL SECURITY;
CREATE POLICY usage_export_outbox_isolation ON ibex_core.usage_export_outbox
    USING (ibex_core.rls_org_visible(org_id))
    WITH CHECK (ibex_core.rls_org_visible(org_id));

COMMENT ON TABLE ibex_core.usage_export_outbox IS
    'ADR-0101 durable worker extraction usage-export worklist; event identity is event_id (request_id mirrors it); successful delivery deletes the row, poison rows are terminal and pruned after the 30-day inspection window.';

-- Atomic finalize runs as ibex_app inside the reservation transaction and only
-- inserts. It cannot read, update, or delete the worklist.
GRANT INSERT ON ibex_core.usage_export_outbox TO ibex_app;

-- The definer functions run as ibex_service; the delivery capability role gets
-- EXECUTE only and no direct table access.
GRANT SELECT, INSERT, UPDATE, DELETE ON ibex_core.usage_export_outbox TO ibex_service;

-- Org deletion purges every outbox row for the erased tenant before the
-- ClickHouse stage, and the shared org advisory lock fences concurrent delivery.
GRANT SELECT (org_id), DELETE ON ibex_core.usage_export_outbox TO ibex_purge;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_usage_export') THEN
        CREATE ROLE ibex_usage_export NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
    ELSE
        ALTER ROLE ibex_usage_export NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
    END IF;
END
$$;

GRANT ibex_usage_export TO ibex_worker;
REVOKE ibex_usage_export FROM ibex_app, ibex_runtime, ibex_bootstrap, ibex_service,
    ibex_purge, ibex_evidence_relay, ibex_auth, ibex_erasure;
REVOKE ibex_service, ibex_purge, ibex_app FROM ibex_usage_export;
GRANT USAGE ON SCHEMA ibex_core TO ibex_usage_export;

COMMENT ON ROLE ibex_usage_export IS
    'NOLOGIN capability role for the ADR-0101 usage-export delivery task: executes bounded outbox functions only; never held by tenant or service identities.';

CREATE OR REPLACE FUNCTION ibex_core.usage_export_outbox_claim_pending(
    p_limit INTEGER,
    p_lease_seconds DOUBLE PRECISION
)
RETURNS TABLE (
    event_id UUID,
    org_id UUID,
    agent_id UUID,
    request_id TEXT,
    provider TEXT,
    model TEXT,
    original_model TEXT,
    fallback_model TEXT,
    fallback_reason TEXT,
    input_tokens BIGINT,
    output_tokens BIGINT,
    total_tokens BIGINT,
    estimated_cost_cents BIGINT,
    rate_card_version TEXT,
    completeness TEXT,
    occurred_at TIMESTAMPTZ,
    attempts INTEGER
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 256 THEN
        RAISE EXCEPTION 'usage_export_outbox_claim_pending: p_limit must be between 1 and 256';
    END IF;
    IF p_lease_seconds IS NULL OR p_lease_seconds <= 0 OR p_lease_seconds > 3600 THEN
        RAISE EXCEPTION 'usage_export_outbox_claim_pending: p_lease_seconds must be in (0, 3600]';
    END IF;
    RETURN QUERY
    WITH picked AS (
        SELECT c.event_id
          FROM ibex_core.usage_export_outbox c
          JOIN ibex_core.organizations org ON org.id = c.org_id
         WHERE c.status IN ('pending', 'failed', 'in_flight')
           AND c.available_at <= NOW()
           AND (c.locked_until IS NULL OR c.locked_until <= NOW())
           AND org.deleted_at IS NULL
           AND org.status <> 'cancelled'
         ORDER BY c.available_at, c.occurred_at, c.event_id
         FOR UPDATE OF c SKIP LOCKED
         LIMIT p_limit
    )
    UPDATE ibex_core.usage_export_outbox o
       SET status = 'in_flight',
           attempts = o.attempts + 1,
           locked_until = NOW() + make_interval(secs => p_lease_seconds),
           updated_at = NOW()
      FROM picked
     WHERE o.event_id = picked.event_id
    RETURNING o.event_id, o.org_id, o.agent_id, o.request_id, o.provider, o.model,
              o.original_model, o.fallback_model, o.fallback_reason,
              o.input_tokens, o.output_tokens, o.total_tokens, o.estimated_cost_cents,
              o.rate_card_version, o.completeness, o.occurred_at, o.attempts;
END;
$$;

CREATE OR REPLACE FUNCTION ibex_core.usage_export_outbox_begin_delivery(
    p_event_id UUID,
    p_org_id UUID,
    p_attempts INTEGER
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_event_id IS NULL OR p_org_id IS NULL OR p_attempts IS NULL OR p_attempts < 1 THEN
        RAISE EXCEPTION 'usage_export_outbox_begin_delivery: invalid parameters';
    END IF;
    -- Same transaction-scoped org key as org deletion's ClickHouse stage: one
    -- side can finish and verify deletion before the other can deliver, so a
    -- deleted org never gets a usage fact re-created after its receipt.
    PERFORM pg_advisory_xact_lock(hashtext(p_org_id::text));
    IF NOT EXISTS (
        SELECT 1
          FROM ibex_core.organizations
         WHERE id = p_org_id
           AND deleted_at IS NULL
           AND status <> 'cancelled'
    ) THEN
        DELETE FROM ibex_core.usage_export_outbox WHERE org_id = p_org_id;
        RETURN FALSE;
    END IF;
    PERFORM 1
      FROM ibex_core.usage_export_outbox
     WHERE event_id = p_event_id
       AND org_id = p_org_id
       AND status = 'in_flight'
       AND attempts = p_attempts
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    RETURN TRUE;
END;
$$;

CREATE OR REPLACE FUNCTION ibex_core.usage_export_outbox_ack_delivered(
    p_event_id UUID,
    p_org_id UUID,
    p_attempts INTEGER
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_event_id IS NULL OR p_org_id IS NULL OR p_attempts IS NULL OR p_attempts < 1 THEN
        RAISE EXCEPTION 'usage_export_outbox_ack_delivered: invalid parameters';
    END IF;
    DELETE FROM ibex_core.usage_export_outbox
     WHERE event_id = p_event_id
       AND org_id = p_org_id
       AND attempts = p_attempts
       AND status = 'in_flight';
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION ibex_core.usage_export_outbox_mark_failure(
    p_event_id UUID,
    p_org_id UUID,
    p_attempts INTEGER,
    p_status TEXT,
    p_delay_seconds DOUBLE PRECISION,
    p_error TEXT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_event_id IS NULL OR p_org_id IS NULL OR p_attempts IS NULL OR p_attempts < 1 THEN
        RAISE EXCEPTION 'usage_export_outbox_mark_failure: invalid parameters';
    END IF;
    IF p_status IS NULL OR p_status NOT IN ('failed', 'poison') THEN
        RAISE EXCEPTION 'usage_export_outbox_mark_failure: p_status must be failed or poison';
    END IF;
    IF p_delay_seconds IS NULL OR p_delay_seconds < 0 OR p_delay_seconds > 3600 THEN
        RAISE EXCEPTION 'usage_export_outbox_mark_failure: p_delay_seconds must be in [0, 3600]';
    END IF;
    UPDATE ibex_core.usage_export_outbox
       SET status = p_status,
           available_at = CASE
               WHEN p_status = 'failed' THEN NOW() + make_interval(secs => p_delay_seconds)
               ELSE available_at
           END,
           locked_until = NULL,
           last_error = left(COALESCE(p_error, ''), 256),
           updated_at = NOW()
     WHERE event_id = p_event_id
       AND org_id = p_org_id
       AND attempts = p_attempts
       AND status = 'in_flight';
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION ibex_core.usage_export_outbox_prune_poison(
    p_before TIMESTAMPTZ
)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    deleted INTEGER;
    effective_before TIMESTAMPTZ;
BEGIN
    IF p_before IS NULL OR p_before > NOW() THEN
        RAISE EXCEPTION 'usage_export_outbox_prune_poison: p_before must not be in the future';
    END IF;
    -- The inspection window is enforced in SQL as well as by the caller: a
    -- caller cannot pass a later cutoff to prune poison rows before 30 days.
    effective_before := LEAST(p_before, NOW() - INTERVAL '30 days');
    DELETE FROM ibex_core.usage_export_outbox
     WHERE status = 'poison'
       AND updated_at < effective_before;
    GET DIAGNOSTICS deleted = ROW_COUNT;
    RETURN deleted;
END;
$$;

ALTER FUNCTION ibex_core.usage_export_outbox_claim_pending(INTEGER, DOUBLE PRECISION)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.usage_export_outbox_begin_delivery(UUID, UUID, INTEGER)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.usage_export_outbox_ack_delivered(UUID, UUID, INTEGER)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.usage_export_outbox_mark_failure(UUID, UUID, INTEGER, TEXT, DOUBLE PRECISION, TEXT)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.usage_export_outbox_prune_poison(TIMESTAMPTZ)
    OWNER TO ibex_service;

REVOKE ALL ON FUNCTION ibex_core.usage_export_outbox_claim_pending(INTEGER, DOUBLE PRECISION) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.usage_export_outbox_begin_delivery(UUID, UUID, INTEGER) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.usage_export_outbox_ack_delivered(UUID, UUID, INTEGER) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.usage_export_outbox_mark_failure(UUID, UUID, INTEGER, TEXT, DOUBLE PRECISION, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.usage_export_outbox_prune_poison(TIMESTAMPTZ) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION ibex_core.usage_export_outbox_claim_pending(INTEGER, DOUBLE PRECISION) TO ibex_usage_export;
GRANT EXECUTE ON FUNCTION ibex_core.usage_export_outbox_begin_delivery(UUID, UUID, INTEGER) TO ibex_usage_export;
GRANT EXECUTE ON FUNCTION ibex_core.usage_export_outbox_ack_delivered(UUID, UUID, INTEGER) TO ibex_usage_export;
GRANT EXECUTE ON FUNCTION ibex_core.usage_export_outbox_mark_failure(UUID, UUID, INTEGER, TEXT, DOUBLE PRECISION, TEXT) TO ibex_usage_export;
GRANT EXECUTE ON FUNCTION ibex_core.usage_export_outbox_prune_poison(TIMESTAMPTZ) TO ibex_usage_export;

RESET lock_timeout;
