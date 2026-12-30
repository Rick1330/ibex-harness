-- 000095 builds idx_idempotency_ledger_reconcile_due CONCURRENTLY. An
-- interrupted build (or a statement_timeout cancellation) leaves the index
-- present but INVALID, and 000095's IF NOT EXISTS would accept it on the next
-- `migrate up`, leaving the reconciliation worker without a usable index.
--
-- Refuse to continue and say how to repair it. A missing index is not a
-- failure: the worker scan still works without it, and 000095 is the migration
-- that creates it.
--
-- Separate from 000095 because 000095 must stay a single statement for
-- CREATE INDEX CONCURRENTLY to run outside an implicit transaction.
DO $$
DECLARE
    v_relkind    "char";
    v_indisvalid boolean;
    v_indisready boolean;
BEGIN
    SELECT c.relkind
      INTO v_relkind
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'ibex_core'
       AND c.relname = 'idx_idempotency_ledger_reconcile_due';

    IF NOT FOUND THEN
        RETURN;
    END IF;

    IF v_relkind <> 'i' THEN
        RAISE EXCEPTION
            'ibex_core.idx_idempotency_ledger_reconcile_due exists but is not an index (pg_class.relkind = %). 000095 skips its build for any relation wearing that name, so the reconciliation worker would run without the index. Rename or drop the relation, then `migrate force 94`, then re-run `migrate up` so 000095 recreates the index.',
            v_relkind;
    END IF;

    SELECT i.indisvalid, i.indisready
      INTO v_indisvalid, v_indisready
      FROM pg_index i
     WHERE i.indexrelid = to_regclass('ibex_core.idx_idempotency_ledger_reconcile_due');

    IF v_indisvalid IS FALSE OR v_indisready IS FALSE THEN
        RAISE EXCEPTION
            'idx_idempotency_ledger_reconcile_due is INVALID (interrupted CONCURRENTLY build). '
            'Repair with: DROP INDEX CONCURRENTLY ibex_core.idx_idempotency_ledger_reconcile_due; '
            'then `migrate force 94`, then re-run `migrate up` so 000095 recreates it.';
    END IF;
END;
$$;
