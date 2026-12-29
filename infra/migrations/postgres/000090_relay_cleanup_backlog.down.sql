-- 000090 down: remove the cleanup backlog counting helper.
--
-- Rollback order: stop the relay before running this migration, then start the
-- previous binary. The dropped helper is additive; 000087 and 000089 state is
-- untouched.

DROP FUNCTION IF EXISTS ibex_core.evidence_outbox_count_cleanup_pending(TEXT[], TEXT[]);
