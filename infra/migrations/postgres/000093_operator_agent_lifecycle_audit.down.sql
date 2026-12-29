-- 000093 down: drop the operator agent lifecycle audit wrapper only.
--
-- Existing ibex_core.privacy_audit_ledger rows are preserved: the ledger is
-- append-only and the trigger still refuses UPDATE/DELETE. privacy_audit_append
-- and its grants/ownership are untouched. Revert the API before applying this
-- down migration so no request calls the dropped wrapper.
DROP FUNCTION IF EXISTS ibex_core.operator_agent_audit_append(
    UUID, UUID, TEXT, UUID, TEXT, TEXT, BOOLEAN, TEXT
);
