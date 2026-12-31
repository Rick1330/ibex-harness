-- GAP-001 / ADR-0105 durable worker-enqueue outbox (phase 1, slice 1: DB surface).
--
-- `POST /internal/extraction/enqueue` will commit an idempotency finalize and a
-- durable outbox insert in one org-scoped transaction; a beat dispatcher then
-- delivers the row at-least-once. This migration adds only the database surface:
-- the outbox table, its RLS policy and grants, the least-privilege
-- `ibex_enqueue_dispatch` capability role, the six bounded dispatch definer
-- functions, and the bounded replay lookup the request path calls as `ibex_app`.
--
-- Design decisions recorded by the ADR and enforced here:
--
--   * D1 (replay lookup privilege): `ibex_app` stays INSERT-only on the table.
--     `worker_enqueue_outbox_lookup(org_id, agent_id, dedupe_key)` is a bounded
--     SECURITY DEFINER function owned by `ibex_service` with a fixed
--     `search_path = ibex_core, pg_temp`, granted EXECUTE only to `ibex_app`.
--     Inside the definer `current_user` is `ibex_service`, so the tenant fence is
--     the explicit `app.current_org_id` GUC check: a missing, empty, malformed,
--     or mismatched org context raises `insufficient_privilege` (`42501`), and
--     the result row is
--     joined to an active organization and returns only `task_id`, `status`, and
--     `request_hash` (never payload, session id, or timestamps).
--   * D2 (uniqueness): `(org_id, agent_id, dedupe_key)` is the replay key and
--     `request_hash` is a conflict-detection column only. The same key with a
--     different request hash is later a 409 conflict, not a second row.
--     Matches the 000081/000043 precedent.
--
-- Role model (same pattern as ibex_usage_export in 000081 and
-- ibex_idempotency_reconcile in 000099): NOLOGIN, NOSUPERUSER, NOCREATEDB,
-- NOCREATEROLE, NOBYPASSRLS, NOINHERIT; granted only to `ibex_worker`, revoked
-- from every other capability/login role, and explicitly denied membership in
-- `ibex_service`, `ibex_purge`, and `ibex_app`. The role holds USAGE on
-- `ibex_core` and EXECUTE on exactly the six dispatch functions; it has no
-- direct table grants. Every function runs as `ibex_service` with a pinned
-- search_path and reaches tenant rows through the `current_user = 'ibex_service'`
-- branch of `rls_org_visible` (000063).
--
-- No acked status or acked column exists: ack deletes the row, which releases
-- the replay key. Any existing row (pending, in_flight, failed, or poison) is
-- the replay identity until it is acked, pruned, or explicitly abandoned.
-- No foreign keys to `organizations` or `agents`; org deletion explicitly purges
-- the org's rows through the `ibex_purge` delete grant.
--
-- Retries are bounded to 8 attempts; `mark_failure` moves attempts >= 8 to the
-- terminal `poison` state. Poison keeps its bounded payload during the 30-day
-- recovery window and is pruned (row deleted, payload gone, replay key released)
-- only past the 30-day SQL floor and only when the organization has no active
-- legal hold. `requeue` is the operator recovery path and is allowed under a
-- legal hold. Delay/backoff/jitter curves are dispatcher configuration; SQL
-- enforces the 3600-second cap and the 8-attempt poison fence.

SET lock_timeout = '5s';

CREATE TABLE ibex_core.worker_enqueue_outbox (
    task_id UUID PRIMARY KEY,
    org_id UUID NOT NULL,
    agent_id UUID NOT NULL,
    session_id UUID NOT NULL,
    dedupe_key TEXT NOT NULL CHECK (char_length(dedupe_key) BETWEEN 1 AND 256),
    request_hash TEXT NOT NULL CHECK (request_hash ~ '^[0-9a-f]{64}$'),
    payload JSONB NOT NULL CHECK (
        jsonb_typeof(payload) = 'object' AND octet_length(payload::text) <= 1048576
    ),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_flight', 'failed', 'poison')), -- NOSONAR: PostgreSQL DDL cannot declare a constant; the outbox status vocabulary is restated verbatim in the CHECK constraint, index predicates, and bounded functions
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 8),
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_until TIMESTAMPTZ,
    last_error TEXT CHECK (last_error IS NULL OR char_length(last_error) <= 256),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT worker_enqueue_outbox_org_agent_dedupe_key
        UNIQUE (org_id, agent_id, dedupe_key),
    CHECK (
        (status = 'in_flight' AND locked_until IS NOT NULL)
        OR (status <> 'in_flight' AND locked_until IS NULL)
    )
);

