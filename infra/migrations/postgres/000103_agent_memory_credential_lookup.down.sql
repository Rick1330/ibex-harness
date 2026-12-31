-- Rollback removes the sealed per-agent memory credential table, its four
-- functions and the ibex_context capability login. Tokens, agents and
-- organizations are untouched: rows already written to ibex_core.tokens stay
-- (the sealed table drop leaves the managed token rows active); a rerun of the
-- migration recreates the table empty.
--
-- Dev/rollback only. Production migrations are forward-only (ADR-0098).
SET lock_timeout = '5s';

DROP FUNCTION IF EXISTS ibex_core.lookup_agent_memory_credential(uuid, uuid);
DROP FUNCTION IF EXISTS ibex_core.bootstrap_reconcile_agent_memory_credentials(uuid);
DROP FUNCTION IF EXISTS ibex_core.bootstrap_upsert_agent_memory_credential(uuid, uuid, uuid, text, bytea, bytea);
DROP FUNCTION IF EXISTS ibex_core.bootstrap_upsert_agent_memory_token(uuid, uuid, text, text, bigint);

DROP TRIGGER IF EXISTS agent_memory_credentials_updated_at ON ibex_core.agent_memory_credentials;
DROP POLICY IF EXISTS agent_memory_credentials_isolation ON ibex_core.agent_memory_credentials;
DROP TABLE IF EXISTS ibex_core.agent_memory_credentials;

REVOKE USAGE ON SCHEMA ibex_core FROM ibex_context;
REVOKE ibex_context
    FROM ibex_app, ibex_runtime, ibex_worker, ibex_bootstrap, ibex_auth,
         ibex_service, ibex_purge, ibex_evidence_relay, ibex_erasure,
         ibex_usage_export, ibex_idempotency_reconcile;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_context') THEN
        BEGIN
            -- Drop grants/ownership this database holds for the role; the role
            -- itself is cluster-global and another database may still use it.
            DROP OWNED BY ibex_context;
        EXCEPTION WHEN dependent_objects_still_exist THEN
            NULL;
        END;
        BEGIN
            -- DROP ROLE removes memberships atomically on success. When another
            -- database in the cluster still depends on the role the drop fails;
            -- leave it for that database rather than breaking its access.
            DROP ROLE ibex_context;
        EXCEPTION WHEN dependent_objects_still_exist THEN
            NULL;
        END;
    END IF;
END
$$;

RESET lock_timeout;
