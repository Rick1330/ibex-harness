-- RQ3 stage 2 (S04 residual): per-org, purpose-bound API-to-AuthService
-- credentials.
--
-- The two static install-wide secrets split the authority by purpose, but one
-- value was still accepted for every organization. Each credential row here is
-- bound to exactly one organization and one purpose (auth_lifecycle for
-- Validate/Revoke/ConsumeStepUp, auth_issue for IssueOperatorSession). The
-- bearer value is a high-entropy machine secret, so the stored digest is
-- SHA-256 rather than the Argon2id used for low-entropy user credentials:
-- a 256-bit random value is not brute-forced, and the auth interceptor pays one
-- indexed lookup per operator-session call instead of an Argon2 derivation.
--
-- Rotation replaces the digest on the (org_id, purpose) row in one transaction;
-- the previous value stops validating immediately. A revoked row stays
-- invisible to the lookup reader. A credential value (digest) is globally
-- unique, so the same secret can never be minted for two organizations or two
-- purposes.

SET lock_timeout = '5s';

CREATE TABLE ibex_core.service_credentials (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      UUID NOT NULL REFERENCES ibex_core.organizations(id) ON DELETE CASCADE,
    purpose     TEXT NOT NULL CHECK (purpose IN ('auth_lifecycle', 'auth_issue')),
    token_hash  BYTEA NOT NULL CHECK (octet_length(token_hash) = 32),
    is_revoked  BOOLEAN NOT NULL DEFAULT FALSE,
    revoked_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT service_credentials_hash_unique UNIQUE (token_hash),
    CONSTRAINT service_credentials_org_purpose_unique UNIQUE (org_id, purpose),
    CHECK (
        (is_revoked = FALSE AND revoked_at IS NULL)
        OR (is_revoked = TRUE AND revoked_at IS NOT NULL)
    )
);

CREATE INDEX idx_service_credentials_org_id
    ON ibex_core.service_credentials(org_id);

