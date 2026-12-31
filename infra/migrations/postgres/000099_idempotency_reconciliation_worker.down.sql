-- 000099 down: dev/rollback only. Production migrations are forward-only
-- (ADR-0098).
--
-- Drops the six reconciliation worker helpers, revokes and drops the
-- ibex_idempotency_reconcile capability role, and leaves ibex_core.idempotency_ledger
-- rows and the 000093-000096 reconciliation schema untouched. A later up
-- recreates the role and functions; unresolved reconciling/failed_terminal rows
-- remain on the ledger for that worker to claim.

SET lock_timeout = '5s';

DROP FUNCTION IF EXISTS ibex_core.retention_delete_terminal_idempotency(TIMESTAMPTZ);
DROP FUNCTION IF EXISTS ibex_core.idempotency_reconcile_finalize(UUID, UUID, BIGINT, INTEGER, BYTEA);
DROP FUNCTION IF EXISTS ibex_core.idempotency_reconcile_fail_terminal(UUID, UUID, BIGINT, TEXT, TEXT);
DROP FUNCTION IF EXISTS ibex_core.idempotency_reconcile_release(UUID, UUID, BIGINT);
DROP FUNCTION IF EXISTS ibex_core.idempotency_reconcile_retry(UUID, UUID, BIGINT, TIMESTAMPTZ, TEXT);
DROP FUNCTION IF EXISTS ibex_core.idempotency_reconcile_claim(TEXT[], INTEGER, DOUBLE PRECISION, INTEGER);

REVOKE USAGE ON SCHEMA ibex_core FROM ibex_idempotency_reconcile;
REVOKE ibex_idempotency_reconcile FROM ibex_worker;
REVOKE ibex_idempotency_reconcile FROM ibex_app, ibex_runtime, ibex_bootstrap,
    ibex_service, ibex_purge, ibex_evidence_relay, ibex_auth, ibex_erasure,
    ibex_usage_export;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_idempotency_reconcile') THEN
        BEGIN
            -- DROP ROLE removes memberships atomically on success. When another
            -- database in the cluster still depends on the role the drop fails;
            -- leave it for that database rather than breaking its access.
            DROP ROLE ibex_idempotency_reconcile;
        EXCEPTION WHEN dependent_objects_still_exist THEN
            NULL;
        END;
    END IF;
END
$$;

RESET lock_timeout;
