-- GAP-001 / ADR-0104: idempotency ledger reconciliation bookkeeping (M2a).
--
-- Additive on ibex_core.idempotency_ledger: the server-assigned
-- operation_scope and the reconcile fields the reconciliation worker reads,
-- plus the named CHECK invariants on those fields. The partial index for due
-- reconciling rows is built CONCURRENTLY in 000095 and guarded by 000096.
-- Existing claimed/finalized rows are valid unchanged: operation_scope and the
-- reconcile timestamp/reason/error columns stay NULL, and reconcile_attempts
-- defaults to 0. A legacy row whose operation_scope is NULL is never
-- auto-reconciled by the worker policy.
--
-- A legacy row already in reconciling/failed_terminal would violate the new
-- state invariants; those states are schema-only before this migration (no
-- adapter writes them), so 000094's validation fails the migration loudly
-- instead of inventing a schedule for a row that should not exist.
--
-- Every CHECK constraint is added NOT VALID: it takes only a brief catalog
-- lock, is enforced for new writes immediately, and does not scan the table.
-- Validation runs in 000094, deliberately a separate migration: one file is
-- one implicit transaction, so validating here would hold an ACCESS EXCLUSIVE
-- lock for the whole scan (000060/000061 use the same split). This file is one
-- transaction that does brief catalog work only.
-- The partial index is not created here; 000095 builds it CONCURRENTLY because
-- CREATE INDEX CONCURRENTLY is illegal inside this file's implicit transaction.
-- lock_timeout is SET/RESET as in 000080 so a waiting ALTER fails fast instead
-- of queueing readers behind a long-lived writer.
--
-- This is the schema slice only. The least-privilege worker capability role,
-- the SECURITY DEFINER reconcile functions, and hold-aware failed_terminal
-- retention land in a later worker migration (M2b).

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
            OR char_length(operation_scope) BETWEEN 1 AND 128) NOT VALID,
    ADD CONSTRAINT idempotency_ledger_reconcile_attempts_check
        CHECK (reconcile_attempts >= 0) NOT VALID,
    ADD CONSTRAINT idempotency_ledger_reconcile_reason_check
        CHECK (reconcile_reason IS NULL
            OR char_length(reconcile_reason) <= 128) NOT VALID,
    ADD CONSTRAINT idempotency_ledger_reconcile_last_error_check
        CHECK (reconcile_last_error IS NULL
            OR char_length(reconcile_last_error) <= 256) NOT VALID,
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
        ) NOT VALID;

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
