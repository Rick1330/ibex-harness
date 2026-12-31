# RQ1-A stage 4 — decision request for P1-40 and P2-05

**Status:** Decision requested — not an owner decision; commits nothing
**Date:** 2026-12-31
**Base:** `main` at `3bb60697cbc2c85642aec266847d03bd5fafe66f`
**Reads with:** [`31-v1-release-plan-2026-11-09.md`](31-v1-release-plan-2026-11-09.md) W9.3–W9.4,
[`35-v1-remaining-gaps-staged-2026-11-13.md`](35-v1-remaining-gaps-staged-2026-11-13.md) §6.2,
[`37-v1-tenancy-release-plan-2026-11-15.md`](37-v1-tenancy-release-plan-2026-11-15.md) decision 2 and stage 4,
[`39-v1-completion-matrix-2026-12-06.md`](39-v1-completion-matrix-2026-12-06.md) P1-40/P2-05/C7b/RQ9,
[ADR-0089](../adr/0089-product-shape-and-console-scope.md) §2–§4.

## 1. What is already decided

- **Decision 2 is taken** (`37:19`): Console 1.0 is **login + mutations**, and "a multi-tenant operator must be
  able to provision and manage orgs"; it makes `P1-40`, `P2-05` (with `P0-05`, `D02`) release work and sets stage 4's
  size (`38:40` restates that core Console writes are in scope and only platform-tier writes are excluded).
- **P1-40/W9.3 acceptance** (`31:168`): "an org created through the API and visible in the Console".
  **Stage-4 exit evidence** (`37:53`): "one mutation that provisions an org and one that changes operator state".
- **P2-05/W9.4 acceptance** (`31:169`): "All ten core surfaces live, **or** the preview ones removed from navigation
  and the ledger"; evidence is "surface inventory matches `surfaces.ts`; claims check green".
- **C7b** (`39:384`): "Org provisioning and the two preview surfaces (P1-40, P2-05)"; evidence "provisioning journey;
  both preview surfaces resolved". RQ9 (`39:516`) carries `P1-40` as "provisioning (split API/console, owner-blocked)"
  and records "Owner: P2-05 preview-surface resolution".
- **ADR-0089** (`engineering/adr/0089-product-shape-and-console-scope.md:73-130`): Policies and Settings are the two
  core `preview` surfaces with `contractStatus: "design"` and no owning contract; a `live` surface reads its owning
  contract through the BFF and has no fixture fallback; the platform tier (8 surfaces) stays preview and is out of
  default navigation. Promoting a platform-tier preview "requires a named design partner, an owning contract, and a
  superseding ADR — not merely a read model" (`:87-89`).

What the record does **not** decide is the caller identity and authorization for a provisioning route (D1), and whether
P2-05 is resolved by making the surfaces live or by removing them from navigation and the ledger (D2/D3).

## 2. P1-40 — what exists today

- **No API create route.** `services/api/app/routers/organizations.py:33-104` has get, patch, suspend, delete and
  deletion-job read only. No route-policy row, route-inventory entry, OpenAPI path or contract-registry row for
  organization creation exists.
- **The only creation path is the one-shot bootstrap** (`services/auth/cmd/bootstrap`), through the `SECURITY DEFINER`
  function `ibex_core.bootstrap_upsert_organization` (`infra/migrations/postgres/000069_bootstrap_definers.up.sql:156-210`),
  owned by `ibex_service` and executable by `ibex_bootstrap` only. On the create branch it atomically inserts the org
  (`tier='free'`, `status='active'`, `embedding_profile='gpu'`, `embedding_dim=1024`,
  `embedding_model_id='BAAI/bge-m3'`), the default model policy `('*', true, 1000)` and `org_model_policy_meta(epoch=1)`
  (`:165-197`). The literals stay inside the definer so a caller cannot choose a different embedding profile
  (`:139-141`). A second org needs `IBEX_BOOTSTRAP_ALLOW_SECOND_ORG=true` (`bootstrap.go:633-655`;
  `000077_bootstrap_org_inventory.up.sql:34-56`).
- **Every API identity is org-scoped.** Bearer PAT validation (`services/api/app/deps.py:47-55`) and operator sessions
  (`services/api/app/operator_session_auth.py:81-106`) both bind `org_id`; roles are `owner|admin|member|viewer`
  (`000006_create_users.up.sql:8-9`) and there is no platform/deployment-operator identity or permission bit.
  `assert_path_org` (`services/api/app/authz.py:364-367`) rejects any path org different from the token org.
- **RLS blocks a tenant-pinned insert of a new org.** The API pins `ibex_app` with the caller's org
  (`deps.py:86-103`); the `organizations` policy uses `rls_org_visible(id)` (`000063:98`), which is
  `current_user='ibex_service' OR app.current_org_id = row_org_id` (`000063:35-49`). A provisioning route therefore
  needs a controlled definer path or a new authorization model; widening grants/policies would break the tenancy spine.
- **Reusable mutation pattern (P0-05).** Operator-session agent writes combine an authenticated session, owner/admin
  role, `ORG_SETTINGS_WRITE` (`authz.py:258-290`), `enforce_step_up` (`services/api/app/step_up.py:168-190`), a
  same-transaction audit append through a definer (`operator_agent_audit.py`; `000098`), CSRF/origin enforcement
  (`middleware/csrf.py:54-113`), optional idempotency and generated route-policy/contract registries.
- **Console precedent.** BFF mutations live under `services/console/server/api/operator/...` and go through
  `server/utils/operator/mutation.ts` (same-origin + CSRF + step-up issuance + fixed upstream allowlist + no
  retry/refresh on 401). No Console organization route or UI exists.
- **Served-org scope.** `IBEX_API_SERVED_ORGS` gates token/login/step-up paths (`served_orgs.py`); a newly provisioned
  org is not served until configuration admits it (`31:168` "visible in the Console" must account for this).

