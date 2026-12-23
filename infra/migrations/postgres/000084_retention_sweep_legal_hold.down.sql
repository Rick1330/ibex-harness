-- Dev/rollback only. Production migrations are forward-only (ADR-0098).
--
-- Restores the three 000076 function bodies byte-for-byte, so a rollback does
-- not silently keep the legal-hold predicate, and revokes the one column grant
-- 000084 added. Nothing else is dropped: the functions, their owner, and every
-- other grant pre-date 000084.

REVOKE SELECT (org_id) ON ibex_core.failed_tasks FROM ibex_service;

CREATE OR REPLACE FUNCTION ibex_core.retention_scrub_failed_tasks(p_before timestamptz)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_rows bigint;
BEGIN
    IF p_before IS NULL THEN
        RAISE EXCEPTION 'retention_scrub_failed_tasks: before is required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_before > NOW() THEN
        RAISE EXCEPTION 'retention_scrub_failed_tasks: before must be <= NOW()'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    WITH scrubbed AS (
        UPDATE ibex_core.failed_tasks
        SET args = '[]'::jsonb,
            kwargs = '{}'::jsonb,
            exception_message = '[scrubbed]',
            traceback = '[scrubbed]'
        WHERE failed_at < p_before
          AND (exception_message <> '[scrubbed]' OR traceback <> '[scrubbed]')
        RETURNING 1
    )
    SELECT count(*) INTO v_rows FROM scrubbed;

    RETURN v_rows;
END;
$$;

CREATE OR REPLACE FUNCTION ibex_core.retention_delete_failed_tasks(p_before timestamptz)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_rows bigint;
BEGIN
    IF p_before IS NULL THEN
        RAISE EXCEPTION 'retention_delete_failed_tasks: before is required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_before > NOW() THEN
        RAISE EXCEPTION 'retention_delete_failed_tasks: before must be <= NOW()'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    DELETE FROM ibex_core.failed_tasks WHERE failed_at < p_before;
    GET DIAGNOSTICS v_rows = ROW_COUNT;

    RETURN v_rows;
END;
$$;

CREATE OR REPLACE FUNCTION ibex_core.retention_delete_finalized_idempotency(p_before timestamptz)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_rows bigint;
BEGIN
    IF p_before IS NULL THEN
        RAISE EXCEPTION 'retention_delete_finalized_idempotency: before is required'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_before > NOW() THEN
        RAISE EXCEPTION 'retention_delete_finalized_idempotency: before must be <= NOW()'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    DELETE FROM ibex_core.idempotency_ledger
    WHERE state = 'finalized'
      AND updated_at < p_before;
    GET DIAGNOSTICS v_rows = ROW_COUNT;

    RETURN v_rows;
END;
$$;

-- The serialization helper exists only for the up migration's hold predicate;
-- the restored 000076 bodies do not call it.
DROP FUNCTION IF EXISTS ibex_core.retention_sweep_lock_shared();
DROP FUNCTION IF EXISTS ibex_core.retention_require_cutoff(timestamptz, text);
