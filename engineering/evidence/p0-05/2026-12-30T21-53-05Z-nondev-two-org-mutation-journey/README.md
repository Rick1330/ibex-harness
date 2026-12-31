# P0-05 evidence — two-organisation nondev agent mutation journey

One recorded run of `services/console/e2e/real-agent-mutation-journey.spec.ts` against the **real reduced
non-development stack**: staging `AuthService` (Go, HTTP + gRPC over TLS) with TOTP step-up enabled and both
owners enrolled through the internal `totp-enroll` CLI, the Python management API (uvicorn with TLS), a real
PostgreSQL 16, a launcher-owned real Redis, the Nuxt Console with its same-origin Nitro BFF, and Playwright's
Chromium. TEI, the memory service, the workers and ClickHouse are skipped, as the `nondev` profile intends for
operator mutations.

This is the exit evidence for matrix row **P0-05**
(`engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md:67`, slice C7a): one recorded run with each
assertion named, covering two organisations, TOTP enrollment and step-up, the three agent lifecycle mutations
through the Console UI, the per-action audit rows, and a cross-tenant `404` at both the BFF and the API. It records
what the run asserted and, separately, what the launcher guaranteed; the two are not the same kind of evidence and
are labelled as such below.

## Run

| | |
|---|---|
| Command | `cd services/console && IBEX_REAL_DSN='postgres://ibex:ibex@127.0.0.1:5434/ibex_test?sslmode=disable' IBEX_REAL_EVIDENCE_FILE=/tmp/opencode/pr5-evidence-final.json ../../node_modules/.bin/playwright test -c e2e/playwright.real-mutation.config.ts` |
| Result | **1 passed (1.9m)**, exit 0 |
| Ran at | `e11db657d90d1d52a91eca91c87d6b3b22a37fed`, tree `ee35eca29353e9ac0bdf60d7cfe7f3343d1b3a8d` |
| Profile | `IBEX_REAL_PROFILE=nondev`, set in `services/console/e2e/playwright.real-mutation.config.ts` and for the web server |
| Recorded environment | `"environment": "staging"` in `run-evidence.json` |
| Stack | Own disposable PostgreSQL 16 on `127.0.0.1:5434`, launcher-owned Redis on `6380`; reduced nondev stack: AuthService (Go, HTTP + gRPC TLS), Python API (uvicorn TLS), real PostgreSQL, real Redis, Nuxt Console + Nitro BFF, Chromium; TEI, memory service, workers and ClickHouse skipped |
| Host | 14 GB RAM, Linux, Podman |

### Source identity

`run-evidence.json` records `"sourceIdentityUnavailable": true`. The worktree carried untracked `node_modules` and
`.venv` dependency symlinks, which are not readable files, so the harness could not compute the H1 source-identity
git hash and recorded the fallback `"commit": "e11db657d90d1d52a91eca91c87d6b3b22a37fed"` (the PR5 code head) with
the `sourceIdentityUnavailable` flag instead of failing before the first assertion. The run's working tree matched
that commit for tracked source; the evidence files were added in the following commit.

## Assertions, as named by the run

