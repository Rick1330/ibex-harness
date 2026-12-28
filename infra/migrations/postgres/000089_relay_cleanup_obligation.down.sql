-- 000089 down: restore the 000087 filtered relay API (16-column claim,
-- delivered without flag clear, 7-argument mark_failure) and remove the
-- projection_cleanup_pending column.
--
-- Rollback order: stop the relay before running this migration, then start the
-- previous binary. The down file appends 'evidenceoutbox: projection cleanup
-- pending' to last_error for rows whose cleanup obligation is set, so the old
-- binary still retries the cleanup. Re-applying 000089 recovers the flag from
-- that marker. Never run the new binary against the down schema.
--
-- The 000087 bodies are not copied here: 000089 up renamed the exact 000087
-- filtered helpers to *_v87_rollback, and this file drops the flag-aware
-- functions and renames those internal backups back, restoring the original
-- bodies, ownership, SECURITY DEFINER flag, and pinned search_path.

SET LOCAL lock_timeout = '5s';

-- ================================================================
-- 1. Remove the flag-aware filtered relay API
-- ================================================================
DROP FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, BOOLEAN, TEXT[], TEXT[]
);
DROP FUNCTION ibex_core.evidence_outbox_mark_delivered(
    UUID, INTEGER, TEXT[], TEXT[]
);
DROP FUNCTION ibex_core.evidence_outbox_recover_in_flight(
    DOUBLE PRECISION, TEXT[], TEXT[]
);
DROP FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[]);

-- ================================================================
-- 2. Persist the cleanup obligation in last_error for the old binary
-- ================================================================
UPDATE ibex_core.evidence_outbox
SET last_error = CASE
    WHEN last_error IS NULL OR last_error = ''
        THEN 'evidenceoutbox: projection cleanup pending' -- NOSONAR: SQL string literal is fixed by the marker contract shared with 000089 up; DDL cannot declare a constant.
    ELSE last_error || E'\n' || 'evidenceoutbox: projection cleanup pending' -- NOSONAR: SQL string literal is fixed by the marker contract shared with 000089 up; DDL cannot declare a constant.
END
WHERE projection_cleanup_pending
  AND (
      last_error IS NULL
      OR position('evidenceoutbox: projection cleanup pending' in last_error) = 0 -- NOSONAR: SQL string literal is fixed by the marker contract shared with 000089 up; DDL cannot declare a constant.
  );

-- ================================================================
-- 3. Restore the 000087 filtered helpers from the rollback backups
-- ================================================================
ALTER FUNCTION ibex_core.evidence_outbox_claim_pending_v87_rollback(
    INTEGER, TEXT[], TEXT[]
) RENAME TO evidence_outbox_claim_pending;
ALTER FUNCTION ibex_core.evidence_outbox_recover_in_flight_v87_rollback(
    DOUBLE PRECISION, TEXT[], TEXT[]
) RENAME TO evidence_outbox_recover_in_flight;
ALTER FUNCTION ibex_core.evidence_outbox_mark_delivered_v87_rollback(
    UUID, INTEGER, TEXT[], TEXT[]
) RENAME TO evidence_outbox_mark_delivered;
ALTER FUNCTION ibex_core.evidence_outbox_mark_failure_v87_rollback(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) RENAME TO evidence_outbox_mark_failure;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[])
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[])
    TO ibex_evidence_relay;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_recover_in_flight(
    DOUBLE PRECISION, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_recover_in_flight(
    DOUBLE PRECISION, TEXT[], TEXT[]
) TO ibex_evidence_relay;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_delivered(
    UUID, INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_mark_delivered(
    UUID, INTEGER, TEXT[], TEXT[]
) TO ibex_evidence_relay;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) TO ibex_evidence_relay;

ALTER TABLE ibex_core.evidence_outbox
    DROP COLUMN projection_cleanup_pending;

RESET lock_timeout;
