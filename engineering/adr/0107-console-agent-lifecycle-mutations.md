---
title: "ADR-0107: Console agent lifecycle mutations"
description: "Architecture decision record 0107: authorize only Console agent activate/pause/archive mutations, with verified operator sessions, session-bound TOTP step-up, CSRF, and same-transaction append-only audit. Amends ADR-0091 and the ADR-0103 auth_lifecycle purpose scope."
adrId: "0107"
status: "Accepted"
date: "2026-12-29"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Accepted" date="2026-12-29" id="0107"}
::

# ADR-0107: Console agent lifecycle mutations

- **Status:** Accepted
- **Date:** 2026-12-29
- **Author:** Elshaday Mengesha (@Rick1330)
- **Amends:** the structural read-only boundary in [ADR-0091](0091-console-read-only-is-structural.md) (ADR-0091 body unchanged), and the `auth_lifecycle` service-method scope in [ADR-0103](0103-per-org-service-credentials.md) (ADR-0103 body unchanged).
- **Related:** [ADR-0089](0089-product-shape-and-console-scope.md), [ADR-0103](0103-per-org-service-credentials.md), `engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md` (P0-05), `engineering/API_DOCUMENTATION.md`.

This is the owner-decision record for the P0-05 Console write path, taken per operator direction on
2026-12-29. It records the decision and its limits; it is not implementation evidence and promotes no
status-ledger claim.

## Context

ADR-0091 made the Console structurally read-only: it shipped no mutation routes and did not consult
`CONSOLE_READ_ONLY`. It also required that any future write path have a new ADR and an owning contract,
plus authentication, permission and step-up checks, CSRF protection, audit events, idempotency,
tenant-negative tests, and a rollback story.

The P0-05 API slice already provides operator-session agent lifecycle routes
(`POST /v1/operator/agents/{agent_id}/activate`, `/pause`, `/archive`) with verified operator sessions,
an active owner/admin role in `ibex_core.users`, `ORG_SETTINGS_WRITE`, CSRF origin/header enforcement,
optional `Idempotency-Key` replay, and tenant-scoped 404 anti-enumeration. The Console BFF/UI mutation
route and two-org journey remain open. The operator has now directed that the Console write path for
these bounded agent lifecycle actions is authorized in principle and must be recorded properly.

Two gaps sit between the existing API slice and a safe Console mutation:

- the current `/v1/auth/step-up` route accepts the caller's PAT and mints a proof for the PAT's own
  identity; it does not bind proof issuance to a verified Console session, and the Console must not
  hold or re-enter a PAT;
- the existing AuthService `auth_lifecycle` service-credential purpose (ADR-0103) authenticates the
  session validation, revocation, and step-up consumption calls, but not a session-bound step-up
  issuance call.

## Decision

### 1. Scope: three Console agent lifecycle actions only

Only these Console agent lifecycle actions become writable:

- `POST /v1/operator/agents/{agent_id}/activate`
- `POST /v1/operator/agents/{agent_id}/pause`
- `POST /v1/operator/agents/{agent_id}/archive`

All other Console surfaces remain read-only. `CONSOLE_READ_ONLY` stays reserved and ignored, and no
runtime flag enables or disables writes; writability is structural and route-specific.

### 2. Owning contracts

- existing `operator.agents.activate.v1`, `operator.agents.pause.v1`, and
  `operator.agents.archive.v1` API/OpenAPI routes;
- new REST `POST /v1/auth/step-up/session` to mint a step-up proof for a verified operator session;
- new gRPC `ibex.auth.v1.AuthService/CreateSessionStepUpToken`;
- Console BFF same-origin routes under `/api/operator/agents/{agent_id}/...` and the step-up route.

### 3. Authorization and request checks

Every Console mutation requires all of:

- a verified operator session;
- an active `owner` or `admin` role in `ibex_core.users` for the session's organization;
- `ORG_SETTINGS_WRITE`;
- a per-action step-up proof bound to the subject, organization, session, action, and permission;
- CSRF origin and header validation;
- tenant-scoped `org_id` filtering with a 404 response for a missing or foreign agent, so the route
  does not confirm cross-tenant existence.

The action registry is closed: only the three agent lifecycle actions are accepted, and an unknown
action is refused rather than passed through.

### 4. Session-bound step-up issuance

AuthService exposes `CreateSessionStepUpToken`. It is authenticated with the existing per-org
`auth_lifecycle` service credential plus `x-ibex-expected-org`; this amends the ADR-0103 purpose
scope but adds no new credential purpose. A PAT caller is refused (fail closed) and must not reach
the handler as a service context.

The handler validates the submitted access session through the existing `ValidateAccess` path
(signature, expiry, token kind, and live revocation state), requires the session's organization to
match the asserted organization and request, and verifies TOTP through the existing `CreateStepUp`
path (attempt gate/lockout and confirmed enrollment). It issues the existing session-bound step-up
JWT bound to the session. `ConsumeStepUp` remains single-use in staging and production. The Console
does not re-enter or store a PAT; issuance is service-to-AuthService only.

Step-up TOTP verification also enforces RFC 6238 §5.2 replay protection. Each accepted TOTP time
step is recorded in `last_used_step` on `ibex_core.user_totp_secrets` (migration
`000097_user_totp_last_used_step`, separate from the audit-wrapper migration in §5) with an atomic
conditional update; a replayed code or a code from an older step is refused as an invalid TOTP
code and counts as a failed attempt.

### 5. Audit

