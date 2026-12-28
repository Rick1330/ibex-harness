-- P1-21 / P2-12 / P2-15 follow-up: retention respects an active legal hold.
--
-- 000076 bounded the three Postgres stores but swept every expired row. A
-- tenant under an active legal hold (ibex_core.legal_holds, 000037: scope 'org'
-- only, active while cleared_at IS NULL) must keep its rows past the ordinary
-- window. This migration re-creates the same three SECURITY DEFINER functions
-- with one added predicate each; every existing guard is preserved:
--
--   * the cutoff is required and must be <= NOW();
--   * idempotency rows are deleted only when state = 'finalized';
--   * the failed_tasks scrub stays idempotent (an already-scrubbed row is
--     excluded, so a second run matches nothing).
--
-- Hold semantics: a row whose org has an active hold is preserved -- not
-- scrubbed and not deleted -- until the hold is cleared. The cutoff does not
-- move on its own, so once the hold is cleared the next sweep applies the
-- ordinary window to the row. A hold protects only its own org: another
-- tenant's expired row is swept as before. `failed_tasks.org_id` is nullable
-- and a NULL-org row belongs to no tenant, so no hold can cover it and the
-- ordinary window governs it. This adds no hold scope and no new policy: the
-- only hold consulted is the existing org-scoped one.
--
-- The functions stay cross-tenant by design (000076's recorded exception to
-- AGENTS.md §4.1): the hold predicate is per row, the sweep names no org, and
-- only `ibex_worker` holds EXECUTE. Inside the definer current_user is
-- `ibex_service`, which `rls_privacy_visible` admits (000063), so the hold
-- lookup sees every tenant's hold; `ibex_service` already holds SELECT on
-- legal_holds from 000037. One grant is added: 000076's column-scoped SELECT on
-- failed_tasks did not include org_id, which the hold predicate now reads.
--
-- Concurrency: the sweep and hold creation serialize on one advisory key.
-- Each function takes `ibex_core.retention_sweep_lock_shared()` (shared mode)
-- for its transaction, and the hold setter takes the same key exclusively
-- (services/api/app/services/legal_holds.py). A hold committed before a sweep
-- statement is therefore visible to it, and a hold created during a sweep
-- waits for the sweep instead of being missed. This is deliberately not a
-- table lock on legal_holds: the purge path also touches that table and an
-- exclusive table lock would risk a deadlock with it.
--
-- The helper is also the owner guard: the hold predicate relies on FORCE RLS
-- admitting the `ibex_service` definer identity. If a future migration
-- re-owns these functions, the helper raises instead of silently skipping
-- every hold.

SET LOCAL lock_timeout = '5s';

-- ================================================================
-- retention_sweep_lock_shared
-- The advisory key "ibex_core.retention_sweep" is the serialization point
-- between every retention window and legal-hold creation. It locks no table.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.retention_sweep_lock_shared()
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF current_user <> 'ibex_service' THEN
        RAISE EXCEPTION 'retention_sweep_lock_shared: must run as ibex_service, not %', current_user
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    PERFORM pg_advisory_xact_lock_shared(hashtext('ibex_core.retention_sweep'));
END;
$$;

ALTER FUNCTION ibex_core.retention_sweep_lock_shared() OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.retention_sweep_lock_shared() FROM PUBLIC;

-- ================================================================
-- retention_require_cutoff
-- One validation for the three windows: the cutoff is required and never in
-- the future. A future cutoff would delete or scrub rows the window has not
-- reached.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.retention_require_cutoff(p_before timestamptz, p_label text)
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF p_before IS NULL THEN
        RAISE EXCEPTION '%: before is required', p_label
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_before > NOW() THEN
        RAISE EXCEPTION '%: before must be <= NOW()', p_label
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
END;
$$;

ALTER FUNCTION ibex_core.retention_require_cutoff(timestamptz, text) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.retention_require_cutoff(timestamptz, text) FROM PUBLIC;

