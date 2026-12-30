-- 000093 down: dev/rollback only. Production migrations are forward-only
-- (ADR-0098).
--
-- Refuses while any reconciling or failed_terminal row exists: dropping the
-- reconciliation columns would delete the only record of an unresolved
-- reconciliation or terminal failure, and a later up would reset
-- reconcile_attempts to 0. Claimed and finalized rows do not block the
-- rollback and keep their original columns.
--
-- Drops the constraints and columns in the reverse order 000093 up created
-- them. The whole file is one implicit transaction, so a refusal leaves the
-- schema and data exactly at head. The partial index is owned by 000095: its
-- down migration drops it, and down runs 000096 -> 000095 -> 000094 -> 000093.
--
-- Follows 000080's guard conventions. `idempotency_ledger` is ENABLE and FORCE
-- row level security with `USING rls_org_visible(organization_id)`, and a
-- migration session sets neither the tenant GUC nor the `ibex_service` role, so
-- a role subject to the policy would read zero rows here. `row_security = off`
-- makes such a read raise instead of returning zero rows, failing closed rather
-- than dropping columns whose contents it could not see.
--
-- The ACCESS EXCLUSIVE lock is taken before the guard so an in-flight writer
-- that commits a reconciling/failed_terminal row is waited on and visible to
-- the guard's READ COMMITTED snapshot, instead of the guard reading a stale
-- verdict and DROP COLUMN waiting behind that writer. `SET`, not `SET LOCAL`:
-- the file is one implicit multi-statement transaction, and the driver reuses
-- the connection, so both settings are RESET before the file ends. lock_timeout
-- is set first so it also bounds the LOCK wait.

SET lock_timeout = '5s';
SET row_security = off;

LOCK TABLE ibex_core.idempotency_ledger IN ACCESS EXCLUSIVE MODE;

DO $$
DECLARE
    v_reconciling BIGINT;
    v_failed_terminal BIGINT;
BEGIN
    SELECT
        COUNT(*) FILTER (WHERE state = 'reconciling'),
        COUNT(*) FILTER (WHERE state = 'failed_terminal')
      INTO v_reconciling, v_failed_terminal
      FROM ibex_core.idempotency_ledger;

    IF v_reconciling > 0 OR v_failed_terminal > 0 THEN
        RAISE EXCEPTION
            'refusing destructive 000093 rollback after idempotency reconciliation state exists '
            '(reconciling=%, failed_terminal=%). Resolve or drain those rows before rolling back.',
            v_reconciling, v_failed_terminal;
    END IF;
END;
$$;

RESET row_security;

ALTER TABLE ibex_core.idempotency_ledger
    DROP CONSTRAINT IF EXISTS idempotency_ledger_reconcile_state_check,
    DROP CONSTRAINT IF EXISTS idempotency_ledger_reconcile_last_error_check,
    DROP CONSTRAINT IF EXISTS idempotency_ledger_reconcile_reason_check,
    DROP CONSTRAINT IF EXISTS idempotency_ledger_reconcile_attempts_check,
    DROP CONSTRAINT IF EXISTS idempotency_ledger_operation_scope_check;

ALTER TABLE ibex_core.idempotency_ledger
    DROP COLUMN IF EXISTS reconcile_last_error,
    DROP COLUMN IF EXISTS reconcile_lease_expires_at,
    DROP COLUMN IF EXISTS reconcile_next_attempt_at,
    DROP COLUMN IF EXISTS reconcile_reason,
    DROP COLUMN IF EXISTS reconcile_attempts,
    DROP COLUMN IF EXISTS operation_scope;

RESET lock_timeout;
