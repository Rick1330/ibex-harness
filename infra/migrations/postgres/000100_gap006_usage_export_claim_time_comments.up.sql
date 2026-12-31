-- GAP-006 / ADR-0106: correct the claim-time provenance column comments.
--
-- The 000081 comments said provider/model/rate_card_version were NULL only on
-- pre-000081 rows. They are also NULL on current Go proxy reservations, which
-- leave the claim-time fields unset by construction. Per ADR-0106 §1 those
-- rows (and any other row missing claim-time provenance) are permanently
-- excluded from usage-export events with no backfill and no fabricated
-- provenance. Comment-only migration: no table, function, or grant changes.

SET lock_timeout = '5s';

COMMENT ON COLUMN ibex_core.budget_reservations.provider IS
    'Claim-time provider for worker usage export (ADR-0101); NULL on pre-000081 rows and current Go proxy reservations (ADR-0106); rows missing any claim-time provenance field are permanently excluded from usage-export events.';
COMMENT ON COLUMN ibex_core.budget_reservations.model IS
    'Claim-time model for worker usage export (ADR-0101); NULL on pre-000081 rows and current Go proxy reservations (ADR-0106); rows missing any claim-time provenance field are permanently excluded from usage-export events.';
COMMENT ON COLUMN ibex_core.budget_reservations.rate_card_version IS
    'Claim-time published rate-card version for worker usage export (ADR-0101); NULL on pre-000081 rows and current Go proxy reservations (ADR-0106); rows missing any claim-time provenance field are permanently excluded from usage-export events.';

RESET lock_timeout;
