-- 000093 down: dev/rollback only. Production migrations are forward-only
-- (ADR-0098).
--
-- Refuses while any reconciling or failed_terminal row exists: dropping the
-- reconciliation columns would delete the only record of an unresolved
-- reconciliation or terminal failure, and a later up would reset
-- reconcile_attempts to 0. Claimed and finalized rows do not block the
-- rollback and keep their original columns.
--
-- Drops the index, constraints, and columns in the reverse order 000093 up
-- created them. The whole file is one implicit transaction, so a refusal
-- leaves the schema and data exactly at head.

SET lock_timeout = '5s';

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

DROP INDEX IF EXISTS ibex_core.idx_idempotency_ledger_reconcile_due;

ALTER TABLE ibex_core.idempotency_ledger
    DROP CONSTRAINT IF EXISTS idempotency_ledger_reconciling_next_attempt_check,
    DROP CONSTRAINT IF EXISTS idempotency_ledger_terminal_state_lease_check,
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
