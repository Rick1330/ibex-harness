-- Rollback removes the per-agent memory service token definer. Rows already
-- written stay in ibex_core.tokens; a rerun of an older bootstrap binary cannot
-- reconcile them until the migration is applied again.
SET lock_timeout = '5s';

DROP FUNCTION IF EXISTS ibex_core.bootstrap_upsert_agent_service_token(uuid, uuid, text, text, bigint);
REVOKE UPDATE (id) ON ibex_core.agents FROM ibex_service;

-- The migration connection is reused for later steps: do not leak the
-- five-second lock budget past this file (000082 does the same).
RESET lock_timeout;
