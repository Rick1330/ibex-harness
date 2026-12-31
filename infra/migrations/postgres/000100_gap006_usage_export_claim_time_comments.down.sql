-- 000100 down: restore the exact 000081 column comments. Comment-only
-- rollback; no data, table, function, or grant changes.

SET lock_timeout = '5s';

COMMENT ON COLUMN ibex_core.budget_reservations.provider IS
    'Claim-time provider for worker usage export (ADR-0101); NULL only on pre-000081 rows.';
COMMENT ON COLUMN ibex_core.budget_reservations.model IS
    'Claim-time model for worker usage export (ADR-0101); NULL only on pre-000081 rows.';
COMMENT ON COLUMN ibex_core.budget_reservations.rate_card_version IS
    'Claim-time published rate-card version for worker usage export (ADR-0101); NULL only on pre-000081 rows.';

RESET lock_timeout;
