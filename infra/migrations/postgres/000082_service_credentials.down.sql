-- Rollback removes per-org AuthService credentials. A deployment that has not
-- yet retired its static tokens cannot restore them from this migration; the
-- down path is for a schema rollback in a test or pre-rollout environment only.
SET lock_timeout = '5s';

DROP FUNCTION IF EXISTS ibex_core.bootstrap_upsert_service_credential(UUID, TEXT, BYTEA);
DROP FUNCTION IF EXISTS ibex_core.auth_find_service_credential_by_hash(BYTEA);

DROP TRIGGER IF EXISTS service_credentials_revocation_history ON ibex_core.service_credentials;
DROP FUNCTION IF EXISTS ibex_core.record_service_credential_revocation();
DROP POLICY IF EXISTS service_credentials_isolation ON ibex_core.service_credentials;
DROP TRIGGER IF EXISTS service_credentials_updated_at ON ibex_core.service_credentials;
DROP TABLE IF EXISTS ibex_core.service_credentials;
DROP TABLE IF EXISTS ibex_core.service_credential_revocations;

-- The migration connection is reused for later steps: do not leak the
-- five-second lock budget past this file (000080/000081 do the same).
RESET lock_timeout;
