-- GAP-001 / ADR-0104: idempotency reconciliation worker DB surface (M2b).
--
-- Adds the least-privilege `ibex_idempotency_reconcile` capability role and the
-- six bounded SECURITY DEFINER helpers the reconciliation worker calls. The
-- schema fields (operation_scope, reconcile_attempts, reconcile_reason,
-- reconcile_next_attempt_at, reconcile_lease_expires_at, reconcile_last_error,
-- state invariants, and the due-row partial index) landed in 000093-000096.
--
-- Role model (same pattern as ibex_usage_export in 000081): NOLOGIN,
-- NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOBYPASSRLS, NOINHERIT; granted only
-- to `ibex_worker`, revoked from every other capability role; no direct table
-- grants. The role holds USAGE on ibex_core and EXECUTE on exactly the six
-- functions below. Each function runs as `ibex_service` with a pinned
-- search_path, reads/writes through the definer owner, and reaches the tenant
-- rows only through the `current_user = 'ibex_service'` branch of
-- `rls_org_visible` (000063).
--
-- Active organizations only for claim: a soft-deleted or cancelled org's rows
-- are not reconciled, and an org with an active legal hold (`legal_holds` row
-- with cleared_at IS NULL, 000037) is deferred until the hold clears. Release
-- checks the same hold before deleting a reconciling row; a hold defers the
-- destructive cleanup and leaves the row reconciling until cleared. Retention
-- deletes only `failed_terminal` rows past the caller's cutoff and shares the
-- existing `retention_sweep_lock_shared()` serialization point with hold
-- creation, mirroring 000084's finalized retention.
--
-- The response payload is deliberately never returned by claim; only the
-- reconciliation worker's finalize path writes it. Response size is bounded by
-- the ledger schema, which (000043) only requires a non-null BYTEA response on
-- a finalized row; there is no byte-length CHECK to mirror here.

SET lock_timeout = '5s';

-- ================================================================
-- Capability role
-- ================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_idempotency_reconcile') THEN
        CREATE ROLE ibex_idempotency_reconcile NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
    ELSE
        ALTER ROLE ibex_idempotency_reconcile NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
    END IF;
END
$$;

GRANT ibex_idempotency_reconcile TO ibex_worker;
REVOKE ibex_idempotency_reconcile FROM ibex_app, ibex_runtime, ibex_bootstrap,
    ibex_service, ibex_purge, ibex_evidence_relay, ibex_auth, ibex_erasure,
    ibex_usage_export;
-- Explicit denials in the 000064/000075 style: the reconciliation identity
-- must never reach the service, purge, or tenant identities.
REVOKE ibex_service, ibex_purge, ibex_app FROM ibex_idempotency_reconcile;

GRANT USAGE ON SCHEMA ibex_core TO ibex_idempotency_reconcile;

COMMENT ON ROLE ibex_idempotency_reconcile IS
    'NOLOGIN capability role for the ADR-0104 idempotency reconciliation worker: executes bounded reconcile functions only; no direct table grants; reachable only from ibex_worker.';

