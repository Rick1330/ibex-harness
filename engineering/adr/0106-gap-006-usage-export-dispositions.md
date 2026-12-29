---
title: "ADR-0106: GAP-006 usage-export dispositions and canonicalization scope"
description: "Architecture decision record 0106: disposition GAP-006 usage-export residuals — permanently exclude legacy budget reservations lacking provenance, anchor extraction exports to durable hard_cap reservations as an explicit V1 policy, defer provider-invoice actuals, pin the disjoint proxy/worker key schemes as golden vectors, and keep proxy usage on its legacy writer."
adrId: "0106"
status: "Accepted"
date: "2026-12-29"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Accepted" date="2026-12-29" id="0106"}
::

# ADR-0106: GAP-006 usage-export dispositions and canonicalization scope

- **Status:** Accepted
- **Date:** 2026-12-29
- **Authors:** Elshaday Mengesha (@Rick1330)
- **Related:** `engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md` (GAP-006, C8c), `engineering/architecture-v2/18-gap-register.md` (GAP-006), `engineering/architecture-v2/03-contract-registry.md` (`budget-reservation.v1`, `idempotency-operation.v1`), [ADR-0101](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0101-worker-usage-export-outbox-and-query-dedupe.md)
- **Depends on:** [ADR-0101](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0101-worker-usage-export-outbox-and-query-dedupe.md) (usage-export outbox and query-level dedupe), [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md) (idempotency fingerprint contract)

## Context

ADR-0101 delivered the durable usage-export outbox and exact ClickHouse query-level dedupe for eligible new `hard_cap`
reservations that carry claim-time `provider`/`model`/`rate_card_version` fields. GAP-006 remains open with several
residual dispositions still unnamed: legacy reservations with NULL provenance, extraction exports for organizations
without an active `hard_cap` period, provider-invoice actuals, cross-language key canonicalization, and proxy usage
export. Leaving these undecided lets implementers invent provenance, unanchored events, or a hash migration.

This ADR is a decision record, not implementation evidence. GAP-001 and GAP-006 remain open; no hosted/HA claim is
made. Acting owner across G0 roles is Elshaday Mengesha (@Rick1330); no independent reviewer is named (D1 open).

## Decision

**1. Legacy reservations without provenance are permanently excluded.** `budget_reservations` rows with NULL
`provider`/`model`/`rate_card_version` — pre-`000081` rows and current Go proxy reservations, which leave these NULL
by construction — are permanently excluded from usage-export events. There is no backfill and no fabricated
provenance. Add a sanitized metric/counter and documented read-only inspection SQL for these rows, and correct the
schema comment that implied NULL occurred only before `000081`.

**2. Extraction export is anchored to a durable `hard_cap` reservation.** Extraction export remains anchored to a
durable `hard_cap` reservation and its atomic finalize transaction. Organizations without an active `hard_cap` period
produce no usage-export event. Record this as an explicit V1 limitation/policy rather than silently adding an
unanchored event path, and pin it with a test and a docstring reference to this ADR.

**3. Provider-invoice actuals are out of scope for V1.** `actual_cost_cents` remains NULL;
`services/worker/app/tasks/billing_reconcile.py` stays deferred (`no_invoice_source`, issue #859). No placeholder or
invented invoice integration is added.

**4. Budget/usage canonicalization scope.** The Go proxy reservation key is `chat:`-prefixed with
`request_hash = sha256(key)`. The Python worker extraction reservation key is `extraction:<session_id>:<first_turn_index>`
while its `request_hash` is derived from the JSON envelope
(`json.dumps(sort_keys=True, separators=(',',':'), ensure_ascii=False)` over call inputs). The two schemes are
runtime-disjoint namespaces: no cross-runtime key can reach both. Add pinned golden vectors for both schemes and a
namespace-separation test that compares Go `chat:` keys with Python `extraction:` keys; do not migrate existing hash
algorithms in V1 (that would need a versioned column and dual-read). The `request-idempotency-core.v1` RFC 8785 JCS
parity already merged for ledger fingerprints is not changed.

**5. Proxy usage stays on the legacy writer.** Proxy reservations do not emit usage-export outbox rows in V1; proxy
usage continues through the existing `UsageFactWriter` legacy path. Broader rollout, hosted/HA, and independent
acceptance remain open; GAP-006 remains open.

## Consequences

- Legacy and proxy reservations without claim-time provenance are accounted for by inspection and a sanitized
  counter, never by fabricated usage-export events.
- Extraction usage export is a per-`hard_cap`-period capability; organizations without an active period have no
  exported event, stated explicitly rather than papered over.
- `actual_cost_cents` stays NULL until an authoritative provider invoice source exists; billing reconciliation
  remains deferred.
- The two key schemes are documented and pinned by golden vectors and a separation test, with no V1 hash migration;
  ledger JCS parity is unchanged.
- Proxy usage remains on `UsageFactWriter`; GAP-006 stays open and no hosted/HA or independent acceptance is claimed.

## References

- [GAP-006 gap register](../architecture-v2/18-gap-register.md) and [V1 completion matrix](../architecture-v2/39-v1-completion-matrix-2026-12-06.md) (C8c)
- [budget-reservation.v1 contract registry row](../architecture-v2/03-contract-registry.md) (provisional)
- [ADR-0101](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0101-worker-usage-export-outbox-and-query-dedupe.md), [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md)
- `services/worker/app/budget_ledger.py`, `services/worker/app/tasks/billing_reconcile.py`, `packages/billing/factwriter.go`