Every applied operator mutation appends exactly one row to `ibex_core.privacy_audit_ledger` in the
same database transaction, through a narrow `SECURITY DEFINER` wrapper
`ibex_core.operator_agent_audit_append` introduced by a dedicated migration (the implementation must
use the next free migration number at merge time; on main at 2026-12-29 `000089` through `000092`
are occupied by relay cleanup migrations, so the implementation slot is `000093`). The
wrapper is not a broad grant on `privacy_audit_append`. TOTP replay protection is a separate
additive migration, `000097_user_totp_last_used_step` (§4), not part of this audit migration.

Audit metadata records the operator subject, organization, action, agent identity, and result
metadata only; it does not store credentials or raw secrets. Replaying an idempotent request does
not append a duplicate audit row. A failure to append audit rolls back the mutation. Management PAT
lifecycle routes remain outside this event (recorded residual).

### 6. TOTP enrollment is an internal CLI

TOTP enrollment is provided only by the internal gRPC CLI under `services/auth/cmd/totp-enroll`
(wrapping the existing `BeginTotpEnrollment` and `ConfirmTotpEnrollment` RPCs). No Console or
public API enrollment route is in scope; an operator without a confirmed TOTP enrollment cannot use
session-bound step-up. This is an accepted limitation of this decision.

### 7. Console UX and availability

The Console adds a TOTP step-up dialog, an archive confirmation with copy that archiving revokes the
agent's tokens, and explicit loading, error, and accessibility states. The agent lifecycle surfaces
are promoted to `write-gated` availability in `services/console/shared/operator/surfaces.ts` only
after runtime evidence exists; this record does not promote them.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| PAT + TOTP re-entry in the Console | Requires the Console to hold or prompt for a PAT and mints a proof for the PAT's identity rather than the operator session. It conflicts with the session-only Console model and spreads a long-lived credential into a browser flow. |
| Extend cookie + PAT `/v1/auth/step-up` | Leaves proof issuance tied to a PAT caller instead of a verified session and does not provide session-bound service-to-AuthService issuance. |
| Add a Console write flag | Violates ADR-0091's structural rule, creates a control that can drift from the route surface, and makes enabled/disabled behavior depend on deployment configuration. |
| Structured-log-only audit | Not append-only, not transactional with the mutation, and cannot guarantee a row exists when the mutation commits or rolls back on failure. |
| Broad grant on `privacy_audit_append` | Gives the API or Console more write authority over the privacy ledger than the three narrow operator actions require. A narrow wrapper limits what can be appended and how. |
| New audit table | Duplicates the existing append-only privacy audit ledger and its retention/verification story. |
| API-side TOTP enrollment route | Expands the public authentication surface and needs its own authorization, CSRF, rate-limit, and UX review; an internal CLI is sufficient for the first write path. |

## Consequences

- The Console gains exactly three mutation routes; every other Console surface remains read-only and
  `CONSOLE_READ_ONLY` remains reserved/ignored.
- The operator must have a confirmed TOTP enrollment and present a fresh code for each mutation.
  Each retry consumes a fresh proof; an idempotent replay does not reuse a step-up proof.
- AuthService's `auth_lifecycle` credential gains one org-scoped method
  (`CreateSessionStepUpToken`). The credential is still shared across the lifecycle method family;
  every process holding it can call all of them (residual).
- The privacy audit chain now carries operator mutation rows whose purpose differs from privacy
  deletion/export events; the chain remains append-only and verified, but purpose mixing is an
  accepted residual.
- The emission is not a general operator-action ledger: management PAT lifecycle routes remain
  outside the agent mutation audit event.
- Deployment order is migration and Auth/API first, then Console. The Console must not be deployed
  against an Auth/API that does not serve the session-bound step-up route.
- No agent-status undo is provided: archive has token-revocation and lifecycle consequences, and
  rollback reverts code, not mutated agent state.

### Accepted limits

- Evidence for this decision is reduced-profile local evidence only; no hosted or HA verification
  is claimed.
- The shared `auth_lifecycle` service credential is an accepted residual.
- Privacy audit chain purpose mixing is accepted.
- Retries require a fresh TOTP proof.
- TOTP enrollment requires the internal CLI.

## Rollback

Revert the Console BFF/UI changes first; the API and AuthService routes can remain deployed because
they fail closed without a valid step-up proof and active operator session. Migration down drops the
`ibex_core.operator_agent_audit_append` wrapper only and preserves existing audit rows. If rollback
must remove the Auth/API routes, revert them after the Console no longer calls them. Do not attempt
to reverse already-applied agent lifecycle mutations.

## Verification and evidence

This record is the foundation PR of the P0-05 Console write path. Its local evidence is the proto
contract assertion for `CreateSessionStepUpToken`, the AuthService authorization/interceptor and
handler tests (service-credential purpose/org binding, PAT refusal, session validation, TOTP
error mapping), the contract-registry row, and the TOTP enrollment CLI validation tests. Console
BFF/UI, API step-up session route, audit wrapper, idempotency replay, and the two-org journey are
later PRs and remain open until their tests and reduced-profile runtime evidence exist. No row in
`engineering/architecture-v2/00-status-and-evidence.md` is promoted by this record.

## References

- [ADR-0091](0091-console-read-only-is-structural.md) — Console read-only is structural; amended here for three bounded agent lifecycle actions.
- [ADR-0089](0089-product-shape-and-console-scope.md) — Console core/platform tiers and preview policy.
- [ADR-0103](0103-per-org-service-credentials.md) — per-org, purpose-bound AuthService service credentials; `auth_lifecycle` method scope amended here.
- `engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md` — P0-05 and the Console mutation journey.
- `services/auth/internal/grpc/totp_session.go`, `services/auth/internal/grpc/authz.go`, `services/auth/cmd/totp-enroll/` — step-up and enrollment implementation surface.
- `services/api/app/routers/operator_agents.py`, `services/api/app/step_up.py`, `services/api/app/routers/step_up.py` — existing API authorization and step-up surface.
