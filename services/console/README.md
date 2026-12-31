# IBEX Console (`@ibex/console`)

`services/console` is the canonical operator application. It is a Nuxt 4 server-rendered app with a server-only operator BFF. The dashboard compatibility shell was retired by ADR-0090.

The Console is the operations plane for the memory/context lifecycle (ADR-0089): agents, sessions, memories, evidence, directives, policies, trace exploration, platform health, and settings. Incidents, drift, analytics, budgets, providers, MCP tools, and access are a separate **platform tier** and are not part of the default navigation.

Live surfaces render only evidence returned by the operator API. Preview surfaces are labelled blueprints and may render illustrative fixtures under the conditions in [ADR-0089 §4](../../engineering/adr/0089-product-shape-and-console-scope.md). A live surface never falls back to fixtures.

`Live` describes the read path, not acceptance. Every live Console row remains provisional in the status ledger; preview rows remain deferred until an owning contract exists, and platform-tier rows also need a named design partner.

## Structure and design record

The console was rebuilt against the design record in [`engineering/console-v2`](../../engineering/console-v2/README.md):
the spec, the token palette, the wave conventions, and a conformance table that records every place the shipped UI
deliberately differs from a design intent. The 96 design boards that record was built against were removed in a
later cleanup and are recoverable at commit `5c9b827b`.

Each area follows the same five layers, so a page reads as one product rather than fifteen:

| Layer | Location | Job |
|---|---|---|
| URL state | `app/lib/<area>-view.ts` | Parse and serialise the query; pure and unit-tested |
| Live read | `app/lib/<area>-read.ts` | One operator contract, no fixtures |
| Proposed read | `app/lib/<area>-content.ts` | A typed contract and fixture behind the surface seam |
| Presentation | `app/lib/<area>-detail.ts` | Rows, columns, labels, derived values; pure |
| Components | `app/components/console/<area>/{list,detail}/` | Rendering only, tokens only |

`app/components/ix/**` holds the house primitives (`IxPanel`, `IxDataTable`, `IxQueryBar`, `IxFacetPanel`,
`IxNotExposed`, …). A value the contract does not serve renders `IxNotExposed` with the contract that would carry it —
never a placeholder, and never a zero that was not read.

Responsive behaviour follows `engineering/console-v2/DESIGN-SPEC.md` §11: the design canvas at 1536 and up, an
icon rail with drawer previews at 1280, an overlay nav with card lists at 834, and one column at 390. The thresholds
live once in `app/assets/css/main.css` and are checked against `app/composables/useBreakpoint.ts` by a unit test.

## Local commands

From the repository root:

```bash
pnpm install --frozen-lockfile --ignore-scripts
pnpm --filter @ibex/console dev
pnpm --filter @ibex/console test
pnpm --filter @ibex/console lint
pnpm --filter @ibex/console typecheck
pnpm --filter @ibex/console generate:contracts
pnpm --filter @ibex/console check:contracts
pnpm --filter @ibex/console build
pnpm --filter @ibex/console test:e2e
pnpm --filter @ibex/console test:e2e:live
```

The dev server defaults to `127.0.0.1` when neither `NUXT_HOST` nor `HOST` is set. If `nuxt dev` fails with
`options.hostname.toLowerCase is not a function`, set `NUXT_HOST=127.0.0.1` and remove a stale
`services/console/node_modules/.cache/nuxt/dev-server.json`.

Open `/login` and sign in with a personal access token. To exercise live D1/D2 against a local operator API:

```bash
IBEX_OPERATOR_API_ORIGIN=https://operator.example.invalid \
IBEX_OPERATOR_SESSION_COOKIE_NAME=ibex_session \
pnpm --filter @ibex/console dev
```

The API origin must be HTTPS whenever an operator session cookie is present. On operator read routes the BFF forwards
only the configured access cookie; the refresh and CSRF cookies are forwarded only by the three session routes and by
the server-side rotation a `401` read triggers, and unrelated cookies are never forwarded. The agent lifecycle mutation
routes forward only the access and CSRF cookies (never the refresh cookie, `Authorization`/PAT, or unrelated headers).

## Generated operator contracts

The live `/v1/operator/**` client, TypeScript types, SDK, and runtime Zod schemas are generated from
[`services/api/openapi.snapshot.json`](../api/openapi.snapshot.json) into `shared/operator/generated/` and
re-exported through the `shared/operator/contracts.ts` facade. `services/console/openapi-ts.config.ts` holds the
generator configuration. `pnpm --filter @ibex/console check:contracts` regenerates into a temporary directory and
diffs it against the committed output without mutating the repository; CI runs it in `console-quality`, and
`.github/path-filters.yml` includes the API snapshot in the `console` filter so an API snapshot change runs that gate.

