-- P0-05 TOTP replay protection (RFC 6238 §5.2).
--
-- Records the last accepted TOTP time step so a code (or any older step within
-- the accepted skew) cannot mint a second step-up proof. ConsumeStep advances
-- the column with a conditional UPDATE, so concurrent verifications for the
-- same step serialize on the row and only one succeeds. NULL means no step has
-- been consumed yet; re-enrollment resets it to NULL.
--
-- Additive only: the table-level grants and RLS policy from 000033 already
-- cover the new column.

ALTER TABLE ibex_core.user_totp_secrets ADD COLUMN IF NOT EXISTS last_used_step BIGINT;
