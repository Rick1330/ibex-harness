-- GAP-011 relay projection cleanup backlog count.
--
-- Ordering and rollout: 000090 sorts after 000089 and requires 000087 and
-- 000089; a database that records a higher version skips lower ones, so never
-- apply it out of order. This migration is additive: it adds one read-only
-- helper and changes no existing function, column, index, or grant. Stop or
-- disable the relay while this migration applies, then start the new relay
-- binary. Rollback: stop the relay, apply 000090 down, then start the previous
-- binary. Never run the two binaries mixed across apply or rollback.
--
-- evidence_outbox_count_cleanup_pending counts the persisted
-- projection_cleanup_pending obligations the relay may still deliver for its
-- configured allowlist. It reports only rows whose column is TRUE, so it
-- excludes in-flight or otherwise unflagged obligations that have not yet been
-- persisted as cleanup pending; callers must not treat the count as the total
-- remaining work. Every counted row passes the same 000087 tenant/agent
-- allowlist validation and row binding as the claim and mark functions.
--
-- Allowlist parsing fails closed with SQLSTATE 22023 (invalid_parameter_value)
-- for NULL/empty/oversized arrays, NULL/empty/malformed UUID text,
-- non-canonical (non-lower-case-hyphenated) UUIDs, the nil UUID, and
-- duplicates. The helper is SECURITY DEFINER, owned by ibex_service, pins
-- search_path, and grants EXECUTE only to ibex_evidence_relay; PUBLIC and
-- ibex_app cannot execute it. No table grants are added to the relay role: all
-- row access stays behind the definer, and the helper reads no table beyond
-- evidence_outbox and its binding predicate.

SET LOCAL lock_timeout = '5s';

CREATE OR REPLACE FUNCTION ibex_core.evidence_outbox_count_cleanup_pending(
    p_org_ids TEXT[],
    p_agent_ids TEXT[]
) RETURNS BIGINT
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ibex_core, pg_temp
AS $$
DECLARE
    v_org_ids UUID[];
    v_agent_ids UUID[];
    v_count BIGINT;
BEGIN
    v_org_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_org_ids, 'p_org_ids');
    v_agent_ids := ibex_core.evidence_outbox_parse_allowlist_ids(p_agent_ids, 'p_agent_ids');

    SELECT COUNT(*) INTO v_count
    FROM ibex_core.evidence_outbox AS o
    WHERE o.projection_cleanup_pending
      AND o.org_id = ANY (v_org_ids)
      AND ibex_core.evidence_outbox_row_allowed(
          o.org_id, o.aggregate_id, v_org_ids, v_agent_ids
      );

    RETURN v_count;
END;
$$;

ALTER FUNCTION ibex_core.evidence_outbox_count_cleanup_pending(TEXT[], TEXT[])
    OWNER TO ibex_service;
REVOKE ALL ON FUNCTION ibex_core.evidence_outbox_count_cleanup_pending(TEXT[], TEXT[])
    FROM PUBLIC, ibex_app, ibex_evidence_relay;
GRANT EXECUTE ON FUNCTION ibex_core.evidence_outbox_count_cleanup_pending(TEXT[], TEXT[])
    TO ibex_evidence_relay;

RESET lock_timeout;