CREATE INDEX idx_worker_enqueue_outbox_pending
    ON ibex_core.worker_enqueue_outbox (available_at, created_at, task_id)
    WHERE status IN ('pending', 'failed');
CREATE INDEX idx_worker_enqueue_outbox_in_flight
    ON ibex_core.worker_enqueue_outbox (locked_until)
    WHERE status = 'in_flight';
CREATE INDEX idx_worker_enqueue_outbox_org_status
    ON ibex_core.worker_enqueue_outbox (org_id, status);
CREATE INDEX idx_worker_enqueue_outbox_poison
    ON ibex_core.worker_enqueue_outbox (updated_at)
    WHERE status = 'poison';

ALTER TABLE ibex_core.worker_enqueue_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.worker_enqueue_outbox FORCE ROW LEVEL SECURITY;
CREATE POLICY worker_enqueue_outbox_isolation ON ibex_core.worker_enqueue_outbox
    USING (ibex_core.rls_org_visible(org_id))
    WITH CHECK (ibex_core.rls_org_visible(org_id));

COMMENT ON TABLE ibex_core.worker_enqueue_outbox IS
    'ADR-0105 durable worker-enqueue outbox; the unresolved row is both the delivery worklist and the replay identity for (org_id, agent_id, dedupe_key). Ack deletes the row; poison is terminal and pruned past the 30-day floor subject to legal hold.';

-- Atomic finalize runs as ibex_app inside the enqueue transaction and only
-- inserts. It cannot read, update, or delete the worklist; replay lookup goes
-- through the bounded SECURITY DEFINER function below (D1).
GRANT INSERT ON ibex_core.worker_enqueue_outbox TO ibex_app;

-- The definer functions run as ibex_service; the delivery capability role gets
-- EXECUTE only and no direct table access.
GRANT SELECT, INSERT, UPDATE, DELETE ON ibex_core.worker_enqueue_outbox TO ibex_service;

-- Org deletion purges every outbox row for the erased tenant, and the shared
-- org advisory lock fences concurrent delivery.
GRANT SELECT (org_id), DELETE ON ibex_core.worker_enqueue_outbox TO ibex_purge;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_enqueue_dispatch') THEN
        CREATE ROLE ibex_enqueue_dispatch NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
    ELSE
        ALTER ROLE ibex_enqueue_dispatch NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
    END IF;
END
$$;

GRANT ibex_enqueue_dispatch TO ibex_worker;
REVOKE ibex_enqueue_dispatch FROM ibex_app, ibex_runtime, ibex_bootstrap, ibex_service,
    ibex_purge, ibex_evidence_relay, ibex_auth, ibex_erasure, ibex_usage_export,
    ibex_idempotency_reconcile;
-- Explicit denials in the 000064/000075/000099 style: the dispatch identity must
-- never reach the service, purge, or tenant identities.
REVOKE ibex_service, ibex_purge, ibex_app FROM ibex_enqueue_dispatch;

GRANT USAGE ON SCHEMA ibex_core TO ibex_enqueue_dispatch;

COMMENT ON ROLE ibex_enqueue_dispatch IS
    'NOLOGIN capability role for the ADR-0105 worker-enqueue dispatcher: executes bounded outbox functions only; no direct table grants; reachable only from ibex_worker.';

