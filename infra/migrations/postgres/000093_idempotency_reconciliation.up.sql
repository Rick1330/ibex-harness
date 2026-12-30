-- GAP-001 / ADR-0104: idempotency ledger reconciliation bookkeeping (M2a).
--
-- Additive on ibex_core.idempotency_ledger: the server-assigned
-- operation_scope and the reconcile fields the reconciliation worker reads,
-- the named CHECK invariants on those fields, and the partial index for due
-- reconciling rows. Existing claimed/finalized rows are valid unchanged:
-- operation_scope and the reconcile timestamp/reason/error columns stay NULL,
-- and reconcile_attempts defaults to 0. A legacy row whose operation_scope is
-- NULL is never auto-reconciled by the worker policy.
--
-- A legacy row already in reconciling/failed_terminal would violate the new
-- state invariants; those states are schema-only before this migration (no
-- adapter writes them), so the validated CHECKs fail the migration loudly
-- instead of inventing a schedule for a row that should not exist.
--
-- The whole file is one implicit transaction (golang-migrate sends it through
-- one ExecContext), so CREATE INDEX CONCURRENTLY is illegal here; a plain
-- CREATE INDEX is atomic with the ALTERs and rolls back with them on failure.
-- lock_timeout is SET/RESET as in 000080 so a waiting ALTER fails fast instead
-- of queueing readers behind a long-lived writer.
--
-- This is the schema slice only. The least-privilege worker capability role,
-- the SECURITY DEFINER reconcile functions, and hold-aware failed_terminal
-- retention land in the M2b worker migration 000094.

SET lock_timeout = '5s';

ALTER TABLE ibex_core.idempotency_ledger
    ADD COLUMN operation_scope TEXT,
    ADD COLUMN reconcile_attempts INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN reconcile_reason TEXT,
    ADD COLUMN reconcile_next_attempt_at TIMESTAMPTZ,
    ADD COLUMN reconcile_lease_expires_at TIMESTAMPTZ,
    ADD COLUMN reconcile_last_error TEXT;

ALTER TABLE ibex_core.idempotency_ledger
    ADD CONSTRAINT idempotency_ledger_operation_scope_check
        CHECK (operation_scope IS NULL
            OR char_length(operation_scope) BETWEEN 1 AND 128),
    ADD CONSTRAINT idempotency_ledger_reconcile_attempts_check
        CHECK (reconcile_attempts >= 0),
    ADD CONSTRAINT idempotency_ledger_reconcile_reason_check
        CHECK (reconcile_reason IS NULL
            OR char_length(reconcile_reason) <= 128),
    ADD CONSTRAINT idempotency_ledger_reconcile_last_error_check
        CHECK (reconcile_last_error IS NULL
            OR char_length(reconcile_last_error) <= 256),
    ADD CONSTRAINT idempotency_ledger_reconcile_state_check
        CHECK (
            CASE state
                WHEN 'reconciling' THEN
                    lease_expires_at IS NULL
                    AND reconcile_next_attempt_at IS NOT NULL
                WHEN 'failed_terminal' THEN
                    lease_expires_at IS NULL
                ELSE TRUE
            END
        );

CREATE INDEX idx_idempotency_ledger_reconcile_due
    ON ibex_core.idempotency_ledger (reconcile_next_attempt_at)
    WHERE state = 'reconciling';

COMMENT ON COLUMN ibex_core.idempotency_ledger.operation_scope IS
    'Server-assigned operation identity from the fixed registry (chat.completion, session.terminate, worker.extraction.enqueue, memory.create, management.agent.mutation); NULL on legacy rows, which are never auto-reconciled.';
COMMENT ON COLUMN ibex_core.idempotency_ledger.reconcile_attempts IS
    'Number of reconciliation attempts made for a reconciling row; starts at 0 and never negative.';
COMMENT ON COLUMN ibex_core.idempotency_ledger.reconcile_reason IS
    'Short reason the row entered reconciliation; NULL when not reconciling.';
COMMENT ON COLUMN ibex_core.idempotency_ledger.reconcile_next_attempt_at IS
    'When the reconciliation worker may next process a reconciling row; required when state = reconciling.';
COMMENT ON COLUMN ibex_core.idempotency_ledger.reconcile_lease_expires_at IS
    'Lease expiry held by the reconciliation worker while it processes a reconciling row.';
COMMENT ON COLUMN ibex_core.idempotency_ledger.reconcile_last_error IS
    'Sanitized last reconciliation error; content-free, bounded to 256 chars.';

RESET lock_timeout;
