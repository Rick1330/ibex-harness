-- Rollback is safe only before any worker-enqueue outbox row exists: dropping the
-- table would destroy the durable worklist and its replay identity. Follows the
-- 000081/000099 pattern: row_security = off turns a policy-filtered hidden read
-- into an error for roles that cannot count every tenant, and the lock closes
-- the window between the guard and the DROP.
SET lock_timeout = '5s';
SET row_security = off;

LOCK TABLE ibex_core.worker_enqueue_outbox IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM ibex_core.worker_enqueue_outbox) THEN
        RAISE EXCEPTION 'refusing destructive 000102 rollback while worker_enqueue_outbox rows exist';
    END IF;
END;
$$;

RESET row_security;

DROP FUNCTION IF EXISTS ibex_core.worker_enqueue_outbox_lookup(UUID, UUID, TEXT);
DROP FUNCTION IF EXISTS ibex_core.worker_enqueue_outbox_requeue(UUID, UUID);
DROP FUNCTION IF EXISTS ibex_core.worker_enqueue_outbox_prune_poison(TIMESTAMPTZ);
DROP FUNCTION IF EXISTS ibex_core.worker_enqueue_outbox_mark_failure(UUID, UUID, INTEGER, DOUBLE PRECISION, TEXT);
DROP FUNCTION IF EXISTS ibex_core.worker_enqueue_outbox_ack_delivered(UUID, UUID, INTEGER);
DROP FUNCTION IF EXISTS ibex_core.worker_enqueue_outbox_begin_delivery(UUID, UUID, INTEGER);
DROP FUNCTION IF EXISTS ibex_core.worker_enqueue_outbox_claim_pending(INTEGER, DOUBLE PRECISION);

DROP POLICY IF EXISTS worker_enqueue_outbox_isolation ON ibex_core.worker_enqueue_outbox;
DROP TABLE ibex_core.worker_enqueue_outbox;

REVOKE USAGE ON SCHEMA ibex_core FROM ibex_enqueue_dispatch;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_enqueue_dispatch') THEN
        BEGIN
            -- DROP ROLE removes memberships atomically on success. When
            -- another database in the cluster still depends on the role the
            -- drop fails; leave the membership intact so that database keeps
            -- working instead of revoking it cluster-wide first.
            DROP ROLE ibex_enqueue_dispatch;
        EXCEPTION WHEN dependent_objects_still_exist THEN
            NULL;
        END;
    END IF;
END
$$;

RESET lock_timeout;