### Decision D1 — who may provision, and through what contract

| Option | Shape | Assessment |
|---|---|---|
| **A — bootstrap-only** | Keep the one-shot bootstrap as the only creator; add Console read visibility | Satisfies the deployment story but not W9.3 ("created through the API"); would require re-scoping P1-40/W9.3 |
| **B — authenticated org owner via operator session (recommended)** | `POST /v1/operator/organizations` (or `POST /v1/organizations`): verified operator session + owner role in `ibex_core.users` + `ORG_SETTINGS_WRITE`, CSRF origin/header, `X-IBEX-Step-Up` with a new `org.create` action, bounded body (name, slug; server-fixed org defaults matching bootstrap), atomic definer owned by `ibex_service` writing org + model policy + meta, same-transaction audit event, `409` on slug conflict, response `OrganizationResponse`; Console BFF route and a create affordance, then the org's settings surface. Requires a new definer migration grant to the API role and explicitly accepts that an org owner can create another org in the same install | Smallest slice consistent with decision 2 and the existing P0-05 mutation pattern; the cross-org authority is bounded to creation only (no read/update/delete of other orgs) |
| **C — dedicated platform/deployment-operator identity** | New identity/role/permission bit and credential for provisioning, separate from org owners | Strongest separation, but a new identity model across AuthService, DB and Console; larger than stage 4 and needs its own ADR |

Sub-decisions to confirm with D1 if B is chosen: the endpoint namespace, whether a Console create form is in the same
slice or "visible in the Console" is satisfied by listing/reading the new org through the Console, whether step-up is
required for creation, and whether `IBEX_API_SERVED_ORGS` must admit the new org (or a new org is created unserved
until the operator adds it).

## 3. P2-05 — what exists today

- **Policies has no backend read model.** `packages/policysnapshot` is signing/verification only; there is no policy
  store table or operator policy route/contract. All preview views (`/policies`, rule detail, snapshots, compare,
  resolve, side panels) are fed by `services/console/app/lib/policy-preview.ts` through `policy-content.ts:9-35`
  (`readPolicyLive()` rejects: "No operator policy route is served"). Capture/model policy and rate-limit management
  routes exist (`routers/capture_policies.py`, `model_policies.py`, `rate_limits.py`) but are a different data model
  and are bearer-only.
- **Settings has partial backing but no operator route.** `GET/PATCH /v1/organizations/{org_id}`
  (`organizations.py:33-52`) expose name/slug/tier/status/billing_email/settings (only `name`, `billing_email`,
  `settings` are patchable; `OrganizationPatch`, `schemas/organizations.py:49-60`), and capture-policy / legal-hold /
  platform-health reads exist. These are management-bearer routes; the Console BFF's operator session cannot call
  them, and `http.ts:17-36` has no settings path. Sections `environments`, `agent-defaults`, `retention`, most of
  `privacy`/`evidence-relay`, notifications and export/rotate have no backend; `display` is browser-local by design.
  `services/console/app/lib/settings-content.ts:247-256` rejects all live reads today.
- **Availability machinery** (`services/console/shared/operator/surfaces.ts:133-146,174-187`, `tests/*`,
  `site/app/data/ledger.ts`, the five status surfaces, `site/scripts/check-claims.mjs`) moves in lockstep when a
  surface changes state; `tests/surface-status.test.ts:63-68` explicitly keeps D4 (Policies) preview until
  run-to-policy provenance is connected.
- **Governing acceptance** (`31:169`) permits either all ten live **or** removing the preview ones from navigation and
  the ledger. No record selects between them; `27:152`, `35:294` and `39:516` leave it to the owner.

### Decision D2 — P2-05 resolution

| Option | Shape | Assessment |
|---|---|---|
| **B — narrow the 1.0 claim (recommended for Policies; also valid for Settings)** | Remove the two preview surfaces from the core navigation and the core claim per W9.4 (8 live core surfaces; keep the design routes available only as explicit previews or retire them), updating `surfaces.ts`, tests/e2e, `00-status-and-evidence.md`, ledger and site status pages together. No API work | Bounded, honest, and explicitly allowed by W9.4. Requires accepting that Policies/Settings are not 1.0 core surfaces |
| **A1 — Settings live, Policies narrowed** | Add one operator-session read contract backed by organization + capture-policy/legal-hold/platform-health data (existing management routes are bearer-only; new operator route + BFF + generated contracts + UI), render unbacked sections as explicitly not exposed and remove the Settings fixture; apply B to Policies | Bounded API/Console slice; still needs an ADR-0089 update and product decision that the narrowed Settings surface is the 1.0 surface |
| **A2 — Policies live** | Build a policy store/read model, run-to-policy provenance and operator contracts, then rewire all five Policies views | Not bounded by existing APIs; a new backend program rather than a stage-4 sweep |

Recommendation: **B for Policies**; for Settings either **B** if the 1.0 Console claim is to close now, or **A1** if
the owner wants 9/10 live. A2 needs a separately scoped policy-store decision.

## 4. Decisions requested

1. **D1 (P1-40):** approve option B (authenticated org-owner operator route with step-up, audit and a controlled
   definer) or choose A/C; confirm endpoint namespace, step-up requirement, defaults (free/active/gpu/1024/bge-m3 as
   bootstrap), whether the Console create form ships in the same slice, and served-org handling.
2. **D2 (P2-05):** choose the resolution for Policies and Settings (recommended B; alternatives A1/A2).
3. **Sequencing:** confirm P1-40 API split and P2-05 move as separate PRs, each with its own evidence.

Until D1 and D2 are recorded, `P1-40` and `P2-05` stay `open`; this packet changes no status, route, contract or claim.
