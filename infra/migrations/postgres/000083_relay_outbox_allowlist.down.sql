-- 000083 down: remove the filtered relay API and restore the unfiltered
-- outbox functions to the relay. The legacy claim function stays non-relay
-- callable, matching its 000040 state. Rollback restores authority for the
-- pre-000083 relay binary; do not run the two binaries mixed.

SET LOCAL lock_timeout = '5s';

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[])
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_recover_in_flight(
    DOUBLE PRECISION, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_delivered(
    UUID, INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
) FROM PUBLIC, ibex_app, ibex_evidence_relay;

DROP FUNCTION IF EXISTS ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER, TEXT[], TEXT[]
);
DROP FUNCTION IF EXISTS ibex_core.evidence_outbox_mark_delivered(
    UUID, INTEGER, TEXT[], TEXT[]
);
DROP FUNCTION IF EXISTS ibex_core.evidence_outbox_recover_in_flight(
    DOUBLE PRECISION, TEXT[], TEXT[]
);
DROP FUNCTION IF EXISTS ibex_core.evidence_outbox_claim_pending(INTEGER, TEXT[], TEXT[]);

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_parse_allowlist_ids(TEXT[], TEXT)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_row_allowed(UUID, TEXT, UUID[], UUID[])
    FROM PUBLIC, ibex_app, ibex_evidence_relay;

DROP FUNCTION IF EXISTS ibex_core.evidence_outbox_parse_allowlist_ids(TEXT[], TEXT);
DROP FUNCTION IF EXISTS ibex_core.evidence_outbox_row_allowed(UUID, TEXT, UUID[], UUID[]);

ALTER FUNCTION ibex_core.evidence_outbox_claim_pending_unfiltered(INTEGER)
    RENAME TO evidence_outbox_claim_pending;
ALTER FUNCTION ibex_core.evidence_outbox_recover_in_flight_unfiltered(DOUBLE PRECISION)
    RENAME TO evidence_outbox_recover_in_flight;
ALTER FUNCTION ibex_core.evidence_outbox_mark_delivered_unfiltered(UUID, INTEGER)
    RENAME TO evidence_outbox_mark_delivered;
ALTER FUNCTION ibex_core.evidence_outbox_mark_failure_unfiltered(
    UUID, INTEGER, TEXT, TEXT, INTEGER
) RENAME TO evidence_outbox_mark_failure;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_claim_pending(INTEGER)
    TO ibex_evidence_relay;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_recover_in_flight(DOUBLE PRECISION)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_recover_in_flight(DOUBLE PRECISION)
    TO ibex_evidence_relay;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_delivered(UUID, INTEGER)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_mark_delivered(UUID, INTEGER)
    TO ibex_evidence_relay;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER
) FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_mark_failure(
    UUID, INTEGER, TEXT, TEXT, INTEGER
) TO ibex_evidence_relay;

REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_claim_pending_legacy(INTEGER)
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
