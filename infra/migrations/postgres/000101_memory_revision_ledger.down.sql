-- 000101 down: refuse while any revision-ledger row exists. The ledger is the
-- durable memory history; dropping it while populated would silently erase that
-- history. A fresh schema has no rows, so clean dev rollback still works.
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM ibex_core.memory_revision_ledger) THEN
        RAISE EXCEPTION 'refusing destructive 000101 rollback while memory revision ledger rows exist';
    END IF;
END;
$$;

DROP TRIGGER IF EXISTS memory_revision_ledger_immutable ON ibex_core.memory_revision_ledger;
DROP FUNCTION IF EXISTS ibex_core.memory_revision_ledger_append_only();
DROP TABLE IF EXISTS ibex_core.memory_revision_ledger;
