-- Rollback is safe only before any usage-export outbox row exists: dropping the
-- table would destroy the durable worklist (and any undelivered/poison event).
-- Use the 000080 pattern: row_security = off turns a policy-filtered hidden read
-- into an error for roles that cannot count every tenant, and the lock closes
-- the window between the guard and the DROP.
SET lock_timeout = '5s';
SET row_security = off;

LOCK TABLE ibex_core.usage_export_outbox IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM ibex_core.usage_export_outbox) THEN
        RAISE EXCEPTION 'refusing destructive 000081 rollback while usage_export_outbox rows exist';
    END IF;
END;
$$;

RESET row_security;

DROP FUNCTION IF EXISTS ibex_core.usage_export_outbox_prune_poison(TIMESTAMPTZ);
DROP FUNCTION IF EXISTS ibex_core.usage_export_outbox_mark_failure(UUID, UUID, INTEGER, TEXT, DOUBLE PRECISION, TEXT);
DROP FUNCTION IF EXISTS ibex_core.usage_export_outbox_ack_delivered(UUID, UUID, INTEGER);
DROP FUNCTION IF EXISTS ibex_core.usage_export_outbox_begin_delivery(UUID, UUID, INTEGER);
DROP FUNCTION IF EXISTS ibex_core.usage_export_outbox_claim_pending(INTEGER, DOUBLE PRECISION);

DROP POLICY IF EXISTS usage_export_outbox_isolation ON ibex_core.usage_export_outbox;
DROP TABLE ibex_core.usage_export_outbox;

ALTER TABLE ibex_core.budget_reservations
    DROP COLUMN rate_card_version,
    DROP COLUMN model,
    DROP COLUMN provider;

REVOKE USAGE ON SCHEMA ibex_core FROM ibex_usage_export;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_usage_export') THEN
        BEGIN
            -- DROP ROLE removes memberships atomically on success. When
            -- another database in the cluster still depends on the role the
            -- drop fails; leave the membership intact so that database keeps
            -- working instead of revoking it cluster-wide first.
            DROP ROLE ibex_usage_export;
        EXCEPTION WHEN dependent_objects_still_exist THEN
            NULL;
        END;
    END IF;
END
$$;

RESET lock_timeout;