-- ================================================================
-- worker_enqueue_outbox_claim_pending
-- Leases a bounded batch of due rows for delivery. Active organizations only;
-- never a legal-hold check (hold defers prune/scrub, not delivery). First sweeps
-- expired in_flight rows at the 8-attempt ceiling to terminal `poison`, then
-- claims due pending/failed/expired-in_flight rows with attempts < 8. The
-- returned batch is deterministic (`available_at, created_at, task_id`), bounded
-- (1..64), and concurrent claimers skip each other's row locks.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.worker_enqueue_outbox_claim_pending(
    p_limit INTEGER,
    p_lease_seconds DOUBLE PRECISION
)
RETURNS TABLE (
    task_id UUID,
    org_id UUID,
    agent_id UUID,
    session_id UUID,
    payload JSONB,
    attempts INTEGER
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 64 THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_claim_pending: p_limit must be between 1 and 64'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_lease_seconds IS NULL OR p_lease_seconds <= 0 OR p_lease_seconds > 3600 THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_claim_pending: p_lease_seconds must be in (0, 3600]'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    -- Expired leases at the attempt ceiling can never be delivered again; move
    -- them to the terminal poison state before selecting the batch. SKIP LOCKED
    -- keeps a concurrently locked row from blocking claimers; a later claim
    -- sweeps it once the lock is released and it is still expired.
    WITH expired AS (
        SELECT o.task_id
          FROM ibex_core.worker_enqueue_outbox AS o
         WHERE o.status = 'in_flight'
           AND o.attempts >= 8
           AND o.locked_until <= NOW()
         FOR UPDATE SKIP LOCKED
    )
    UPDATE ibex_core.worker_enqueue_outbox AS o
       SET status = 'poison',
           locked_until = NULL,
           last_error = left(COALESCE(NULLIF(o.last_error, ''), 'lease_expired'), 256),
           updated_at = NOW()
      FROM expired
     WHERE o.task_id = expired.task_id;

    RETURN QUERY
    WITH picked AS (
        SELECT o.task_id
          FROM ibex_core.worker_enqueue_outbox AS o
          JOIN ibex_core.organizations AS org ON org.id = o.org_id
         WHERE o.status IN ('pending', 'failed', 'in_flight')
           AND o.attempts < 8
           AND o.available_at <= NOW()
           AND (o.locked_until IS NULL OR o.locked_until <= NOW())
           AND org.deleted_at IS NULL
           AND org.status <> 'cancelled'
         ORDER BY o.available_at, o.created_at, o.task_id
         FOR UPDATE OF o SKIP LOCKED
         LIMIT p_limit
    ),
    updated AS (
        UPDATE ibex_core.worker_enqueue_outbox AS o
           SET status = 'in_flight',
               attempts = o.attempts + 1,
               locked_until = NOW() + make_interval(secs => p_lease_seconds),
               updated_at = NOW()
          FROM picked
         WHERE o.task_id = picked.task_id
        RETURNING o.task_id, o.org_id, o.agent_id, o.session_id,
                  o.payload, o.attempts, o.available_at, o.created_at
    )
    SELECT u.task_id, u.org_id, u.agent_id, u.session_id, u.payload, u.attempts
      FROM updated AS u
     ORDER BY u.available_at, u.created_at, u.task_id;
END;
$$;

-- ================================================================
-- worker_enqueue_outbox_begin_delivery
-- Per-row delivery fence. Takes the same transaction-scoped org advisory key as
-- org deletion, and if the organization is missing, soft-deleted, or cancelled
-- returns FALSE without touching rows while an active legal hold covers that
-- organization; otherwise it deletes that organization's outbox rows and
-- returns FALSE. Otherwise locks the matching in_flight row at the expected
-- attempt and returns whether it exists.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.worker_enqueue_outbox_begin_delivery(
    p_task_id UUID,
    p_org_id UUID,
    p_attempts INTEGER
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_task_id IS NULL OR p_org_id IS NULL OR p_attempts IS NULL
       OR p_attempts < 1 OR p_attempts > 8 THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_begin_delivery: invalid parameters'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    -- Same transaction-scoped org key as org deletion and delivery: one side
    -- can finish and verify deletion before the other can deliver, so a deleted
    -- org never gets an outbox row re-created after its receipt.
    PERFORM pg_advisory_xact_lock(hashtext(p_org_id::text));
    IF NOT EXISTS (
        SELECT 1
          FROM ibex_core.organizations
         WHERE id = p_org_id
           AND deleted_at IS NULL
           AND status <> 'cancelled'
    ) THEN
        -- An active legal hold defers destructive cleanup of an inactive
        -- organization's rows until the hold clears (same predicate as the
        -- retention sweep in 000084 and prune_poison above).
        IF EXISTS (
            SELECT 1
              FROM ibex_core.legal_holds AS hold
             WHERE hold.org_id = p_org_id
               AND hold.cleared_at IS NULL
        ) THEN
            RETURN FALSE;
        END IF;
        DELETE FROM ibex_core.worker_enqueue_outbox WHERE org_id = p_org_id;
        RETURN FALSE;
    END IF;
    PERFORM 1
      FROM ibex_core.worker_enqueue_outbox
     WHERE task_id = p_task_id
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

-- ================================================================
-- worker_enqueue_outbox_ack_delivered
-- Deletes the fenced in_flight row, releasing the replay key. An active legal
-- hold does not defer ack: deferral applies to prune/scrub, and deferring ack
-- would cause repeated redelivery for the whole hold lifetime.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.worker_enqueue_outbox_ack_delivered(
    p_task_id UUID,
    p_org_id UUID,
    p_attempts INTEGER
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_task_id IS NULL OR p_org_id IS NULL OR p_attempts IS NULL
       OR p_attempts < 1 OR p_attempts > 8 THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_ack_delivered: invalid parameters'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    DELETE FROM ibex_core.worker_enqueue_outbox
     WHERE task_id = p_task_id
       AND org_id = p_org_id
       AND attempts = p_attempts
       AND status = 'in_flight';
    RETURN FOUND;
END;
$$;

-- ================================================================
-- worker_enqueue_outbox_mark_failure
-- Fenced failure transition for an in_flight row at the expected attempt.
-- Attempts < 8 become `failed` with available_at now + delay; attempt 8 becomes
-- terminal `poison` without moving available_at. The lease clears and the error
-- is trimmed and bounded to 256 chars. Delay/backoff/jitter curves are computed
-- by the dispatcher; SQL enforces the 3600-second cap and the 8-attempt fence.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.worker_enqueue_outbox_mark_failure(
    p_task_id UUID,
    p_org_id UUID,
    p_attempts INTEGER,
    p_delay_seconds DOUBLE PRECISION,
    p_error TEXT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_task_id IS NULL OR p_org_id IS NULL OR p_attempts IS NULL
       OR p_attempts < 1 OR p_attempts > 8 THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_mark_failure: invalid parameters'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_delay_seconds IS NULL OR p_delay_seconds < 0 OR p_delay_seconds > 3600 THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_mark_failure: p_delay_seconds must be in [0, 3600]'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    UPDATE ibex_core.worker_enqueue_outbox
       SET status = CASE WHEN attempts >= 8 THEN 'poison' ELSE 'failed' END,
           available_at = CASE
               WHEN attempts >= 8 THEN available_at
               ELSE NOW() + make_interval(secs => p_delay_seconds)
           END,
           locked_until = NULL,
           last_error = left(btrim(COALESCE(p_error, '')), 256),
           updated_at = NOW()
     WHERE task_id = p_task_id
       AND org_id = p_org_id
       AND attempts = p_attempts
       AND status = 'in_flight';
    RETURN FOUND;
END;
$$;

-- ================================================================
-- worker_enqueue_outbox_prune_poison
-- Deletes poison rows older than the cutoff, clamped to at least 30 days in SQL
-- so no caller can prune inside the recovery window. Shares the retention sweep
-- advisory lock with legal-hold creation and defers rows whose organization has
-- an active legal hold. Mirroring 000081, prune deletes the row: the payload is
-- gone and the replay key is released.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.worker_enqueue_outbox_prune_poison(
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
    PERFORM ibex_core.retention_require_cutoff(p_before, 'worker_enqueue_outbox_prune_poison');
    PERFORM ibex_core.retention_sweep_lock_shared();

    -- The 30-day recovery window is enforced in SQL as well as by the caller.
    effective_before := LEAST(p_before, NOW() - INTERVAL '30 days');
    DELETE FROM ibex_core.worker_enqueue_outbox AS o
     WHERE o.status = 'poison'
       AND o.updated_at < effective_before
       AND NOT EXISTS (
           SELECT 1
             FROM ibex_core.legal_holds AS hold
            WHERE hold.org_id = o.org_id
              AND hold.cleared_at IS NULL
       );
    GET DIAGNOSTICS deleted = ROW_COUNT;
    RETURN deleted;
END;
$$;

-- ================================================================
-- worker_enqueue_outbox_requeue
-- Bounded operator/admin recovery: moves a terminal poison row back to pending
-- with attempts reset, available_at now, and the lease cleared, preserving
-- last_error. Allowed under an active legal hold. Requires an active
-- organization and takes the shared org advisory lock.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.worker_enqueue_outbox_requeue(
    p_task_id UUID,
    p_org_id UUID
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_task_id IS NULL OR p_org_id IS NULL THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_requeue: invalid parameters'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext(p_org_id::text));
    IF NOT EXISTS (
        SELECT 1
          FROM ibex_core.organizations
         WHERE id = p_org_id
           AND deleted_at IS NULL
           AND status <> 'cancelled'
    ) THEN
        RETURN FALSE;
    END IF;
    UPDATE ibex_core.worker_enqueue_outbox
       SET status = 'pending',
           attempts = 0,
           available_at = NOW(),
           locked_until = NULL,
           updated_at = NOW()
     WHERE task_id = p_task_id
       AND org_id = p_org_id
       AND status = 'poison';
    RETURN FOUND;
END;
$$;

-- ================================================================
-- worker_enqueue_outbox_lookup (D1)
-- Bounded replay lookup granted EXECUTE only to ibex_app. The table stays
-- INSERT-only for ibex_app; this definer reads the single active-org row for
-- (org_id, agent_id, dedupe_key) and returns only task_id, status, and
-- request_hash. Inside the definer current_user is ibex_service, so the tenant
-- fence is the explicit app.current_org_id GUC check: missing, empty,
-- malformed (non-UUID), or mismatched context raises insufficient_privilege
-- (42501).
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.worker_enqueue_outbox_lookup(
    p_org_id UUID,
    p_agent_id UUID,
    p_dedupe_key TEXT
)
RETURNS TABLE (
    task_id UUID,
    status TEXT,
    request_hash TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    ctx_org_text TEXT;
    ctx_org UUID;
BEGIN
    IF p_org_id IS NULL OR p_agent_id IS NULL OR p_dedupe_key IS NULL
       OR char_length(p_dedupe_key) < 1 OR char_length(p_dedupe_key) > 256 THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_lookup: invalid parameters'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    ctx_org_text := NULLIF(current_setting('app.current_org_id', true), '');
    IF ctx_org_text IS NOT NULL THEN
        BEGIN
            ctx_org := ctx_org_text::uuid;
        EXCEPTION WHEN invalid_text_representation THEN
            RAISE EXCEPTION 'worker_enqueue_outbox_lookup: app.current_org_id does not match p_org_id'
                USING ERRCODE = 'insufficient_privilege';
        END;
    END IF;
    IF ctx_org IS NULL OR ctx_org <> p_org_id THEN
        RAISE EXCEPTION 'worker_enqueue_outbox_lookup: app.current_org_id does not match p_org_id'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN QUERY
    SELECT o.task_id, o.status, o.request_hash
      FROM ibex_core.worker_enqueue_outbox AS o
      JOIN ibex_core.organizations AS org ON org.id = o.org_id
     WHERE o.org_id = p_org_id
       AND o.agent_id = p_agent_id
       AND o.dedupe_key = p_dedupe_key
       AND org.deleted_at IS NULL
       AND org.status <> 'cancelled';
END;
$$;

-- ================================================================
-- Ownership, search_path, and least-privilege grants
-- ================================================================
ALTER FUNCTION ibex_core.worker_enqueue_outbox_claim_pending(INTEGER, DOUBLE PRECISION)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.worker_enqueue_outbox_begin_delivery(UUID, UUID, INTEGER)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.worker_enqueue_outbox_ack_delivered(UUID, UUID, INTEGER)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.worker_enqueue_outbox_mark_failure(UUID, UUID, INTEGER, DOUBLE PRECISION, TEXT)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.worker_enqueue_outbox_prune_poison(TIMESTAMPTZ)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.worker_enqueue_outbox_requeue(UUID, UUID)
    OWNER TO ibex_service;
ALTER FUNCTION ibex_core.worker_enqueue_outbox_lookup(UUID, UUID, TEXT)
    OWNER TO ibex_service;

REVOKE ALL ON FUNCTION ibex_core.worker_enqueue_outbox_claim_pending(INTEGER, DOUBLE PRECISION) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.worker_enqueue_outbox_begin_delivery(UUID, UUID, INTEGER) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.worker_enqueue_outbox_ack_delivered(UUID, UUID, INTEGER) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.worker_enqueue_outbox_mark_failure(UUID, UUID, INTEGER, DOUBLE PRECISION, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.worker_enqueue_outbox_prune_poison(TIMESTAMPTZ) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.worker_enqueue_outbox_requeue(UUID, UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION ibex_core.worker_enqueue_outbox_lookup(UUID, UUID, TEXT) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION ibex_core.worker_enqueue_outbox_claim_pending(INTEGER, DOUBLE PRECISION)
    TO ibex_enqueue_dispatch;
GRANT EXECUTE ON FUNCTION ibex_core.worker_enqueue_outbox_begin_delivery(UUID, UUID, INTEGER)
    TO ibex_enqueue_dispatch;
GRANT EXECUTE ON FUNCTION ibex_core.worker_enqueue_outbox_ack_delivered(UUID, UUID, INTEGER)
    TO ibex_enqueue_dispatch;
GRANT EXECUTE ON FUNCTION ibex_core.worker_enqueue_outbox_mark_failure(UUID, UUID, INTEGER, DOUBLE PRECISION, TEXT)
    TO ibex_enqueue_dispatch;
GRANT EXECUTE ON FUNCTION ibex_core.worker_enqueue_outbox_prune_poison(TIMESTAMPTZ)
    TO ibex_enqueue_dispatch;
GRANT EXECUTE ON FUNCTION ibex_core.worker_enqueue_outbox_requeue(UUID, UUID)
    TO ibex_enqueue_dispatch;

-- Replay lookup is the request path's only read of the table (D1).
GRANT EXECUTE ON FUNCTION ibex_core.worker_enqueue_outbox_lookup(UUID, UUID, TEXT)
    TO ibex_app;

RESET lock_timeout;
