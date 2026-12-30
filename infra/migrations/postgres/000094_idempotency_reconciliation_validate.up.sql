-- Validate the reconciliation CHECK constraints added NOT VALID in 000093.
--
-- Separate file for lock scope: VALIDATE takes SHARE UPDATE EXCLUSIVE and
-- scans the table concurrently with writes, and because 000093 committed its
-- own transaction its ACCESS EXCLUSIVE lock is already released. One file is
-- one implicit transaction, so all five validations share this file's lock
-- window rather than 000093's exclusive one.
--
-- Each constraint is already enforced for new writes; validation only proves
-- existing rows satisfy it and lets the planner trust it. A legacy row in
-- reconciling/failed_terminal fails here loudly instead of being given an
-- invented reconciliation schedule.
ALTER TABLE ibex_core.idempotency_ledger
    VALIDATE CONSTRAINT idempotency_ledger_operation_scope_check,
    VALIDATE CONSTRAINT idempotency_ledger_reconcile_attempts_check,
    VALIDATE CONSTRAINT idempotency_ledger_reconcile_reason_check,
    VALIDATE CONSTRAINT idempotency_ledger_reconcile_last_error_check,
    VALIDATE CONSTRAINT idempotency_ledger_reconcile_state_check;
