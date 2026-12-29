-- 000091 builds idx_evidence_outbox_cleanup_pending CONCURRENTLY. An
-- interrupted build (or a statement_timeout cancellation) leaves the index
-- present but INVALID, and 000091's IF NOT EXISTS would accept it on the next
-- `migrate up`, leaving the cleanup backlog count without a usable index.
--
-- Refuse to continue and say how to repair it. A missing index is not a
-- failure: the count still works with a scan, and 000091 is the migration that
-- creates it.
--
-- A valid index wearing that name must still be the exact shape 000091 builds:
-- on ibex_core.evidence_outbox, btree, one key column org_id, not unique, not
-- an exclusion index, with predicate projection_cleanup_pending. Any other
-- shape (for example an unrelated or UNIQUE index that claimed the name first)
-- is refused instead of silently accepted.
-- PostgreSQL 16 returns 'org_id' for pg_get_indexdef(index, 1, true), btree
-- for pg_am.amname, and 'projection_cleanup_pending' for
-- pg_get_expr(indpred, indrelid).
--
-- Separate from 000091 because 000091 must stay a single statement for
-- CREATE INDEX CONCURRENTLY to run outside an implicit transaction.
DO $$
DECLARE
    v_relkind        "char";
    v_indisvalid     boolean;
    v_indisready     boolean;
    v_indisunique    boolean;
    v_indisexclusion boolean;
    v_indrelid       oid;
    v_relam      oid;
    v_nkeyatts   smallint;
    v_natts      smallint;
    v_key_column text;
    v_predicate  text;
BEGIN
    SELECT c.relkind, i.indisvalid, i.indisready, i.indisunique,
           i.indisexclusion, i.indrelid, c.relam
      INTO v_relkind, v_indisvalid, v_indisready, v_indisunique,
           v_indisexclusion, v_indrelid, v_relam
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
      LEFT JOIN pg_index i ON i.indexrelid = c.oid
     WHERE n.nspname = 'ibex_core'
       AND c.relname = 'idx_evidence_outbox_cleanup_pending';

    IF NOT FOUND THEN
        RETURN;
    END IF;

    IF v_relkind <> 'i' THEN
        RAISE EXCEPTION
            'ibex_core.idx_evidence_outbox_cleanup_pending exists but is not an index (pg_class.relkind = %). 000091 skips its build for any relation wearing that name, so the cleanup backlog count would run without the index. Rename or drop the relation, then `migrate force 90`, then `migrate up` so 000091 recreates the index.',
            v_relkind;
    END IF;

    IF v_indisvalid IS FALSE OR v_indisready IS FALSE THEN
        RAISE EXCEPTION
            'idx_evidence_outbox_cleanup_pending is INVALID (interrupted CONCURRENTLY build). '
            'Repair with: DROP INDEX CONCURRENTLY ibex_core.idx_evidence_outbox_cleanup_pending; '
            'then `migrate force 90`, then `migrate up` so 000091 recreates it.';
    END IF;

    SELECT i.indnkeyatts, i.indnatts,
           pg_get_indexdef(i.indexrelid, 1, true),
           btrim(pg_get_expr(i.indpred, i.indrelid))
      INTO v_nkeyatts, v_natts, v_key_column, v_predicate
      FROM pg_index i
     WHERE i.indexrelid = to_regclass('ibex_core.idx_evidence_outbox_cleanup_pending');

    IF v_indrelid <> to_regclass('ibex_core.evidence_outbox')
       OR v_relam <> (SELECT oid FROM pg_am WHERE amname = 'btree')
       OR v_indisunique IS TRUE
       OR v_indisexclusion IS TRUE
       OR v_nkeyatts <> 1
       OR v_natts <> 1
       OR v_key_column IS DISTINCT FROM 'org_id'
       OR v_predicate IS DISTINCT FROM 'projection_cleanup_pending' THEN
        RAISE EXCEPTION
            'ibex_core.idx_evidence_outbox_cleanup_pending is a wrong-shape index for 000091. '
            'Repair with: DROP INDEX CONCURRENTLY ibex_core.idx_evidence_outbox_cleanup_pending; '
            'then `migrate force 90`, then `migrate up` so 000091 recreates it.';
    END IF;
END;
$$;