The generator is the pinned dev dependency `@hey-api/openapi-ts@0.99.0` (exact pin). It provides the generated client,
types, SDK, and runtime Zod validators from the committed snapshot for live `/v1/operator/**` operations with a drift
gate in one maintained tool, checked for OpenAPI 3.1, Zod 4, TypeScript 5.9, and Node 22 compatibility. Its bundled
client plugin means no `@hey-api/client-fetch` dependency is installed; the package requires Node >=22.18.0, satisfied
by the workspace Node 22 and CI setup.

Dependency justification (AGENTS.md §11): no OpenAPI generator exists in the workspace; hand-written Zod schemas
duplicate the API contract and drift; `zod` alone is a validator, not a generator; and `openapi-typescript` converts
OpenAPI to TypeScript types only, not runtime Zod schemas. The generator is dev-only and not shipped in the runtime
bundle, with an exact lockfile pin. It adds a dev dependency that runs locally and in CI, with generation completing in
roughly a second.

Generated contracts preserve API strictness and parity:

- Closed response DTOs (`additionalProperties: false`) generate `.strict()` and reject unknown keys rather than silently
  stripping them.
- Required response fields that have Pydantic defaults are emitted without a schema `default` and remain required, so
  generated Zod rejects their omission rather than filling defaults; optional fields stay optional where the API allows
  omission.
- Open objects, such as request bodies without `additionalProperties: false`, follow OpenAPI default semantics and do not
  reject unknown keys; record/map schemas remain records with their declared value schema.
- String `minLength`/`maxLength` constraints are refined by Unicode code points to match Pydantic lengths.
- Datetimes are timezone-aware offset datetimes, and the error envelope and provisional operator session response models
  are included.
- The operator event stream (`GET /v1/operator/events/stream`) is generated as an SSE helper using the client `sse` API
  rather than default response parsing. Its 200 `text/event-stream` schema documents each SSE `data` field as a JSON
  object (`additionalProperties: true`); the legacy `application/json` media type stays in the snapshot only for the
  additive API-breaking gate.
- The generated SSE core helper (`shared/operator/generated/core/serverSentEvents.gen.ts`) is deterministically
  post-processed by `scripts/postprocess-generated-contracts.mjs` to delegate to the repository hardened client
  `shared/operator/sse-client.ts`. Upstream `@hey-api/openapi-ts@0.99.0` hides non-2xx status, error envelope, and
  response headers, retries non-transient failures such as `401`, and lacks retry jitter. The hardened client preserves
  status, `ErrorEnvelope`, and `X-IBEX-Drain` on `SseError`, and retries only transient failures with jittered
  exponential backoff. `check:contracts` runs the same generation and post-processing pipeline before diffing against the
  committed output.

Console-specific privacy and projection rules stay separate at the BFF boundary, such as stripping `org_id` from D1
payloads and the session payload allow-list, rather than copying field lists into generated contracts. Preview and
proposed surfaces with no live operator API route (Policies, Settings, Incidents, Drift, Audit log, Budgets, Analytics,
Providers, MCP tools, Access) and fixture/UI types remain preview-only and are not generated from OpenAPI. Draining SSE streams use the API's shared
`SERVICE_DEGRADED` IBEX error envelope (`services/api/app/routers/operator_events.py`).

## Surface status

`shared/operator/surfaces.ts` is the machine-readable source of truth. This table is derived from it and checked by `pnpm --filter @ibex/console check:surfaces`.

### Core tier — the memory/context lifecycle

| Surface | Route | Status | Evidence and boundary |
| --- | --- | --- | --- |
| Overview | `/` | Live D1 | Tenant-scoped organization snapshot; no fixture fallback. |
| Agents | `/agents` | Live D2 | Tenant-scoped inventory and detail from `operator.agents.read.v1`; no fixture fallback. |
| Sessions | `/sessions` | Live D3 | Metadata-only session index and turn-to-trace ledger from `operator.sessions.read.v1`. |
| Memories | `/memories` | Live D2 | Metadata-only index from `operator.memories.read.v1`; content is not exposed. |
| Evidence | `/evidence` | Live D2 | Capture completeness and relay delivery from `operator.evidence.summary.v1`; tombstone propagation, receipted erasure jobs, and audit-chain continuity from `operator.evidence.deletions.v1`. Field-level redaction is explicitly unavailable. |
| Directives | `/directives` | Live D5 | Version timeline, the live pointer, and per-version session usage from `operator.directives.read.v1` and `operator.directives.get.v1`; instruction text, diffs, and promotion history are explicitly unavailable. |
| Policies | `/policies` | Preview | Snapshots, readable rules, and diffs; run-to-policy provenance is not connected. |
| Explore | `/explore`, `/explore/t/:traceId`, `/explore/r/:runId` | Live D2 | Metadata-only trace list, multi-run trace view, and validated run detail using `operator.traces.read.v1` and `operator.traces.get.v1`. |
| Platform | `/platform` | Live D1 | Dependency health, ingestion lag, retention, backup, restore, and deployment evidence. |
| Settings | `/settings` | Preview | Illustrative configuration only; no write path, owner attestation, or audit link is connected. |