-- Permanent revocation history. The live row holds one digest per
-- (org, purpose), so rotating a revoked value would otherwise forget that the
-- old digest was revoked and a later bootstrap could re-mint it. The trigger
-- below records every explicit revoke, and the upsert refuses any recorded
-- digest for every organization and purpose.
CREATE TABLE ibex_core.service_credential_revocations (
    token_hash BYTEA PRIMARY KEY CHECK (octet_length(token_hash) = 32),
    org_id     UUID NOT NULL REFERENCES ibex_core.organizations(id) ON DELETE CASCADE,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_service_credential_revocations_org_id
    ON ibex_core.service_credential_revocations(org_id);

ALTER TABLE ibex_core.service_credential_revocations ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.service_credential_revocations FORCE ROW LEVEL SECURITY;

CREATE POLICY service_credential_revocations_isolation
    ON ibex_core.service_credential_revocations
    USING (ibex_core.rls_org_visible(org_id))
    WITH CHECK (ibex_core.rls_org_visible(org_id));

REVOKE ALL ON TABLE ibex_core.service_credential_revocations FROM PUBLIC;
GRANT SELECT, INSERT ON ibex_core.service_credential_revocations TO ibex_service;
-- Org deletion removes the history with the organization; the purge role
-- never reads a digest.
GRANT SELECT (org_id), DELETE ON ibex_core.service_credential_revocations TO ibex_purge;

-- Runs on every explicit revoke, as the definer, so an authorized revoker does
-- not need INSERT on the history table.
CREATE OR REPLACE FUNCTION ibex_core.record_service_credential_revocation()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF NEW.is_revoked AND NOT OLD.is_revoked THEN
        INSERT INTO ibex_core.service_credential_revocations (token_hash, org_id)
        VALUES (OLD.token_hash, OLD.org_id)
        ON CONFLICT (token_hash) DO NOTHING;
    END IF;
    RETURN NEW;
END;
$$;

ALTER FUNCTION ibex_core.record_service_credential_revocation() OWNER TO ibex_service;

CREATE TRIGGER service_credentials_revocation_history
    AFTER UPDATE ON ibex_core.service_credentials
    FOR EACH ROW EXECUTE FUNCTION ibex_core.record_service_credential_revocation();

CREATE TRIGGER service_credentials_updated_at
    BEFORE UPDATE ON ibex_core.service_credentials
    FOR EACH ROW EXECUTE FUNCTION ibex_core.set_updated_at();

ALTER TABLE ibex_core.service_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.service_credentials FORCE ROW LEVEL SECURITY;

CREATE POLICY service_credentials_isolation ON ibex_core.service_credentials
    USING (ibex_core.rls_org_visible(org_id))
    WITH CHECK (ibex_core.rls_org_visible(org_id));

COMMENT ON TABLE ibex_core.service_credentials IS
    'Per-org, purpose-bound service credentials for AuthService callers (ADR-0103); SHA-256 digests of 256-bit random values, never plaintext.';

-- The only table grant is to the owner identity of the definer functions.
-- Capability logins reach the table only through the two SECURITY DEFINER
-- functions below; the lookup readers validate the input digest length and
-- return active rows only (no revocation oracle).
REVOKE ALL ON TABLE ibex_core.service_credentials FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON ibex_core.service_credentials TO ibex_service;

-- The org-deletion saga runs as ibex_purge under the org GUC and deletes the
-- tenant's credential rows before the organization is soft-cancelled. Only the
-- org id is readable; the digest stays out of the purge role's reach.
GRANT SELECT (org_id), DELETE ON ibex_core.service_credentials TO ibex_purge;

-- ================================================================
-- auth_find_service_credential_by_hash
-- AuthService interceptor lookup. Returns the active row for one digest;
-- revoked rows and soft-deleted organizations are invisible.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.auth_find_service_credential_by_hash(p_hash BYTEA)
RETURNS TABLE (
    credential_id TEXT,
    org_id        TEXT,
    org_status    TEXT,
    purpose       TEXT,
    token_hash    BYTEA
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    c_invalid_parameter CONSTANT TEXT := 'invalid_parameter_value';
BEGIN
    IF p_hash IS NULL OR octet_length(p_hash) <> 32 THEN
        RAISE EXCEPTION
            'auth_find_service_credential_by_hash: token hash must be 32 bytes'
            USING ERRCODE = c_invalid_parameter;
    END IF;

    RETURN QUERY
    SELECT c.id::text,
           c.org_id::text,
           o.status,
           c.purpose,
           c.token_hash
    FROM ibex_core.service_credentials c
    INNER JOIN ibex_core.organizations o ON o.id = c.org_id
    WHERE c.token_hash = p_hash
      AND c.is_revoked = false
      AND o.deleted_at IS NULL
      AND o.status = 'active'
    LIMIT 1;
END;
$$;

ALTER FUNCTION ibex_core.auth_find_service_credential_by_hash(BYTEA) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.auth_find_service_credential_by_hash(BYTEA) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ibex_core.auth_find_service_credential_by_hash(BYTEA) TO ibex_auth;

-- ================================================================
-- bootstrap_upsert_service_credential
-- Bootstrap/reconcile writer for one (organization, purpose) credential.
--
-- Outcomes:
--   inserted      no row existed and the digest was recorded
--   unchanged     the active row already holds this digest (idempotent rerun)
--   rotated       a different digest replaced the stored digest; the previous
--                 value stops validating immediately (including after revocation,
--                 where a fresh value is the recovery path)
--   revoked_refused  the same digest as a revoked row; never resurrect a value
--                    the operator revoked
--   hash_conflict the digest already belongs to another organization or purpose
--   org_missing   the organization does not exist or is soft-deleted
--
-- The caller is the installation-level `ibex_bootstrap` login, the same trust
-- boundary as the other bootstrap definers: it may seed or rotate any existing
-- organization's rows, so this login is protected as an installation owner
-- credential. It still cannot reuse one digest across organizations or
-- purposes, cannot revive a revoked digest, and cannot write an unknown purpose.
-- ================================================================
CREATE OR REPLACE FUNCTION ibex_core.bootstrap_upsert_service_credential(
    p_org_id  UUID,
    p_purpose TEXT,
    p_hash    BYTEA
)
RETURNS TABLE (
    outcome       TEXT,
    credential_id UUID
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    c_invalid_parameter CONSTANT TEXT := 'invalid_parameter_value';
    v_id         UUID;
    v_hash       BYTEA;
    v_revoked    BOOLEAN;
    v_org_active BOOLEAN;
BEGIN
    IF p_purpose IS NULL OR p_purpose NOT IN ('auth_lifecycle', 'auth_issue') THEN
        RAISE EXCEPTION
            'bootstrap_upsert_service_credential: purpose must be auth_lifecycle or auth_issue'
            USING ERRCODE = c_invalid_parameter;
    END IF;
    IF p_hash IS NULL OR octet_length(p_hash) <> 32 THEN
        RAISE EXCEPTION
            'bootstrap_upsert_service_credential: token hash must be 32 bytes'
            USING ERRCODE = c_invalid_parameter;
    END IF;

    -- Lock order: organization, then digest, in every caller of this function.
    -- The digest lock serializes concurrent writers for the same credential
    -- value across organizations; a hashtext collision only over-serializes.
    PERFORM pg_advisory_xact_lock(hashtext(p_org_id::text));
    PERFORM pg_advisory_xact_lock(hashtext(encode(p_hash, 'hex')));

    SELECT (o.deleted_at IS NULL)
      INTO v_org_active
      FROM ibex_core.organizations o
     WHERE o.id = p_org_id;
    IF NOT FOUND OR v_org_active IS NOT TRUE THEN
        RETURN QUERY SELECT 'org_missing'::text, NULL::uuid;
        RETURN;
    END IF;

    -- A digest that was ever explicitly revoked can never be minted again,
    -- even after its live row was rotated to a fresh value.
    IF EXISTS (
        SELECT 1
          FROM ibex_core.service_credential_revocations h
         WHERE h.token_hash = p_hash
    ) THEN
        RETURN QUERY SELECT 'revoked_refused'::text, NULL::uuid;
        RETURN;
    END IF;

    -- Same digest in another organization or purpose is never allowed: the
    -- credential would otherwise belong to two authorities. The response never
    -- names the other organization or purpose.
    IF EXISTS (
        SELECT 1
          FROM ibex_core.service_credentials c
         WHERE c.token_hash = p_hash
           AND (c.org_id <> p_org_id OR c.purpose <> p_purpose)
    ) THEN
        RETURN QUERY SELECT 'hash_conflict'::text, NULL::uuid;
        RETURN;
    END IF;

    SELECT c.id, c.token_hash, c.is_revoked
      INTO v_id, v_hash, v_revoked
      FROM ibex_core.service_credentials c
     WHERE c.org_id = p_org_id
       AND c.purpose = p_purpose
     FOR UPDATE;

    IF FOUND THEN
        IF v_hash = p_hash THEN
            IF v_revoked THEN
                RETURN QUERY SELECT 'revoked_refused'::text, v_id;
                RETURN;
            END IF;
            RETURN QUERY SELECT 'unchanged'::text, v_id;
            RETURN;
        END IF;

        UPDATE ibex_core.service_credentials
           SET token_hash = p_hash,
               is_revoked = false,
               revoked_at = NULL,
               updated_at = NOW()
         WHERE id = v_id
           AND org_id = p_org_id;
        RETURN QUERY SELECT 'rotated'::text, v_id;
        RETURN;
    END IF;

    INSERT INTO ibex_core.service_credentials (org_id, purpose, token_hash)
    VALUES (p_org_id, p_purpose, p_hash)
    RETURNING id INTO v_id;

    RETURN QUERY SELECT 'inserted'::text, v_id;
END;
$$;

ALTER FUNCTION ibex_core.bootstrap_upsert_service_credential(UUID, TEXT, BYTEA) OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.bootstrap_upsert_service_credential(UUID, TEXT, BYTEA) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ibex_core.bootstrap_upsert_service_credential(UUID, TEXT, BYTEA) TO ibex_bootstrap;

-- The migration connection is reused for later steps: do not leak the
-- five-second lock budget past this file (000080/000081 do the same).
RESET lock_timeout;