-- ================================================================
-- idempotency_reconcile_claim
-- Claims a bounded batch of expired `claimed` rows (fenced into `reconciling`)
-- and due `reconciling` rows for the requested operation scopes. Active
-- organizations only, never an organization with an active legal hold, and
-- never `finalized` or `failed_terminal`. Returns identifiers and reconcile
-- metadata only (never response_payload).
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.idempotency_reconcile_claim(
    p_operations TEXT[],
    p_limit INTEGER,
    p_lease_seconds DOUBLE PRECISION,
    p_max_attempts INTEGER
)
RETURNS TABLE (
    id UUID,
    organization_id UUID,
    agent_id UUID,
    dedupe_key TEXT,
    request_hash TEXT,
    operation_scope TEXT,
    version BIGINT,
    reconcile_attempts INTEGER
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_operations IS NULL OR cardinality(p_operations) < 1 OR cardinality(p_operations) > 64 THEN
        RAISE EXCEPTION 'idempotency_reconcile_claim: p_operations must contain between 1 and 64 entries'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF EXISTS (SELECT 1 FROM unnest(p_operations) AS op WHERE op IS NULL) THEN
        RAISE EXCEPTION 'idempotency_reconcile_claim: p_operations must not contain NULL elements'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 64 THEN
        RAISE EXCEPTION 'idempotency_reconcile_claim: p_limit must be between 1 and 64'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_lease_seconds IS NULL OR p_lease_seconds <= 0 OR p_lease_seconds > 3600 THEN
        RAISE EXCEPTION 'idempotency_reconcile_claim: p_lease_seconds must be in (0, 3600]'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_max_attempts IS NULL OR p_max_attempts < 1 OR p_max_attempts > 100 THEN
        RAISE EXCEPTION 'idempotency_reconcile_claim: p_max_attempts must be between 1 and 100'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    RETURN QUERY
    WITH picked AS (
        SELECT l.id
          FROM ibex_core.idempotency_ledger AS l
          JOIN ibex_core.organizations AS org ON org.id = l.organization_id
         WHERE org.deleted_at IS NULL
           AND org.status <> 'cancelled'
           AND l.operation_scope = ANY (p_operations)
           AND NOT EXISTS (
               SELECT 1
                 FROM ibex_core.legal_holds AS hold
                WHERE hold.org_id = l.organization_id
                  AND hold.cleared_at IS NULL
           )
           AND (
               (l.state = 'claimed' AND l.lease_expires_at <= NOW())
               OR (
                   l.state = 'reconciling'
                   AND (l.reconcile_lease_expires_at IS NULL OR l.reconcile_lease_expires_at <= NOW())
                   AND l.reconcile_next_attempt_at <= NOW()
               )
           )
         ORDER BY COALESCE(l.reconcile_next_attempt_at, l.lease_expires_at), l.id
         FOR UPDATE OF l SKIP LOCKED
         LIMIT p_limit
    )
    UPDATE ibex_core.idempotency_ledger AS l
       SET state = CASE
               WHEN l.state = 'claimed' THEN 'reconciling'
               ELSE l.state
           END,
           version = l.version + 1,
           lease_expires_at = CASE
               WHEN l.state = 'claimed' THEN NULL
               ELSE l.lease_expires_at
           END,
           reconcile_reason = CASE
               WHEN l.state = 'claimed' THEN 'lease_expired'
               ELSE l.reconcile_reason
           END,
           reconcile_attempts = CASE
               WHEN l.state = 'claimed' THEN 1
               ELSE LEAST(l.reconcile_attempts + 1, p_max_attempts + 1)
           END,
           reconcile_next_attempt_at = CASE
               WHEN l.state = 'claimed' THEN NOW()
               ELSE l.reconcile_next_attempt_at
           END,
           reconcile_lease_expires_at = NOW() + make_interval(secs => p_lease_seconds),
           reconcile_last_error = CASE
               WHEN l.state = 'claimed' THEN NULL
               ELSE l.reconcile_last_error
           END,
           updated_at = NOW()
      FROM picked
     WHERE l.id = picked.id
    RETURNING l.id, l.organization_id, l.agent_id, l.dedupe_key, l.request_hash,
              l.operation_scope, l.version, l.reconcile_attempts;
END;
$$;

-- ================================================================
-- idempotency_reconcile_retry
-- Releases the reconcile lease and schedules the next bounded retry. The next
-- attempt is clamped between NOW() and NOW() + one hour (NULL means NOW()). The
-- update is fenced by id, organization_id, version, and state='reconciling'.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.idempotency_reconcile_retry(
    p_id UUID,
    p_org_id UUID,
    p_version BIGINT,
    p_next_attempt TIMESTAMPTZ,
    p_error TEXT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    UPDATE ibex_core.idempotency_ledger
       SET reconcile_next_attempt_at = LEAST(
               GREATEST(COALESCE(p_next_attempt, NOW()), NOW()),
               NOW() + INTERVAL '1 hour'
           ),
           reconcile_lease_expires_at = NULL,
           reconcile_last_error = left(nullif(btrim(p_error), ''), 256),
           updated_at = NOW()
     WHERE id = p_id
       AND organization_id = p_org_id
       AND version = p_version
       AND state = 'reconciling';
    RETURN FOUND;
END;
$$;

-- ================================================================
-- idempotency_reconcile_release
-- Proven-no-effect cleanup for a fenced reconciling row. A row that does not
-- match id/organization/version/state='reconciling' is 'stale'. An active legal
-- hold for the organization defers deletion: the lease is cleared and the row
-- stays reconciling, returning 'held'. Otherwise the fenced row is deleted and
-- the function returns 'deleted'.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.idempotency_reconcile_release(
    p_id UUID,
    p_org_id UUID,
    p_version BIGINT
)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    -- Serialize the destructive delete with hold creation: a hold committed
    -- before this point is visible, and one started concurrently waits instead
    -- of slipping in after the hold check.
    PERFORM ibex_core.retention_sweep_lock_shared();

    PERFORM 1
      FROM ibex_core.idempotency_ledger
     WHERE id = p_id
       AND organization_id = p_org_id
       AND version = p_version
       AND state = 'reconciling'
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'stale';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM ibex_core.legal_holds AS hold
         WHERE hold.org_id = p_org_id
           AND hold.cleared_at IS NULL
    ) THEN
        UPDATE ibex_core.idempotency_ledger
           SET reconcile_lease_expires_at = NULL,
               reconcile_next_attempt_at = NOW(),
               updated_at = NOW()
         WHERE id = p_id
           AND organization_id = p_org_id
           AND version = p_version
           AND state = 'reconciling';
        RETURN 'held';
    END IF;

    DELETE FROM ibex_core.idempotency_ledger
     WHERE id = p_id
       AND organization_id = p_org_id
       AND version = p_version
       AND state = 'reconciling';
    RETURN 'deleted';
END;
$$;

-- ================================================================
-- idempotency_reconcile_fail_terminal
-- Fenced transition from reconciling to failed_terminal. The reason and error
-- are trimmed and bounded to the column widths; empty becomes NULL.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.idempotency_reconcile_fail_terminal(
    p_id UUID,
    p_org_id UUID,
    p_version BIGINT,
    p_reason TEXT,
    p_error TEXT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    UPDATE ibex_core.idempotency_ledger
       SET state = 'failed_terminal',
           version = version + 1,
           lease_expires_at = NULL,
           reconcile_reason = left(nullif(btrim(p_reason), ''), 128),
           reconcile_next_attempt_at = NULL,
           reconcile_lease_expires_at = NULL,
           reconcile_last_error = left(nullif(btrim(p_error), ''), 256),
           updated_at = NOW()
     WHERE id = p_id
       AND organization_id = p_org_id
       AND version = p_version
       AND state = 'reconciling';
    RETURN FOUND;
END;
$$;

-- ================================================================
-- idempotency_reconcile_finalize
-- Fenced transition from reconciling to finalized with a replayable response.
-- Mirrors the 000043 finalized invariant: status_code must be a valid HTTP
-- status (100-599) and response_payload must be non-null. The ledger has no
-- byte-length CHECK on response_payload, so neither does this helper.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.idempotency_reconcile_finalize(
    p_id UUID,
    p_org_id UUID,
    p_version BIGINT,
    p_status INTEGER,
    p_response BYTEA
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_status IS NULL OR p_status < 100 OR p_status > 599 THEN
        RAISE EXCEPTION 'idempotency_reconcile_finalize: p_status must be between 100 and 599'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_response IS NULL THEN
        RAISE EXCEPTION 'idempotency_reconcile_finalize: p_response is required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    UPDATE ibex_core.idempotency_ledger
       SET state = 'finalized',
           status_code = p_status,
           response_payload = p_response,
           version = version + 1,
           lease_expires_at = NULL,
           reconcile_next_attempt_at = NULL,
           reconcile_lease_expires_at = NULL,
           updated_at = NOW()
     WHERE id = p_id
       AND organization_id = p_org_id
       AND version = p_version
       AND state = 'reconciling';
    RETURN FOUND;
END;
$$;

-- ================================================================
-- retention_delete_terminal_idempotency
-- Removes failed_terminal rows older than the cutoff, except rows whose
-- organization has an active legal hold. Mirrors 000084's finalized retention:
-- the cutoff is required and never in the future, the shared retention advisory
-- lock serializes against hold creation, and claimed/reconciling/finalized rows
-- are never eligible.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.retention_delete_terminal_idempotency(
    p_before TIMESTAMPTZ
)
RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_rows BIGINT;
BEGIN
    PERFORM ibex_core.retention_require_cutoff(p_before, 'retention_delete_terminal_idempotency');
    PERFORM ibex_core.retention_sweep_lock_shared();

    DELETE FROM ibex_core.idempotency_ledger AS ledger
     WHERE ledger.state = 'failed_terminal'
       AND ledger.updated_at < p_before
       AND NOT EXISTS (
           SELECT 1
             FROM ibex_core.legal_holds AS hold
            WHERE hold.org_id = ledger.organization_id
              AND hold.cleared_at IS NULL
       );
    GET DIAGNOSTICS v_rows = ROW_COUNT;

    RETURN v_rows;
END;
$$;

-- ================================================================
-- Ownership, search_path, and least-privilege grants
-- ================================================================
ALTER FUNCTION ibex_core.idempotency_reconcile_claim(TEXT[], INTEGER, DOUBLE PRECISION, INTEGER)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.idempotency_reconcile_retry(UUID, UUID, BIGINT, TIMESTAMPTZ, TEXT)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.idempotency_reconcile_release(UUID, UUID, BIGINT)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.idempotency_reconcile_fail_terminal(UUID, UUID, BIGINT, TEXT, TEXT)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.idempotency_reconcile_finalize(UUID, UUID, BIGINT, INTEGER, BYTEA)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.retention_delete_terminal_idempotency(TIMESTAMPTZ)
    OWNER TO ibex_service;

REVOKE ALL ON FUNCTION ibex_core.idempotency_reconcile_claim(TEXT[], INTEGER, DOUBLE PRECISION, INTEGER) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.idempotency_reconcile_retry(UUID, UUID, BIGINT, TIMESTAMPTZ, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.idempotency_reconcile_release(UUID, UUID, BIGINT) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.idempotency_reconcile_fail_terminal(UUID, UUID, BIGINT, TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.idempotency_reconcile_finalize(UUID, UUID, BIGINT, INTEGER, BYTEA) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.retention_delete_terminal_idempotency(TIMESTAMPTZ) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION ibex_core.idempotency_reconcile_claim(TEXT[], INTEGER, DOUBLE PRECISION, INTEGER)
    TO ibex_idempotency_reconcile;
GRANT EXECUTE ON FUNCTION ibex_core.idempotency_reconcile_retry(UUID, UUID, BIGINT, TIMESTAMPTZ, TEXT)
    TO ibex_idempotency_reconcile;
GRANT EXECUTE ON FUNCTION ibex_core.idempotency_reconcile_release(UUID, UUID, BIGINT)
    TO ibex_idempotency_reconcile;
GRANT EXECUTE ON FUNCTION ibex_core.idempotency_reconcile_fail_terminal(UUID, UUID, BIGINT, TEXT, TEXT)
    TO ibex_idempotency_reconcile;
GRANT EXECUTE ON FUNCTION ibex_core.idempotency_reconcile_finalize(UUID, UUID, BIGINT, INTEGER, BYTEA)
    TO ibex_idempotency_reconcile;
GRANT EXECUTE ON FUNCTION ibex_core.retention_delete_terminal_idempotency(TIMESTAMPTZ)
    TO ibex_idempotency_reconcile;

RESET lock_timeout;