### Platform tier — hidden from default navigation

| Surface | Route | Status | Evidence and boundary |
| --- | --- | --- | --- |
| Incidents | `/incidents` | Preview | Incident response design; no incident contract is connected. |
| Drift | `/drift` | Preview | Drift inbox and baselines; no drift contract is connected. |
| Audit log | `/audit` | Preview | Audit events and integrity; no append-only audit contract is connected. |
| Budgets | `/budgets` | Preview | Reservation design; no certified accounting watermark is connected. |
| Analytics | `/analytics` | Preview | Usage analytics design; ClickHouse projections are not connected. |
| Providers | `/providers` | Preview | Provider manifests and model capabilities; no operator projection is connected. |
| MCP tools | `/mcp-tools` | Preview | Tool inventory and schemas; invocation auditing is not connected. |
| Access | `/access` | Preview | Members, keys, and roles; AuthService login, MFA, and revocation are not connected. |

`/dashboard` and nested legacy paths return permanent redirects to the approved top-level routes. Unknown legacy paths return `404`.

## Preview policy

Preview fixtures are allowed only under [ADR-0089 §4](../../engineering/adr/0089-product-shape-and-console-scope.md):

- the surface is statically `preview` and renders a persistent `Illustrative preview` banner;
- the page verdict states coverage, for example `0% live · illustrative only`;
- fixture tenant identifiers use the reserved `org_demo_` prefix;
- fixture modules live in `app/lib/*-preview.ts` and are registered in one enumerable registry;
- no live data path imports a fixture module;
- fixtures never contain credentials, tokens, real personal data, or anything that could be mistaken for a secret.

Development demo mode (`CONSOLE_DEMO_ENABLED`) is compile-time `import.meta.dev` only. It renders the `Illustrative` chip, never activates in a production build, and is not a data mode.

## BFF boundary

Browser code calls same-origin Nuxt server routes only:

- `GET /api/operator/context`, `/api/operator/overview`, `/api/operator/platform/health`
- `GET /api/operator/agents`, `/api/operator/agents/:agentId`
- `GET /api/operator/memories`, `/api/operator/memories/:memoryId`
- `GET /api/operator/sessions`, `/api/operator/sessions/:sessionId`
- `GET /api/operator/evidence/summary`, `/api/operator/evidence/deletions`
- `GET /api/operator/directives`, `/api/operator/directives/:directiveId`
- `GET /api/operator/traces`, `/api/operator/traces/:traceId`, `/api/operator/traces/runs/:runId`
- `GET /api/operator/events/stream`
- `GET /api/operator/session/bootstrap`
- `POST /api/operator/session/login`, `/api/operator/session/logout`, `/api/operator/session/refresh`
- `POST /api/operator/agents/:agentId/activate`, `/api/operator/agents/:agentId/pause`, `/api/operator/agents/:agentId/archive`

The three session routes plus the three agent lifecycle mutation routes are the cookie actions the browser can
initiate; `bootstrap` is a same-origin read of non-secret wiring. A data read is not inert on the cookie jar: a `401`
from an expired access cookie makes the BFF rotate the session upstream and relay the new `Set-Cookie` headers on that
response.

### Agent lifecycle mutation boundary

Only the agent lifecycle actions write: `activate`, `pause`, and `archive`. Every other Console data route above is
read-only. Each mutation route targets one fixed upstream path (`/v1/operator/agents/{agentId}/{action}`) with no
caller-supplied URL, origin, or header:

1. The BFF rejects a missing or cross-origin `Origin`, requires the `X-CSRF-Token` header (never falling back to the
   CSRF cookie), validates the UUID agent id and the strict `{ "code": "123456" }` JSON body under a 1 KiB cap, and
   validates an optional `Idempotency-Key` (at most 256 characters) before any upstream call.