| # | Assertion | Asserted in the spec | Recorded in `run-evidence.json` |
|---|---|---|---|
| S1 | the nondev stack runs staging with TOTP enabled and two provisioned organisations | `profile === "nondev"`, `environment === "staging"`, `totpEnabled === true`, two tenants, both owners `totpEnrolled === true`, both `totpUriFile` published, distinct organisation ids | `profile: "nondev"`, `environment: "staging"`, `totpEnabled: true`, `tenantCount: 2` |
| S2 | both owners hold distinct enrolled TOTP secrets (enrolled by the launcher's internal `totp-enroll` CLI) | both secrets non-empty and distinct, read in-process only and never logged | `alphaEnrolled: true`, `betaEnrolled: true`, `distinctSecrets: true` (the `totpEnrolled` flags asserted in S1 are recorded here) |
| S3 | one wrong TOTP code is refused with no mutation, no audit row, and a continuous audit chain | `403 PERMISSION_ELEVATION_DENIED`, alert shown, code cleared, status unchanged, refusal carries no `eyJ` proof, audit entries unchanged and chain continuous | `wrongStatus: 403`, `wrongCode: "PERMISSION_ELEVATION_DENIED"`, `alertShown: true`, `codeCleared: true`, `statusUnchanged: true`, `auditEntriesBefore: 0`, `auditEntriesAfter: 0`, `auditEntriesUnchanged: true`, `continuityOk: true` |
| S4 | pause, activate and archive through the Console UI with fresh live TOTP codes append one audit row each | pause, activate and archive responses are BFF `200` with the expected status and carry no `eyJ` proof or submitted code; page URL, DOM and browser storage carry no code or proof; three audit rows, ordered by `seq`, with expected action/status/purpose/policy result/object type/object id/request id/payload keys/`step_up_jti` presence/idempotency flag; no foreign-org row; audit output carries no otpauth URI, TOTP secret, PAT or raw proof id | `statuses: {pause: 200, activate: 200, archive: 200}`, `finalStatus: "archived"`, `entriesBefore: 0`, `entriesAfter: 3`, `entriesDelta: 3`, `continuityOk: true`, `rowCount: 3`; `actions: ["operator.agent.pause", "operator.agent.activate", "operator.agent.archive"]`; `statusesAfter: ["paused", "active", "archived"]`; `purposeAllMatched: true` (`operator_agent_lifecycle`), `policyResultAllAllowed: true` (`allow`), `objectTypeAllAgent: true`, `objectIdAllMatched: true`, `requestIdPresentAll: true`, `payloadKeysExactAll: true` (`action`, `agent_id`, `idempotency_keyed`, `status_after`, `step_up_jti`), `stepUpJtiPresentAll: true`, `idempotencyKeyedAll: true`, `foreignRowsReferencingAgent: 0`; `codesInUrl: false`, `codesInDom: false`, `codesInStorage: false`, `proofInDom: false` |
| S5 | beta's session is refused cross-tenant at the BFF and API with `404 NOT_FOUND`, and alpha's agent and audit ledger are unchanged | BFF GET `404 NOT_FOUND`; BFF POST mutation `404 NOT_FOUND` and not `403` (the POST sends beta's live TOTP code, so non-`403` is consistent with beta's step-up being accepted before the tenant lookup, but acceptance is inferred from BFF ordering rather than directly observed); no alpha identifier in either response; alpha agent stays archived; alpha audit entries and chain, beta audit entries and foreign-row count unchanged | `foreignGetStatus: 404`, `foreignGetCode: "NOT_FOUND"`, `foreignGetLeak: false`; `foreignMutationStatus: 404`, `foreignMutationCode: "NOT_FOUND"`, `foreignMutationLeak: false`, `foreignMutationNotPermissionRefusal: true` (`404`, not `403`); `alphaAgentStillArchived: true`, `alphaAuditEntriesBefore: 3`, `alphaAuditEntriesAfter: 3`, `alphaAuditEntriesUnchanged: true`, `betaAuditEntriesUnchanged: true`, `auditContinuityOk: true`, `alphaAuditRowCount: 3`, `foreignRowsReferencingAgent: 0` |

`playwright-transcript.txt` is the complete, unedited reporter output. `run-evidence.json` is the run's own record,
redacted: scenario names, statuses, error codes, booleans, counts and action names only. The table above keeps
values asserted only in the spec separate from values stored in `run-evidence.json`.

## What the run asserts, and what the launcher guarantees

| Acceptance element | Evidence | Kind |
|---|---|---|
| Real nondev stack: staging AuthService, API, PostgreSQL, Redis, Console + Nitro BFF, Chromium | `real-stack.mjs` launched by `playwright.real-mutation.config.ts`; S4 mutations succeed end-to-end with live TOTP codes and observed audit rows | asserted indirectly (the journey exercises each service); stack composition is launcher-owned |
| TOTP enabled for the profile | S1 reads the launcher's published stack state (`totpEnabled: true`); S3/S4 prove codes accepted/refused by AuthService step-up | asserted (state fields) / launcher-provisioned |
| Both owners enrolled with distinct secrets, via internal `totp-enroll` CLI | launcher enrolls owners and publishes URI files; S1 asserts `totpEnrolled` and URI-file presence; S2 reads them in-process and checks non-empty and distinct | launcher-provisioned (enrollment); asserted (presence and distinctness) |
| TOTP master key, per-org service credentials, Redis, database roles, AGENT fixtures | `real-stack.mjs` generates the TOTP master key, per-org service credentials, Redis, and the two organisation/agent fixtures | **launcher-provisioned; no assertion inspects these directly** |
| Wrong code refused | S3 — `403 PERMISSION_ELEVATION_DENIED`, alert shown, code cleared, status unchanged, 0 audit rows before and after, chain continuous | asserted |
| Lifecycle mutations with step-up | S3/S4 — UI dialog, live TOTP code per action, BFF `200`, final status `archived`, no code/proof in URL, DOM, storage or response | asserted |
| Per-action audit rows | S4 — 3 rows with expected action/status/purpose/policy result/object type/object id/request id/payload keys/`step_up_jti` presence/idempotency flag, ordered by `seq`, no foreign-org row | asserted |
| Audit rows read-only, tenant-scoped | `services/console/e2e/real-agent-audit-query.py` connects as owner **to read only**, with an explicit `org_id` predicate on every query; S4/S5 use it | asserted (read-only helper); helper access is test-only |
| Cross-tenant refusal | S5 — BFF GET `404 NOT_FOUND`, BFF POST mutation `404 NOT_FOUND` and not `403`; beta's step-up acceptance is inferred from BFF ordering, not directly recorded; no alpha identifier in either response; alpha agent stays archived, alpha audit rows stay 3, beta audit unchanged, 0 foreign rows | asserted |
| No codes/proofs in browser surface or responses | S4 — URL, DOM (body text), localStorage/sessionStorage and mutation response text checked against every submitted code and `eyJ` proof; tracing and video off | asserted by inspection / assertion |

The launcher-owned rows are the honest limit of this record: the journey passed with the launcher provisioning the
TOTP master key, per-org service credentials, Redis, database roles and the two organisation/agent fixtures, but no
test inspects those launcher inputs directly. Treat them as inherited from the launcher, not demonstrated by an
assertion. The audit rows are queried read-only with an explicit `org_id` predicate; the helper never prints the DSN,
actor, token, TOTP code or raw step-up proof id.

## What this establishes, and what it does not

**Establishes:** the P0-05 two-organisation real reduced-stack agent mutation journey — nondev/staging TOTP-enabled
stack with two enrolled owners and distinct secrets; wrong-code refusal with no status change and no audit row;
pause, activate and archive through the Console UI with fresh TOTP step-up proofs, per-action audit rows carrying
identifiers and result metadata only, and no code/proof leakage; and cross-tenant refusal `404 NOT_FOUND` at both
the BFF and the API, the API refusing with `404 NOT_FOUND` (not `403`; beta's step-up acceptance is inferred from
BFF ordering rather than directly recorded), with alpha's state and audit ledger unchanged. This satisfies P0-05
within the reduced nondev profile.

**Does not establish:** any full-profile or C2b evidence (TEI, embedder, memory service, workers, ClickHouse are
skipped in this profile); hosted or HA behaviour; measured SLOs; a write-gated surface promotion of the Console
(Console status stays `provisional`); org switching; provisioning (`P1-40`, owner-blocked); preview surfaces
(`P2-05`, open); or any hosted two-tenant evidence.

## Redaction

The transcript contains no PAT, cookie value, key material, DSN, otpauth URI or TOTP code; the run logged no request
bodies. `grep -ciE 'pat_[a-z0-9]{8,}|bearer [a-z0-9]|ibex_session=|ibex_refresh=|password|otpauth://|secret='
playwright-transcript.txt` returns 0.

`run-evidence.json` was written by the test's evidence sanitizer (`writeMutationEvidence` /
`assertEvidenceSanitized` in `services/console/e2e/real-agent-mutation.ts`), which refuses to write the file if its
serialized payload contains any tenant `orgId`, `userId`, or `agentId`, a PAT file content, an otpauth URI or its
secret, or any submitted TOTP code; the launcher `runId` correlation UUID is the only UUID retained. The file carries
scenario names, statuses, error codes, booleans, counts and action names only — no tenant, actor, agent or secret
values.

## Change note

The implementation is the PR5 code head `e11db657d90d1d52a91eca91c87d6b3b22a37fed` (tree
`ee35eca29353e9ac0bdf60d7cfe7f3343d1b3a8d`); the run above executed on that tree after the PR5 branch merged the
updated nondev stack, and these evidence files are refreshed from that run together with the docs/truth-sync update.
Later commits on the branch before merge (`b52357850` adds the gitleaks allowlist and renames the RFC test-vector
constant; the base merge `1f8497cc40` brings the audit-branch migration-test refactor) do not change the exercised
runtime paths. Status surfaces keep the Console `provisional` and record P0-05 satisfied in reduced-profile scope;
no hosted/HA or write-gated promotion is claimed.
