-- Dev/rollback only. Production migrations are forward-only (ADR-0098).
--
-- Drops exactly the replay-protection column added by 000094; the table, its
-- RLS policy, and its grants pre-date 000094 and are untouched.

ALTER TABLE ibex_core.user_totp_secrets DROP COLUMN IF EXISTS last_used_step;
