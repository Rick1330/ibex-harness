-- 000085 builds idx_idempotency_ledger_finalized_updated CONCURRENTLY. An
-- interrupted build (or a statement_timeout cancellation) leaves the index
-- present but INVALID, and 000085's IF NOT EXISTS would accept it on the next
-- `migrate up`, leaving the retention sweep without a usable index.
--
-- Refuse to continue and say how to repair it. A missing index is not a
-- failure: the sweep still works with a scan, and 000085 is the migration that
-- creates it.
--
-- Separate from 000085 because 000085 must stay a single statement for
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
       AND c.relname = 'idx_idempotency_ledger_finalized_updated';

    IF NOT FOUND THEN
        RETURN;
    END IF;

    IF v_relkind <> 'i' THEN
        RAISE EXCEPTION
            'ibex_core.idx_idempotency_ledger_finalized_updated exists but is not an index (pg_class.relkind = %). 000085 skips its build for any relation wearing that name, so the retention sweep would run without the index. Rename or drop the relation, then re-run this migration',
            v_relkind;
    END IF;

    SELECT i.indisvalid, i.indisready
      INTO v_indisvalid, v_indisready
      FROM pg_index i
     WHERE i.indexrelid = to_regclass('ibex_core.idx_idempotency_ledger_finalized_updated');

    IF v_indisvalid IS FALSE OR v_indisready IS FALSE THEN
        RAISE EXCEPTION
            'idx_idempotency_ledger_finalized_updated is INVALID (interrupted CONCURRENTLY build). '
            'Repair with: DROP INDEX CONCURRENTLY ibex_core.idx_idempotency_ledger_finalized_updated; '
            'then `migrate force 84`, then `migrate up` so 000085 recreates it.';
    END IF;
END;
$$;