2. It calls `POST /v1/auth/step-up/session` with `{ "action": "operator.agent.<action>", "code": ... }`, forwarding
   only the access and CSRF cookies, CSRF header, and the browser's `Origin`/`Referer`. A step-up refusal ends the
   request; the mutation is never called.
3. It calls the fixed mutation route with the single-use `X-IBEX-Step-Up` proof, the same cookies and CSRF header, and
   the optional `Idempotency-Key`. A `401` on either hop is returned without retry or server-side refresh, and the code
   or proof is never logged or returned.

Authorization (owner/admin role in `ibex_core.users` plus `ORG_SETTINGS_WRITE`) is enforced by the API, which also
writes the same-transaction operator agent audit event. All other data routes remain read-only, `CONSOLE_READ_ONLY` is
not consulted, and Console status stays provisional: the two-organization reduced nondev stack mutation journey is
recorded at `engineering/evidence/p0-05/2026-12-30T21-53-05Z-nondev-two-org-mutation-journey/` (P0-05 satisfied;
reduced-profile scope, no hosted/HA or write-gated surface promotion claim).

The BFF strips `org_id` before returning D1 context and overview payloads. Responses use runtime Zod validation,
`Cache-Control: private, no-store`, `Vary: Cookie`, and same-origin SSE restrictions.

## Configuration boundary

| Variable | Meaning |
| --- | --- |
| `IBEX_OPERATOR_API_ORIGIN` | Server-only approved upstream origin for operator reads. |
| `IBEX_OPERATOR_SESSION_COOKIE_NAME` | Access-session cookie name; defaults to `ibex_session`. |
| `IBEX_OPERATOR_REFRESH_COOKIE_NAME` | Refresh-cookie name; defaults to `ibex_refresh`. |
| `IBEX_OPERATOR_CSRF_COOKIE_NAME` | CSRF double-submit cookie name; defaults to `ibex_csrf`. |
| `NUXT_PUBLIC_IBEX_ENV` | Environment label shown in the console chrome. |

Only the three agent lifecycle BFF routes write an operator record; every other operator data route is a read, and the
three session BFF routes (login, logout, refresh) are the only other cookie actions the browser can initiate. A `401`
data read can still rotate the session server-side. The write boundary is structural rather than flag-gated (ADR-0091):
`CONSOLE_READ_ONLY` is reserved and is not consulted by the Nuxt implementation. There is no production preview-data
mode; the only fixture substitution is compile-time `import.meta.dev`. No bearer token is available to browser
configuration, and the client holds no organization ID authority.

## Verification

- `pnpm --filter @ibex/console test` covers contracts including required-field omission and strictness, BFF error-envelope fallback, the agent mutation BFF two-hop path (allowed cookies/headers, step-up-before-mutation, no retry on `401`, strict body/CSRF/origin validation), the transition matrix and client error mapping (`tests/agent-mutation*.test.ts`), generated-contract drift (`tests/check-generated-contracts.test.ts`), query parsing, return-target safety, and surface status.
- `pnpm --filter @ibex/console check:contracts` verifies committed generated contracts match `services/api/openapi.snapshot.json`; CI runs it in `console-quality`.
- `pnpm --filter @ibex/console test:e2e` verifies fail-closed production behavior, legacy redirects, preview labelling, mobile navigation, and WCAG 2.2 AA checks.
- `pnpm --filter @ibex/console test:e2e:live` runs a loopback HTTPS fixture API and the real Nuxt server path. It verifies D1/D2 rendering, access-cookie-only forwarding, SSE resume, hostile-event non-retention, and axe coverage, plus the clean-browser session journey (`e2e/login-journey.spec.ts`): login, live read, server-side rotation, logout, rejected token, refresh replay with family revocation, and the origin rule. The two-tenant journey (`e2e/tenant-journey.spec.ts`) runs there too, against the same loopback stand-in. The agent lifecycle journey (`e2e/live-agent-mutation.spec.ts`) drives activate/pause/archive with a step-up code through the BFF and asserts status updates, archive confirmation, audit events, forwarded cookies/headers, code non-retention, and a cross-tenant `404` against the stand-in. That loopback stand-in is local BFF contract evidence; the real two-organization reduced nondev stack mutation journey (TOTP step-up, per-action audit rows, cross-tenant `404` at BFF and API) is recorded at `engineering/evidence/p0-05/2026-12-30T21-53-05Z-nondev-two-org-mutation-journey/` (P0-05 satisfied, reduced-profile scope).

Any expansion beyond the current live slice must add an owning API contract, tenant-negative tests, redaction/hostile-content tests, accessibility checks, performance evidence, and a rollback plan before changing this README's status.