-- ================================================================
-- retention_scrub_failed_tasks
-- Overwrites the payload-bearing columns of every dead-letter row older than
-- the scrub window, except rows whose org has an active legal hold. The
-- NULL-org arm is explicit: a row that belongs to no tenant can be held by
-- none, so it stays on the ordinary window.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.retention_scrub_failed_tasks(p_before timestamptz)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_rows bigint;
    v_scrubbed constant text := '[scrubbed]';
BEGIN
    PERFORM ibex_core.retention_require_cutoff(p_before, 'retention_scrub_failed_tasks');
    PERFORM ibex_core.retention_sweep_lock_shared();

    WITH scrubbed AS (
        UPDATE ibex_core.failed_tasks AS ft
        SET args = '[]'::jsonb,
            kwargs = '{}'::jsonb,
            exception_message = v_scrubbed,
            traceback = v_scrubbed
        WHERE ft.failed_at < p_before
          AND (ft.exception_message <> v_scrubbed OR ft.traceback <> v_scrubbed)
          AND (
              ft.org_id IS NULL
              OR NOT EXISTS (
                  SELECT 1
                  FROM ibex_core.legal_holds AS hold
                  WHERE hold.org_id = ft.org_id
                    AND hold.cleared_at IS NULL
              )
          )
        RETURNING 1
    )
    SELECT count(*) INTO v_rows FROM scrubbed;

    RETURN v_rows;
END;
$$;

ALTER FUNCTION ibex_core.retention_scrub_failed_tasks(timestamptz) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.retention_scrub_failed_tasks(timestamptz) FROM PUBLIC;

-- ================================================================
-- retention_delete_failed_tasks
-- Drops dead-letter rows past the retention window, except rows whose org has
-- an active legal hold. A NULL-org row is covered by no hold.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.retention_delete_failed_tasks(p_before timestamptz)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_rows bigint;
BEGIN
    PERFORM ibex_core.retention_require_cutoff(p_before, 'retention_delete_failed_tasks');
    PERFORM ibex_core.retention_sweep_lock_shared();

    DELETE FROM ibex_core.failed_tasks AS ft
    WHERE ft.failed_at < p_before
      AND (
          ft.org_id IS NULL
          OR NOT EXISTS (
              SELECT 1
              FROM ibex_core.legal_holds AS hold
              WHERE hold.org_id = ft.org_id
                AND hold.cleared_at IS NULL
          )
      );
    GET DIAGNOSTICS v_rows = ROW_COUNT;

    RETURN v_rows;
END;
$$;

ALTER FUNCTION ibex_core.retention_delete_failed_tasks(timestamptz) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.retention_delete_failed_tasks(timestamptz) FROM PUBLIC;

-- ================================================================
-- retention_delete_finalized_idempotency
-- Removes finalized replay records past the ledger window, except rows whose
-- organization has an active legal hold. The `finalized` predicate stays the
-- safety rule: a claimed or reconciling row is in-flight work and is never
-- eligible, held or not.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.retention_delete_finalized_idempotency(p_before timestamptz)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_rows bigint;
BEGIN
    PERFORM ibex_core.retention_require_cutoff(p_before, 'retention_delete_finalized_idempotency');
    PERFORM ibex_core.retention_sweep_lock_shared();

    DELETE FROM ibex_core.idempotency_ledger AS ledger
    WHERE ledger.state = 'finalized'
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

ALTER FUNCTION ibex_core.retention_delete_finalized_idempotency(timestamptz) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.retention_delete_finalized_idempotency(timestamptz) FROM PUBLIC;

-- The only new table privilege: the failed_tasks hold predicate reads org_id,
-- and 000076's column-scoped SELECT grant omitted it. ibex_service's SELECT on
-- legal_holds comes from 000037, and the EXECUTE grants to ibex_worker are
-- 000076's.
GRANT SELECT (org_id) ON ibex_core.failed_tasks TO ibex_service;

GRANT EXECUTE ON FUNCTION ibex_core.retention_scrub_failed_tasks(timestamptz) TO ibex_worker;
GRANT EXECUTE ON FUNCTION ibex_core.retention_delete_failed_tasks(timestamptz) TO ibex_worker;
GRANT EXECUTE ON FUNCTION ibex_core.retention_delete_finalized_idempotency(timestamptz) TO ibex_worker;
