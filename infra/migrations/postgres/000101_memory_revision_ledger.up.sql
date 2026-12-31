-- GAP-007 provisional memory revision ledger (not an accepted contract).
--
-- Append-only history of memory lifecycle transitions. The memory write path
-- writes one row here with every memory_lifecycle_outbox event in the same
-- transaction, and the org-purge statement writes both rows for a memory it
-- deletes. The outbox remains the delivery/erasure worklist; this table is the
-- durable history the operator read consumes. No payload or content is stored,
-- only normalized lifecycle metadata.

SET LOCAL lock_timeout = '5s';

CREATE TABLE ibex_core.memory_revision_ledger (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- Intentionally not FK-cascaded: history must outlive organization cleanup.
    org_id UUID NOT NULL,
    memory_id UUID NOT NULL,
    revision BIGINT NOT NULL CHECK (revision > 0),
    schema_version SMALLINT NOT NULL DEFAULT 1 CHECK (schema_version = 1),
    event_type TEXT NOT NULL CHECK (event_type IN (
        'created', 'quarantined', 'content_updated', 'superseded', 'forgotten', 'expired', 'purged'
    )),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, memory_id, revision)
);

-- Backfill the history already recorded in the outbox. The unique key makes
-- this idempotent if the migration is replayed against a partially populated table.
INSERT INTO ibex_core.memory_revision_ledger (
    org_id, memory_id, revision, schema_version, event_type, occurred_at
)
SELECT org_id, memory_id, revision, schema_version, event_type, occurred_at
FROM ibex_core.memory_lifecycle_outbox
ON CONFLICT (org_id, memory_id, revision) DO NOTHING;

ALTER TABLE ibex_core.memory_revision_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.memory_revision_ledger FORCE ROW LEVEL SECURITY;
CREATE POLICY memory_revision_ledger_isolation
    ON ibex_core.memory_revision_ledger
    USING (ibex_core.rls_org_visible(org_id))
    WITH CHECK (ibex_core.rls_org_visible(org_id));

-- Append-only for every non-owner identity. The migration owner (ibex) keeps
-- the usual direct owner-SQL escape hatch for destructive test cleanup, but the
-- application, service, and purge identities can only insert/read within their
-- own tenant. The trigger is defense-in-depth even where grants already deny
-- UPDATE/DELETE.
CREATE OR REPLACE FUNCTION ibex_core.memory_revision_ledger_append_only()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ibex_core, pg_temp
AS $$
BEGIN
    IF current_user <> 'ibex' THEN
        RAISE EXCEPTION 'memory revision ledger is append-only';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION ibex_core.memory_revision_ledger_append_only() FROM PUBLIC;
CREATE TRIGGER memory_revision_ledger_immutable
    BEFORE UPDATE OR DELETE ON ibex_core.memory_revision_ledger
    FOR EACH ROW EXECUTE FUNCTION ibex_core.memory_revision_ledger_append_only();

-- The application and service may read/append history; the org-purge role only
-- appends the purged row alongside the outbox row. No UPDATE/DELETE grants.
GRANT SELECT, INSERT ON ibex_core.memory_revision_ledger TO ibex_app;
GRANT SELECT, INSERT ON ibex_core.memory_revision_ledger TO ibex_service;
GRANT INSERT ON ibex_core.memory_revision_ledger TO ibex_purge;
GRANT USAGE ON SCHEMA ibex_core TO ibex_app;
GRANT USAGE ON SCHEMA ibex_core TO ibex_service;

COMMENT ON TABLE ibex_core.memory_revision_ledger IS
    'Provisional append-only memory lifecycle history (normalized metadata only); one row per org/memory/revision, written with the outbox event.';
