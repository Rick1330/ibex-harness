# V1 completion matrix — 2026-12-06

**Title:** Every canonical row that gates V1, its disposition at this base, the corrections to records that are now stale, and the intake of the newer proposals — so nothing disappears and no stale count governs sequencing.
**Base:** `main` at `ad09174e` (2026-12-06). Every `file:line` resolves at that commit.
**Status:** Execution view. It promotes no ledger row, closes no gap, and rewrites no dated record. `17` remains the gate ladder, `37` the accepted decisions and stage sequencing, `35` the row identity, `18` the gap register, `31` the W-wave map, `00` the capability-status authority, `36` the tenancy posture, `38` the execution addendum.
**Reads with:** all of the above, plus ADR-0088/0089/0090/0091/0097/0098/0099.

## 0. What this document is, and is not

It is a **current per-row view**. It adds three things the canonical set does not carry in one place: a disposition for every canonical row at this base, an explicit intake of the six December strategy documents — the business plan, the audience/launch/YC plan, the complete V1 plan, the founder communication guide, the positioning/memory/architecture review, and the signal/gaps/seven-days plan — and one serial queue.

It is not a second roadmap. `37` still sequences the four stages and still holds the decisions. Where this file and `37` disagree, `37` wins; the disagreements are listed in §5 rather than resolved here.

## 1. Evidence classes

Every row below carries one class. They are not interchangeable, and a row is only as strong as its weakest class.

| Class | Means |
|---|---|
| `executed` | A command in this repo produced the evidence at or after the cited commit |
| `artifact` | A committed artifact records the result (a report, a manifest, a recorded run) |
| `test-src` | A test exists in source; nobody has re-run it for this matrix |
| `code` | The implementation exists in source; no test or artifact is cited |
| `none` | Nothing found |

**This matrix ran no acceptance suite.** Source inspection is not a test run. Where a row says `test-src` or `code`, that is its ceiling here.

## 2. Arithmetic, recomputed

`37:8` says "84 open rows"; `35:388` says 75 staged rows. Neither is current: rows have closed since, and `37` also carries decisions and stage-4 items that `35` does not.

Distinct canonical IDs in this matrix: **198**. Records enumerated: **201** — the three extras are `GAP-003` (an alias with a broader residual) and the historical `D-E`/`D-F`.

| Group | Count | Where defined |
|---|---|---|
| `P0-*` | 22 | `27` §3, `35` |
| `P1-*` | 51 | `27` §4, `35` |
| `P2-*` | 25 | `27` §5, `35` |
| `GAP-*` | 12 (11 rows + `GAP-003`, an alias with a broader residual) | `18` |
| `S*` | 14 | `35` §5 |
| `G*`, `R*`, `O*`, `W*`, `D0*` | 22 | `35` §3–§6 |
| `D1`/`D4`/`D6`/`D11` | 4 | `35` §4.2/§5.2 |
| `D-S1…D-S9` | 9 | `36` |
| `37` decisions 1–10, `D-A`/`D-B`/`D-C`/`D-D` | 14 | `37` §1, §2.6 |
| `31` `D-E`/`D-F` (historical) | 2 | `31:191-192` |
| `T1.1…T1.8` | 8 | `37` §3.8 |
| `G0…G11` | 12 | `17` |
| `ADR0097-B1…B6` | 6 | ADR-0097 Evidence |
| **Total** | **201** | |

The total counts **records, not work**. `GAP-003` is an alias for the three surfaces `P0-14` covers, but `18:9` still records a broader registry residual, so it stays visible rather than folded away. `D-E` and `D-F` are historical (`31:191-192`; `D-E` decided 2026-11-11, `D-F` answered by `P1-51`/ADR-0097), carried so they cannot reappear as open questions. `35:389` also maps 38 W-wave items from `31`; those are tracked in §3.6 rather than counted here, because most alias a `P*` row.

No completion percentage is claimed: several rows are unverifiable without a run, and a percentage over a mixed-evidence population is a false precision.

## 3. Per-row disposition

Legend: **D** = disposition, **C** = evidence class (§1), **Next** = the bounded chunk that changes it, **Dec** = a decision only the owner can take.

### 3.1 `P0-*` — 22 rows

| ID | D | C | Evidence / source | Residual and next | Dec |
|---|---|---|---|---|---|
| P0-01 | closed | artifact | `31:36`, `35` §8 | — | — |
| P0-02 | closed | artifact | `31:37` | — | — |
| P0-03 | closed by exclusion | artifact | `31:38`, `37:26` | Helm retired | — |
| **P0-04** | **stale — partial** | test-src | `services/console/e2e/real-clean-browser-journey.spec.ts` (#1368) asserts the journey on the dev stack; excluded from default Playwright (`services/console/playwright.config.ts:13-19`), no `test:e2e:real` CI caller; C2a `77db1f30` is `real-auth-session.spec.ts` on a reduced nondev stack and explicitly disclaims `P0-21`/`P2-07`/`P0-22` | No clean-browser run cited; development session path and production-session proof remain | — |
| P0-05 | open | code | no operator mutation route; three session POSTs only | Console core mutations (stage 4) | D-C answered |
| P0-06 | open | code | Capability DSNs (`infra/compose/v1-single-node/compose.yml:296,344,387`) and startup assertions (`services/api/app/db.py:38-50`, `services/auth/cmd/auth/login.go:58-84`, `services/proxy/internal/bootstrap/postgres.go:281-306`, `services/memory/app/capability_login.py:31-39`, `services/worker/app/db.py:106-120`) exist; C2a reduced-stack nondev session proof delivered (`77db1f30`); C2b labelled reconstruction records `blocked-capacity` (attribution unverified) | Full-profile two-tenant proof remains | — |
| P0-07 | closed | artifact | `31:42` | — | — |
| P0-08 | closed | artifact | `31:43` | — | — |
| P0-09 | post-V1 | code | `37:20` | Off-host target | D-D |
| P0-10 | open | artifact | `engineering/evidence/pitr/pitr-report.json` (targeted, `rpo_pass:false`) | Untargeted restore; C5a `tenant_isolation_post_restore:true` covers organizations only and claims no RPO/RTO; full-store isolation (`C5e`); per-release drill; §5.7 ruling | §5.7 ruling |
| P0-11 | post-V1 | code | `37:20` | Signed numbers | D-D |
| P0-12 | closed | artifact | `35` §3.1 | — | — |
| P0-13 | closed | artifact | `35` §3.1 | — | — |
| P0-14 | closed | artifact | registry 77 routes / 20 gRPC / 8 MCP | Events out of scope | — |
| P0-15 | closed | artifact | truth pass, `35` §6.1 | — | — |
| P0-16 | closed | artifact | `31:51` | GAP-004 measurement separate | — |
| P0-17 | closed | artifact | ADR-0097 | — | — |
| P0-18 | closed | artifact | `31:54` | — | — |
| P0-19 | open | code | Workflow gate wired (`.github/workflows/ci.yml:140`); `37:35,61` reclassifies to in-profile/operator-supplied half | Human paging destination | owner/deployment destination |
| P0-20 | open (narrowed) | code | `37:22` decision 5 (146 unrecorded at that date); current `benchmarks/scripts/check_reproducibility.py`: 5 artifacts, 153 runs, 2 with `provenance.status=recorded` (151 unrecorded); ranking baseline lacks `sha`/`gold_set_hash`/`seed` | Provenance block on artifacts | — |
| P0-21 | open | test-src | Test sources: `services/proxy/proxy_security_chat_cross_tenant_test.go:58-103,108-126`; `services/api/tests/integration/test_operator_route_tenancy.py` (#1192); `services/console/e2e/real-tenant-journey.spec.ts` (#1357). C2a disclaims `P0-21`; C2b is a labelled reconstruction recorded as `blocked-capacity` (attribution unverified, not a pass) | Supported-profile two-tenant acceptance | — |
| P0-22 | open | code | Only staging+mock start recorded; C2a is staging and disclaims `P0-22`; C2b labelled reconstruction records `blocked-capacity` (attribution unverified) | Production-profile chat acceptance | — |

### 3.2 `P1-*` — 51 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| P1-01..03 | closed | artifact | `35` §3.1 | — |
| P1-04 | closed | test-src | Canonical ADR-0097 §8 pins agree across dev/test/overlays/bundle/profile/CI/docs: `pgvector/pgvector:0.8.6-pg16@sha256:ccc6e83d…` (`infra/compose/dev/docker-compose.yml`:17, `infra/compose/test/docker-compose.yml`:4, `infra/compose/overlays/host/dev.yml`:3, `infra/compose/overlays/host/test.yml`:3, `infra/compose/bundles/memory-context.yml`:19,44, `.github/workflows/ci.yml`:789, `benchmark.yml`:151, `infra/compose/v1-single-node/postgres/Dockerfile`:14); `redis:7.4.2@sha256:fbdbaea4…` (`infra/compose/dev/docker-compose.yml`:35, `infra/compose/test/docker-compose.yml`:47, `infra/compose/overlays/host/dev.yml`:18, `infra/compose/overlays/host/test.yml`:19, `infra/compose/v1-single-node/compose.yml`:99, `.github/workflows/ci.yml`:1476,1810,1852,2073,2195,2391,2468,2526,2589,2651,2701,3313,3364, `.github/workflows/benchmark.yml`:164); `clickhouse/clickhouse-server:24.8.14.39@sha256:1ffa82ed…` (`infra/compose/dev/docker-compose.yml`:49, `infra/compose/test/docker-compose.yml`:57, `infra/compose/overlays/host/dev.yml`:30, `infra/compose/overlays/host/test.yml`:29, `.github/workflows/ci.yml`:2218,3215). Docs `site/content/docs/12.deployment/01.docker-compose.md`:48-52, ADR amendment `engineering/adr/0097-v1-supported-profile.md`:287-295, and guard `infra/scripts/check-dependency-pins.py` + `infra/scripts/test_check_dependency_pins.py` wired in repo-guards. Retired Helm sentinel (`37` decision 9; ADR-0097 §10) and reference-only TEI (P1-05, outside V1) unchanged and excluded | — |
| P1-05 | not in V1 | code | `35` §7 | — |
| P1-06 | closed | test-src | `35` §4.1 | — |
| P1-07 | open | code | lightweight, unsigned tags | D-A |
| P1-08 | open | code | manifest unsigned | signing + verification |
| P1-09 | open | code | SBOMs exist; no verify | cosign verify |
| P1-10 | open | code | Not reproducible (`engineering/quality/base-images.md` §"Reproducibility status" (lines 418-428): two builds of the same commit differ by `created` timestamp/mtimes); build-time `apt-get upgrade` present again in runtime Dockerfiles since `bd8cb554`; weekly image refresh is cache-only/non-publishing (`.github/workflows/image-security-refresh.yml:73-94,155-182`) | reproducible builds |
| P1-11 | closed | test-src | merged `d7ff50b6` wires the release workflow to fetch and pass bundle smoke results into the release manifest (`.github/workflows/release-docker.yml:115-176,371-404`); `infra/scripts/release-manifest.py:317,355-382` promotes only matching results (pre-existing, not changed in that commit); tests `infra/scripts/test_release_manifest.py:190-215` | — |
| P1-12..13 | closed | test-src | `35` §5.1 | — |
| P1-14 | closed | test-src | `f9a58e5f` made the Host/Origin lists env-configurable (`services/mcp-memory/app/config.py:98-130` exposes `IBEX_MCP_ALLOWED_HOSTS`/`_CSV` and `IBEX_MCP_ALLOWED_ORIGINS`/`_CSV` with empty fail-closed default); `c41cc09f` added the protected-profile gate `allow_test_hosts=cfg.env == "development"`. At matrix base `ad09174e`, `services/mcp-memory/app/main.py:80-82` forwards parsed lists and `services/mcp-memory/app/server.py:263-287` enables SDK DNS-rebinding protection outside development with the configured lists. Direct tests: `tests/test_transport_security.py` (allowed/unknown/unconfigured/development + missing-Host under configured allow-list), `tests/test_config.py` (parsing + all four env aliases), `tests/test_main_memory.py` (wiring). Empty default stays fail-closed outside development; ADR-0097 selects `v1-single-node` as the one supported profile with MCP memory optional/default-off, and that profile does not launch or configure `mcp-memory`, so no deployment Host is defined there to derive a default from | — |
| P1-15 | closed | artifact | truth pass | — |
| P1-16 | closed | test-src | `packages/telemetry/env.go:17-130` parses scheme-authoritative OTLP endpoints (`https://` selects TLS; `http://` and schemeless stay cleartext; malformed/unsupported endpoints fail `ConfigFromEnv`); `packages/telemetry/tls.go:32-154` loads standard OTel CA/client certificate variables with trace-specific precedence and fails closed on unreadable, empty, malformed, incomplete, or mismatched inputs (TLS 1.2 minimum); `packages/telemetry/exporter.go:36-55` supplies explicit per-scheme transport credentials so certificate variables cannot upgrade cleartext and `OTEL_EXPORTER_OTLP[_TRACES]_INSECURE` cannot downgrade `https://`. Direct tests: `packages/telemetry/env_test.go:131-176` (endpoint scheme table), `packages/telemetry/tls_internal_test.go:18-82` (clientTLSConfig defaults and CA pool), `packages/telemetry/tls_test.go:224-479` (fail-closed, precedence, and Init file revalidation), `packages/telemetry/exporter_transport_test.go:159-518` (loopback TLS/cleartext, mTLS, wrong-CA, hostname-mismatch, untrusted-client, traces-precedence rejection). Docs aligned: `engineering/ENVIRONMENT_VARIABLES.md`, `engineering/adr/0019-opentelemetry-provider-configuration.md`, `site/content/docs/11.operations/01.observability.md`, `packages/telemetry/README.md`; `infra/scripts/e2e_phase25.sh` passes endpoint schemes through unchanged | — |
| P1-17 | closed | artifact | rotation model documented as single-active-value coordinated restart with no overlap window (accepted ADR-0096 `engineering/adr/0096-context-grpc-caller-authentication.md`:106-107); current-facing docs aligned (`engineering/DEPLOYMENT.md` §10.3, `engineering/SECURITY.md` §6.3, `engineering/ARCHITECTURE.md`, `engineering/runbooks/RUNBOOKS.md`) and procedure added in `engineering/runbooks/RUNBOOK-credential-rotation.md` | — |
| P1-18 | closed | artifact | truth pass | — |
| P1-20 | closed | artifact | `35` §8 | — |
| P1-21 | open/partial | code | `failed_tasks` retention is grant-based by design: the table has no RLS because `org_id` is nullable. `ibex_app` holds INSERT only (`000021`:29; SELECT revoked in `000022`:2); `ibex_service` holds the column-scoped SELECT/UPDATE/DELETE the retention definers need, and `ibex_worker` holds only EXECUTE (`000076`:10-13,174-184) | The guarantee is grant-based; evidence or a decision is needed before any policy-based claim |
| P1-22 | open/partial | artifact | C5b `engineering/evidence/upgrade-rollback/README.md:3-12,20-28`: `v0.1.10`→head core-slice start/upgrade/rollback, schema 76→80, pgBackRest snapshot, no RPO/RTO, no `v0.1.9` application start; `v0.1.9` 39→80 migration span remains `TestUpgradeRehearsal_V019ToHead` | `v0.1.9` application start impossible (predates profile); full profile/TEI excluded; no concurrency, ClickHouse or clean irreversible rollback; snapshot is online full backup, not stopped-cluster; `v0.1.9` 39→80 migration span remains P1-22 |
| P1-23 | closed | artifact | Structural limits recorded in `site/content/docs/12.deployment/06.upgrade.md`:104-120 and `engineering/evidence/upgrade-rollback/README.md`:340-350; three up→down→up cycles remain (`infra/migrations/postgres/migrate_memory_artifact_refs_integration_test.go`:36-57, `migrate_memory_lifecycle_erasure_state_integration_test.go`:37, `tenancy_provision_integration_test.go`:145): destructive down guards refuse while lifecycle/erasure state, rows or receipts exist (`infra/migrations/postgres/000045_memory_lifecycle.down.sql`:7-16, `000072_memory_artifact_refs.down.sql`:11-12, `000073_erasure_store_receipts.down.sql`:20-21, `000074_memory_lifecycle_erasure_state.down.sql`:13-23, `000078_memory_cache_erasure.down.sql`:22-38, `000080_erasure_receipt_coverage.down.sql`:63-68), and cluster-global role drops are blocked with SQLSTATE `2BP01` while another database in the cluster holds the grants (`migrate_integration_main_test.go`:14-55) | — |
| P1-24 | open — decision-blocked | code | purge exists (`services/worker/app/tasks/lifecycle_erasure/`); no lifecycle rule | bucket rule — owner policy choices open: object-store expiry window, legal-hold-safe behavior, bucket scope |
| P1-25 | open/partial | code | Gate wired (`.github/workflows/memory-benchmark.yml:954-988`, `.github/scripts/check-required-ci-gates.sh:140-171`); the live `main` rule does not enforce it | Live branch protection enforces five of nine contexts (`35` §3.2); enforce the gate |
| P1-26/27 | post-V1 | code | `37:22` | — |
| P1-28/29 | not in V1 | code | `35` §7 | — |
| P1-30/31 | not in V1 remainder | code | `35` §7 | — |
| P1-32 | not in V1 | code | `35` §7 | — |
| P1-33 | post-V1 | code | `37:22` | — |
| P1-34/35 | closed | artifact | `35` §8 | — |
| P1-36/37 | not in V1 | code | `35` §7 | — |
| P1-38/39 | post-V1 | code | `37:22` | — |
| P1-40 | open | none | No provisioning route exists; the nearest seam is org suspend/delete in `organizations.py` | Provisioning (stage 4) |
| P1-41 | open | code | duplicated Zod schemas | generate from OpenAPI |
| P1-42 | open | code | memory `{"detail"}` vs `{"error"}` | unify envelope |
| P1-43..45 | closed | artifact | `35` §3.1 | — |
| P1-46 | open → record-only | code | Docs already state no support window (`site/content/docs/12.deployment/06.upgrade.md:113`, `engineering/RELEASING.md:211-217`); decision 8 (`37:25,40`) | Record edits in `06.upgrade.md:125`, `35:93`, `00:40` need owner sign-off per `38:122-125` |
| P1-47 | open | code | no soak evidence | load evidence |
| P1-48/49 | closed | code | `35` §4.1 | — |
| P1-50 | closed | artifact | truth pass | — |
| P1-51 | closed | artifact | `35` §8 | — |
| P1-52 | open | code | proxy 20 ms is a target; no published p99 | measurement, not a gate |

### 3.3 `P2-*` — 25 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| P2-01 | closed | test-src | No-op/probe worker registrations (`extraction_noop`, `embedding_noop`, `mcp_audit_noop`, `result_probe`, `noop_sweep`, `always_fail`) and the `maintenance-noop-sweep` beat entry removed; `services/worker/app/task_names.py` keeps the seven real `ibex.worker.*` tasks, `services/worker/app/celery_app.py` keeps their routes and real beat entries, and the pre-existing real `ibex.privacy.apply_capture_redaction` task remains registered; test-only probes live in `services/worker/tests/integration/task_probes.py` with `shared=False` so they never register on production apps; regression coverage in `services/worker/tests/unit/test_celery_app.py`, `test_beat_config.py`, `test_task_time_limits.py` and `services/worker/tests/integration/test_worker_queues.py`, `test_dead_letter_integration.py`, `test_result_backend.py`, `test_beat_schedule.py` | — |
| **P2-02** | **conflict** | code | `37:69`; `35:319` | stage 4 in `37:69`, excluded in `35:319`; `37` wins |
| P2-03/04 | closed | artifact | `35` §3.1 | — |
| P2-05 | open | code | policies/settings preview | stage 4 |
| P2-06 | closed | artifact | unread `JWT_KEYSET_GRACE_SECONDS`, `JWT_PUBLIC_KEYS_PEM`, and `JWT_KEY_ID_CURRENT` marked unsupported and removed from the supported JWT table (`engineering/ENVIRONMENT_VARIABLES.md` JWT signing and verification plus API rows); supported model documented as Auth single active signing key with no supported previous-key grace, and API-local multi-PEM acceptance is not a grace mechanism (replace PEM, do not append old keys) in `engineering/runbooks/RUNBOOK-credential-rotation.md`; stale keyset/metric claims corrected (`engineering/TESTING_STRATEGY.md`, `engineering/TROUBLESHOOTING.md`, `engineering/MONITORING.md`, `engineering/runbooks/RUNBOOKS.md`) | — |
| **P2-07** | **stale — evidence exists** | test-src | `services/console/e2e/real-tenant-journey.spec.ts:25-34` (#1357) asserts two real orgs and a non-leaking 404 but runs development/provisional HMAC and says `P2-07` stays open; C2a disclaims `P2-07`; C2b `blocked-capacity` failed attempt | Supported-profile RS256 and full-store two-tenant browser proof (hosted/HA excluded) |
| P2-08 | closed | test-src | `35` §5.1 | — |
| P2-09 | open | code | No whole-body cap in API/memory/MCP; proxy has `BodySizeLimitMiddleware` (`services/proxy/internal/http/middleware.go:135`) | cap; D-S8 owner decision for per-service limits/maximums (`39:221`, `36` §9) |
| P2-10/11 | closed | artifact | `35` §3.1 | — |
| P2-12 | open/partial | code | monthly purge; finance period unratified | finance |
| P2-13..15 | closed | artifact | truth pass | — |
| P2-16 | closed | test-src | Complete reported total and focused tests merged on main at `5d3e5e07`/`b392d313` (PR #1493, issue #1492 closed): complete reported total implemented in `services/context/app/assemble.py:373,380-388` as directive + messages + tool schemas + formatter overhead + packed memory, each once; budget subtraction unchanged (`services/context/app/budget.py:188-216`); response mapping in `services/context/app/server.py:728-751` retains component fields; tests in `services/context/tests/test_assemble.py` (overhead once, budget invariant, no-tools, combined no-tools/empty-memories, fully empty assembly, L2 fallback, near-window large tools) and `tests/test_server.py`; contract wording in `engineering/API_DOCUMENTATION.md`, `packages/proto/proto/ibex/context/v1/context.proto`, `services/context/README.md`; assembly benchmark coverage merged on main at `d8256f645174f425e3e558f09fbf2861c1e4e59f` (PR #1497, issue #1496 closed) in `benchmarks/context/assemble_load.py` records and gates complete `tokens_used` exceeding the returned component sum, with tests in `services/context/tests/test_load_open_loop.py` and `benchmarks/scripts/test_context_assembly_artifact.py`, docs in `benchmarks/context/README.md`, and published benchmark JSON schema/payload unchanged | — |
| P2-17 | open/partial | test-src | OpenAI-family accuracy study merged on main at `fc2eb16caa8ffe93e9535f4db95761a87d9c0209` (PR #1509): deterministic 14-vector synthetic corpus across ASCII/prose, code/JSON/punctuation, CJK/non-ASCII, emoji, and long/near-window text with exact offline Go tokenizer counts and provenance (`engineering/evidence/p2-17-token-estimate-accuracy/corpus.v1.json`, baseline commit `d906966b397adb01768f3719dc40cbb3d3bac2b7`, canonical corpus sha256 `30cfd4057130df4f838b92778cc8729c9fc829abc701bc00f36eb7dc4dc251dd`); measured worst undercount `o200k_base` 587 tokens vs 2,560 buffer, `cl100k_base` 750 tokens vs 327 buffer on the 16,385-window model, so `cl100k_base` `safety_buffer_fraction` raised 0.02 → 0.05 (819 tokens; `packages/provider/scripts/export_capabilities/catalog.go` and generated `services/context/app/data/model_capabilities.v1.json`) for this committed corpus only; regression tests in `services/context/tests/test_estimate_accuracy.py` (including production `BudgetCalculator` buffer coupling) and Go committed-artifact freshness test; finite-corpus break-even limits documented (10-repeat CJK covered, 11 repeats exceeds `cl100k_base` 0.05; 58-repeat CJK covered, 59 exceeds `o200k_base` 0.02); Claude ground-truth measured bound/owner decision and proxy budget-admission heuristic remain outside this slice | Claude ground-truth measured bound/owner decision; proxy budget-admission heuristic |
| P2-18 | closed | test-src | Legacy array responses restored for `GET .../capture-policies` (`list_policies`, `services/api/app/services/capture_policies.py:123-135`) and `GET .../legal-holds` (`list_active_holds`, `services/api/app/services/legal_holds.py:128-142`); additive `/paginated` sibling routes return keyset `CursorPage` via `list_policies_paginated` (`capture_policies.py:138-151`), `list_active_holds_paginated` (`legal_holds.py:145-158`), and routers forward `ListQuery` (`services/api/app/routers/capture_policies.py:52-66`, `services/api/app/routers/legal_holds.py:33-55`); shared cursor decoder/field helpers in `services/api/app/pagination.py:34-66` map deep JSON recursion and invalid cursors to 400 `VALIDATION_ERROR`; router/service coverage in `services/api/tests/unit/test_privacy_routers.py`, `test_privacy_services.py`, and PostgreSQL keyset/tie-boundary coverage in `services/api/tests/integration/test_privacy_pagination_postgres.py`; contract registry, OpenAPI snapshot, route inventory, and API docs updated | — |
| P2-19 | open | code | ad-hoc SSE envelope | stable envelope |
| P2-20/21 | closed | code | `35` §4.1 | — |
| P2-22 | closed | test-src | merged in #1437 (`97422a63`): API-local login `429 RATE_LIMITED` and per-org authenticated management limits; real-Redis suite wired into `api-integration`; #1435 closed | — |
| P2-23 | closed | artifact | `35` §3.1 | — |
| P2-24 | not in V1 | code | `37:26` | — |
| P2-25 | open/partial | code | Waiver half closed (`35:298`; dated waivers to 2027-03-01; `check-osv-waivers.py` 21-day expiry and OSV waiver floor guard in CI `.github/workflows/ci.yml:171-185`); Dependabot covers 2 of 11 service Dockerfiles (`.github/dependabot.yml:36-39`); post-base weekly image refresh is cache-only/non-publishing (`.github/workflows/image-security-refresh.yml:73-83`) | Remaining Dockerfile coverage; refresh publish/postgres scan policy if in scope |

### 3.4 `GAP-*` — 12 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| GAP-001 | open | code | Idempotency partial: PostgreSQL claim/finalize/replay/conflict/lease handling exists for proxy termination, chat, worker enqueue and memory write, with a conformance suite; retention sweep landed (`infra/migrations/postgres/000076_retention_sweep.up.sql:5-15,49-121`, `services/worker/app/retention.py:59-61`); status-vocabulary checker gates CI, but claims-set owner is unnamed (`35:94,100`) | Claims-set owner; management API idempotency coverage; reconciliation worker; legal-hold-aware retention/replay; JCS parity; broader task/memory lifecycle paths; hosted evidence excluded |
| GAP-002 | open | code | PolicySnapshot slice ships (Auth-issued RS256, proxy enforcement, typed failures); general hard-cap budget exists under GAP-006; context `PrincipalContext` is unsigned/unpropagated (D6 open, `37:95`) | Policy-bound budget/authority, 5-minute async continuation, key-revocation propagation, hosted evidence; each residual separately |
| GAP-003 | alias | code | Aliases `P0-14` for routes, gRPC methods and MCP tools only; `18:9` still records a broader registry residual and event contracts are out of scope on `P0-14` | Registry completeness beyond the three covered surfaces |
| GAP-004 | open | code | `18:10` Partial: p99 ≤20 ms target; 40 ms internal deadline; context 50/100 ms unmeasured; gate is mean-based; no recent passing full-chat p99 | Measurement backlog; no published number (decision 5) |
| GAP-005 | open | code | isolation/deletion not end-to-end | acceptance |
| GAP-006 | open | code | ADR-0101 worker extraction usage export for eligible new `hard_cap` reservations with claim-time fields: durable `usage_export_outbox` + atomic finalize, lease/retry-jitter/8-attempt terminal poison delivery, ClickHouse `usage_fact_events`/`usage_facts_effective` exact query dedupe via FINAL and occurred_at partition pruning, org-deletion/retention coverage; local unit + real PG/ClickHouse integration evidence | legacy rows without claim-time fields and incomplete extraction export remain open; provider-invoice actuals (`actual_cost_cents` null), cross-language canonicalization, broader rollout, hosted/HA evidence, independent review |
| GAP-007 | open | code | typed lifecycle partial | lifecycle |
| GAP-008/010/012 | not in V1 | code | `35` §7 | — |
| GAP-009 | open | code | Default-off read-only MCP operator (`services/mcp-operator`; `18:15`); `BitmapPolicyEvaluator` only; default logging-only audit (`services/mcp-operator/app/audit.py:3-6`) | PolicySnapshot evaluation, descriptor-change re-verification, durable rich-field audit; MCP writes/platform Console/hosted excluded |
| GAP-011 | open | code | Committed C5a PITR report (`engineering/evidence/pitr/pitr-report.json`: targeted same-host restore, `tenant_isolation_post_restore:true` on organizations only, no RPO/RTO) and C5b upgrade/rollback evidence (`engineering/evidence/upgrade-rollback/README.md`: `v0.1.10`→head core slice, no `v0.1.9` start, no RPO/RTO) now exist; relay default-off (`services/relay`, `IBEX_RELAY_ENABLED`) | In-profile relay tenant/agent allowlist, request-auth layer, atomic fence, independent review; decisions 3/4 boundaries (`37:20-21`); no production sink/hosted/HA |

### 3.5 `S*` — 14 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| S01 | closed | test-src | merged `c7dad8d3` (#1396): enqueue claim key separated from bearer; missing/blank/equal refused; old/bearer-signed rejected; tests `services/proxy/internal/extractionenqueue/client_claim_test.go:42-130`, `services/worker/tests/unit/test_enqueue_http.py:147-205`; shared-signer caveat (`36:64`, `37:206`) | — |
| **S02** | **stale — step-up exists** | code | Step-up exists (`services/api/app/routers/organizations.py:72-86`, action `org.delete`); mask excludes `ORG_SETTINGS_WRITE` (`packages/authclient/src/authclient/permissions.py:63-74`) | D-S3 open (`37:94`) on route shape/bearer retention |
| S03 | closed | test-src | #1355 bit-19 proof | — |
| S04 | partial | code | Split/org assertion implemented (`services/auth/internal/grpc/authz.go:29-61,93-129,145-180`; `services/auth/internal/config/config.go:93-104`) | Per-org identity/authority absent |
| S05 | partial | code | Header/403 boundary implemented (`services/context/app/clients/memory.py:7-15,30,170-179`; `services/memory/app/deps.py:116-162`) | Single PAT per org; per-org lookup absent |
| S06/S07 | closed | test-src | `8d951329` moves the Redis password into a mounted `redis.conf` and a stdin healthcheck (`AUTH <value>`) with no `REDISCLI_AUTH` or password argv: `infra/compose/v1-single-node/compose.yml:101-127`, `infra/scripts/gen-v1-secrets.sh:622-656`, and guard/rotation tests `infra/scripts/test-v1-backup-credentials.sh:31-39,216-270,351-408`, `infra/scripts/test-v1-redis-rotation.sh:1-24,146-272`. `22098bdb` holds API `auth_lifecycle_token`/`auth_issue_token` as `SecretStr` read through `secret_or_none` and masks `AuthRPC` repr: `services/api/app/config.py:16-28,59-72,436-445`, `services/api/app/auth/session_refresh.py:57-72`, with tests `services/api/tests/unit/test_config.py:59-175`, `services/api/tests/unit/operator/test_operator_session_rs256_refresh.py:161-164,319-320,453-454,539-540`, `services/api/tests/unit/test_operator_authz_step_up.py:32-33,376-377`, `services/api/tests/unit/test_operator_session_auth.py:54-55,101-102` | — |
| **S08** | **open — limits narrowed** | test-src | `check-tenant-pin.py` + `tenant_pin_rules.py` (#1366); guard and tests exist (`infra/scripts/test_check_tenant_pin.py`) | Documented guard limits at `39:331` and C8f `39:390` |
| S09 | open | code | Embedding cache keys are content-digest, not per-memory (`services/embedder/app/cache/keys.py:28-68`); memory cache keys are per-memory (`services/memory/app/cache/memory_keys.py:47-58`); no per-memory ClickHouse locator producer | Derived-copy locators; cache-semantics owner decision open (`39:370`) |
| S10 | closed | artifact | PR #1260 | — |
| S11 | closed | test-src | `732d13f7` makes `mcp-memory` refuse development on a non-loopback bind (`services/mcp-memory/app/config.py:182-228`, loopback/refusal tests `services/mcp-memory/tests/test_config.py:308-410`, image CMD `services/mcp-memory/Dockerfile:99`, entrypoint `${IBEX_MCP_HOST:?}` guard `services/mcp-memory/docker-entrypoint.sh:5-7`, README `services/mcp-memory/README.md:33-40`). This change closes the `IBEX_ENV` vocabulary to development, staging, or production in both services and rejects unknown values at startup (`services/mcp-memory/app/config.py:20,166-174`; `services/mcp-memory/tests/test_config.py:412-445`) and adds the same bind guard to `mcp-operator` before the enabled check (`services/mcp-operator/app/config.py:24,157-165,173-212`), including default-off refusal, loopback development, staging dependency checks, invalid-env rejection, and startup coverage (`services/mcp-operator/tests/test_config.py:194-333`); the image CMD requires `IBEX_MCP_OPERATOR_HOST` (`services/mcp-operator/Dockerfile:81,114`), and the rule is documented in `services/mcp-operator/README.md:12-23`, `services/mcp-operator/.env.example:3-13`, `site/content/docs/09.mcp/02.operator-gateway.md:7,13,16-18,101-104`, and `engineering/ENVIRONMENT_VARIABLES.md:733,736` | — |
| S12 | closed | code | token permissions | — |
| S13 | closed | artifact | Decision 6 (`46ecfff4`): write-gated forget recorded `00:27`; code `require_memory_write` (`services/memory/app/routers/memories.py:99-100`), no role grants `MEMORY_DELETE` | — |
| S14 | closed | test-src | merged in #1448 (`13da31d8`): service-wide `services/memory/app` raise-site guard and runtime-checked metadata; non-vacuous production scan; ASGI boundary tests preserved; #1443 closed; earlier slices #1439/#1441 | documented guard convention limits (dependency-origin exceptions, ASGI traceback, bounded dynamic aliases) |

### 3.6 `G*`, `R*`, `O*`, `W*`, `D0*`, `D1/D4/D6/D11` — 28 rows

| ID | D | C | Evidence |
|---|---|---|---|
| G01–G03 | closed | artifact | `35` §3.1 |
| R01–R05 | closed except R05 partial | artifact / code | `35` §3.1, §4.2 |
| O01–O03, O05–O08 | closed | code | `35` §4.1 |
| O04 | open → decision 7 | code | Redis is the broker |
| W4.6 | closed | artifact | `35` §4.1 |
| W6.3 | open/partial | code | SLO burn unratified |
| W7.5 | open | artifact | `35:302`: the run at `44348192757` passed all four assertions; no tag-triggered run |
| D01 | closed | artifact | `35` §6.1 |
| D02 | open | code | README does not reach the profile |
| D03 | open → decision 5 | code | 146 unrecorded runs |
| D1 | open | code | no independent reviewer |
| D4/D11 | open → decision 4 | code | recorded, not implemented |
| D6 | open | code | unsigned PrincipalContext |
| W-waves | 38 items | artifact | `35:389` maps `31` §4 once: W0 3, W4 6, W5 5, W6 4, W7 5, W8 6, W9 4, W10 5. Most alias a `P*` row; the mapping lives in `35` §8 and is not re-counted |
| D-E / D-F | historical | artifact | `D-E` renewed `idempotency-operation.v1` to 2027-02-06 (`31:191`); `D-F` confirmed hosted/HA stays out and its claims reword, answered by `P1-51` and ADR-0097 (`31:192`) |

### 3.7 `D-S1…D-S9` — 9 rows

The pass that wrote these implemented nothing itself (`36:6`); later work landed some of them. Each is a disposition, and becomes work when its row in `35` moves.

| ID | Decision | Landed? |
|---|---|---|
| D-S1 | Per-service DSNs and role pinning | landed (capability DSNs, `compose.yml`:291,334,377,586) |
| D-S2 | Worker enqueue org binding | landed (signed claim, `enqueue_http.py`:137-197) |
| D-S3 | Org deletion step-up | landed (`organizations.py`:82-86); decision record open in `37` §2.6 |
| D-S4 | Auth service-token scope split | partial: split landed, per-org authority absent (S04) |
| D-S5 | Erasure fan-out across stores | partial: four stores, derived copies open (S09) |
| D-S6 | Secrets hygiene (argv / plain str) | landed (`8d951329` Redis config-file password; `22098bdb` `SecretStr` auth tokens); S06/S07 closed |
| D-S7 | MCP default environment | landed (`732d13f7` `mcp-memory` guard; this change `mcp-operator` guard and closed `IBEX_ENV` vocabulary in both services); S11 closed |
| D-S8 | Whole-body caps | open (P2-09) |
| D-S9 | Retention windows | partial: three windows, finance period unratified (P2-12) |

### 3.8 `37` decisions, `D-A/B/C/D`, `T1.*` — 22 rows

| ID | D | Note |
|---|---|---|
| Decisions 1–10 | taken 2026-11-15 | `37:18-27`; not re-opened |
| D-A | open | tag-signing key |
| D-B | answered by decision 9 — Helm retired | `37`:26,98; `35`:318 |
| D-C | answered by decision 2 | login + mutations |
| D-D | post-V1 by decision 3 | off-host + signed numbers |
| T1.1–T1.6 | landed or live-proven | `37:187-192`; residuals S01/S04/S05 |
| T1.7 | pending | cross-tenant suite with bypass unavailable |
| T1.8 | landed | P2-22 and S14 both closed (#1437 `97422a63`; #1448 `13da31d8`); #1438 reconciled |

### 3.9 `G0…G11` — 12 gates

| Gate | D | Note |
|---|---|---|
| G0 | accepted 2026-10-10 | contract text + safety semantics only (`00:3`); not a blanket blocker, and runtime seams still need their gate |
| G1–G8 | not exited | ladder order |
| G9 | not exited; `PROPOSED` | egress (`35:324`) |
| G10/G11 | not exited; deferred scope | `35` §7 |

### 3.10 ADR-0097 — six release-evidence bullets

| Bullet | D | C | Evidence / residual |
|---|---|---|---|
| B1 clean start, migration gate, `/ready`, clean down | partial | artifact + code | start record is staging+mock |
| B2 critical journey (chat+context, write, search, Console read) | partial | test-src | `real-clean-browser-journey.spec.ts` + `real-tenant-journey.spec.ts` (#1368/#1357) on the reduced stack cover the Console-read part only — not chat, memory write or search |
| B3 negative transport tests | partial | test-src | TLS negatives landed; ports asserted |
| B4 published, digest-pinned, signed images; bundle smoke on the release commit | partial | code | images are signed; image verification (P1-09) and manifest/tag signing (P1-08) are absent |
| B5 matrix + exclusions verbatim in docs and release note | partial | code | dependency matrix reconciled (P1-04); release-note exclusions still absent |
| B6 `v0.1.9`→1.0 upgrade and rollback rehearsal | partial | artifact + test-src | `engineering/evidence/upgrade-rollback/` records a snapshot-backed application upgrade and rollback rehearsal on an isolated disposable `v0.1.10`→head core slice: schema 76→80, pgBackRest full backup, rollback restore with tombstone/outbox preservation (report, transcript, README). `P1-22` records only a migration rehearsal (`v0.1.9`→head→`v0.1.9`→head) and explicitly exercises neither a released-tag binary nor an application start. Residual: the recorded rehearsal starts at `v0.1.10` because `v0.1.9` predates the `v1-single-node` profile, context/console images and lifecycle/tombstone columns (the `v0.1.9`→head 39→80 migration span remains P1-22); `TEI`, `embedder`, `memory`, `worker`, and `context` were not started on the 14 GB host, so the chat/search paths were not exercised; no post-snapshot external ledger replay (revocation, legal hold, deletion, forget) was modelled; no RPO/RTO claim. Full `v0.1.9`→1.0 full-profile closure is not claimed. |

## 4. Intake: the six December documents

They are **proposals**, not accepted scope. Nothing becomes a V1 requirement by appearing in a downloaded file.

### 4.1 Proposal IDs

| ID | Requirement | Classification |
|---|---|---|
| P-01 | subject_id across memory, sessions, traces, evidence | proposed-pending-decision |
| P-02 | typed lifecycle + revision ledger (GAP-007) | partial |
| P-03 | retrieval-time trust labels, per-source trust | partial |
| P-04 | "newer is not automatically authoritative" rule | partial |
| P-05 | skills/rules scope model | proposed-pending-decision |
| P-06 | JSONL export + importers | proposed-pending-decision |
| P-07 | policies/settings owning contract or visible preview label | partial |
| P-08 | org-wide shared memory | explicit-future-scope |
| P-09 | MCP forget/update tools (writes excluded by ADR-0097) | explicit-future-scope |
| K-01 | response envelope: `as_of`, `sources[]`, one error code, `result_set_id` paging | proposed — absent in code |
| K-02 | pseudonymous subject id, the erasure subject | proposed-pending-decision |
| K-03 | `operator.timeseries.read.v1` | partial — route exists and is live |
| K-04 | content contracts (messages, memory text, directive diff, trace payload) | proposed — absent |
| K-05 | reveal model + per-reveal audit | proposed — absent |
| K-06 | delivery and per-attempt history | partial — aggregate counts only |
| K-07 | stored extractor/dedup/lifecycle/retrieval facts | partial — cannot be backfilled |
| K-08 | `evidence.redaction`, `platform.capacity` | proposed — absent |
| K-09 | query language, facets, global search | proposed-pending-decision |
| K-10 | overview extras | proposed-pending-decision |
| K-11 | list enrichment | proposed-pending-decision |
| K-12 | general hash-chained audit log | partial |
| K-13 | live tail | partial — stream registered, shown offline |
| I-01 | signed images + one-command front door | partial |
| I-02 | `ibexctl` CLI | proposed-pending-decision |
| I-03/I-04 | Python and TypeScript SDKs | proposed — package names unreserved |
| I-05 | proxy completeness (`/v1/models`, embeddings, streaming responses, Anthropic) | partial |
| I-06 | drop-in recipes | proposed |
| I-07 | MCP spec revision + write tools | explicit-future-scope |
| I-08 | MCP client configs + registry listing | proposed |
| I-09/I-10/I-11/I-16 | framework adapters | explicit-future-scope |
| I-12 | OTLP spans + traceparent | partial — memory only |
| I-13 | signed tenant webhooks | explicit-future-scope |
| I-14 | importers/export | explicit-future-scope |
| I-17 | extra providers | explicit-future-scope |
| I-18 | Kubernetes/Helm | explicit-future-scope; ADR-0097 excludes |
| B-01 | standalone isolation/erase conformance package | partial |
| B-02 | published comparison harness | partial |
| B-03 | state-change tests | proposed |
| B-04 | poisoning/sleeper tests | proposed |
| B-05 | deletion certificate incl. derived copies | partial |
| B-06 | full-chat p99 on a named profile | partial — no published number |
| B-07 | write-path cost evidence | partial |
| B-08 | ranking-quality publication | partial — v2 number not published |

### 4.2 The December 2 positioning and launch requirements

| Requirement | Classification |
|---|---|
| Headline: control and prove what memory leaves through a tool call | proposed — no record adopts it |
| Three-minute demo (two users, hostile tool, check off/on, blocked arguments, disclosure ledger, erase receipt, leftover rate) | proposed |
| Five-question rival table with links and dates | proposed; a rival may only be named if run |
| Egress needs its own fail-closed stage type and its own ADR | proposed; ADR-0099 is `Proposed` |
| Licence self-retraction: the owner cannot relicense alone with contributors | owner action; see §6 |
| Timed clean-host first memory | proposed launch usability proof; not scheduled, not a V1 acceptance item |
| Three unassisted outside installs | proposed launch usability proof; human, cannot be automated |
| CI integration example with no proxy+SDK double injection | proposed; no example exists today |
| Claim discipline: do not assert unproven leakage, accuracy or erase | **existing rule**, not a proposal: `00` and `AGENTS.md` already require evidence-bounded claims, and `38` repeats it. This matrix does not make honesty conditional on an owner decision |
| Do not re-specify the ten images, merge services, or add a CLA | proposal |

## 5. Corrections to records that are now stale

None of these rewrites a dated record. They are the current reading, with evidence.

1. **P0-04** (`35:274`): "no test drives login → live page → refresh → logout" is false at this base. The test source asserts that journey (`real-clean-browser-journey.spec.ts`, #1368). `test:e2e:real` has no CI caller, and the spec is excluded from the default Playwright project. Residual: the reduced stack and the development session path.
2. **P2-07** (`35:219`): "no two-tenant browser evidence" is false. The test source asserts two real orgs, own reads, 404 not 403, and no identifier leak (`real-tenant-journey.spec.ts`, #1357). `test:e2e:real` has no CI caller, and the spec is excluded from the default Playwright project. Residual: Supported-profile RS256 and full-store proof. Hosted and HA are excluded by ADR-0097, not a V1 residual.
3. **S02** (`35:228`): "org deletion needs no step-up" is false. `organizations.py:82-86` enforces step-up with action `org.delete`; landed in `3778902a`. The permission-mask note remains true.
4. **S08** (`35:233`): still open, but its stated gap is narrower than the current guard. The guard is function-scoped; what remains is: not path- or order-sensitive, one table-reference shape, cross-file callers invisible, runtime-assembled SQL unresolved, a helper with no in-file caller trusted.
5. **CONFORMANCE §8** (`engineering/console-v2/CONFORMANCE.md:103-111`): still says the session-timeseries chart draws "the proposed series". `services/console/app/lib/session-content.ts:22-25` reads `operator.timeseries.read.v1` live. §8 is stale.
6. **P2-16**: `budget.py:213-215` subtracts tool-schema and formatter overhead exactly once; `assemble.py:373-375` reports a narrower total. The gap is **reporting**, not double counting. Any fix must first define the reported total.
7. **`35:444` vs `37:51` is unresolved and stays that way.** `35` says Stage 2's exit is defined by a signed target; `37:20` removes off-host backup and signed RPO/RTO, and `37:51` requires a committed drill with no signed number. This document does not choose: `38` §5 records the conflict as requiring an owner ruling, and so does this matrix. A **same-host PITR with post-restore isolation** can proceed and be recorded under the existing requirement; `P0-10` cannot close from the targeted scratch report, and no reader should infer that `37` settles the acceptance sentence.
8. **GAP-002 / GAP-006**: remain real. ADR-0101 adds local worker extraction usage export, delivery, and query-dedupe evidence for eligible new `hard_cap` reservations with claim-time fields; legacy rows without claim-time fields and incomplete extraction export remain open, as do provider-invoice actuals, broader rollout, hosted/HA evidence, and independent review.
9. **Dead citations**: `lifecycle_erasure.py` is the package `services/worker/app/tasks/lifecycle_erasure/`; `35:203,217,234` cite the removed file. `route_inventory.json` lives under `services/api/scripts/`.
10. **Counts**: 84 (`37:8`) and 75 (`35:388`) are both historical; use the 201-record enumeration in §3.
11. **S06/S07/S11**: fixed and closed. `8d951329` moves the Redis password to a mounted `redis.conf` with a stdin healthcheck (no `REDISCLI_AUTH` or password argv) and rotation coverage; `22098bdb` holds the API AuthService tokens as `SecretStr` with `secret_or_none` reads and masked `AuthRPC` repr; `732d13f7` refuses a development posture on a non-loopback `mcp-memory` bind, and this change closes the same guard for `mcp-operator` (applied before the enabled check), closes the `IBEX_ENV` vocabulary to development, staging, or production in both MCP services so unknown aliases fail startup instead of bypassing the bind guard, requires the bind host in the image CMD, and updates the README, `.env.example`, site docs, and environment reference. The rows move to `closed | test-src`; decision 10 is now recorded in code.

## 6. Owner and external actions

Not engineering tasks. Listed so they are not lost, with no invented values.

- **Contributor consent** for any licence move; the review retracts the claim that it can be done unilaterally.
- **Licence decision** and one legal hour before the first paying customer.
- **Trademark policy**; registry names unverified — do not announce availability.
- **Pricing and packaging** are hypotheses to test, not published values.
- **Company, tax and immigration** advice; **DPA/ToS/privacy** before any managed customer.
- **People**: second maintainer, independent reviewer, named reviewer for identity/tenant/erase.
- **Public messaging and channels**; no agent gets write access to social, registry or registrar.
- **Customer interviews**; targets are projections.
- **Secret scan and disclosure route**.
- **YC application**.

## 7. Serial chunk queue

One executable chunk at a time, in `37`'s stage order. Parent workstreams carry child checkpoints, because none of them is a single reviewable PR. The row map in §7.1 shows where every accepted remaining row lands.

| # | Chunk | Exit evidence | Depends on |
|---|---|---|---|
| C1 | This matrix (documentation) | merged, docs gates green | — |
| C1b | **Console design-board cleanup**: the 96 tracked design boards under `engineering/console-v2/reference/` were removed in a separate PR, with the nine active references updated and the recovering commit `5c9b827b` recorded; `DESIGN-SPEC.md`, `tokens.css`, `CONFORMANCE.md` and every unique responsive/a11y requirement are retained | no active path points at a removed board; Console visual and contrast tests unchanged and green | C1 |
| C2a | **Non-development Auth-owned session proof**: non-development `IBEX_ENV`, real PostgreSQL capability roles, Auth TLS gRPC, ephemeral RS256, distinct issue/lifecycle credentials, API+BFF+browser; clean login, refresh rotation, replay refused, logout revokes the family, cross-org refusal, auth unavailable fails closed, no cookies/PATs/keys in output or traces | one recorded run, each assertion named; the development characterisation stays | C1 |
| C2b | **Full supported-profile B2 journey**: authenticated chat with context, memory write, memory search, Console read | one recorded run covering all four legs | C2a |
| C3 (parent) | Tenancy spine | C3a, C3c, C3d | — |
| C3a | S01 key split; S06/S07/S11 fix and record per decision 10; S13 write-gated forget; D6 PrincipalContext signing | each row closed by merged change; S13 recorded per decision 6; PrincipalContext signed, or the owner records the accepted alternative | — |
| C3c | T1.8 (P2-22 and S14): both rows closed — P2-22 #1437 (`97422a63`), S14 #1448 (`13da31d8`); #1438 reconciled | both rows closed | — |
| C3d | T1.7 initial tenancy acceptance (stage-1 exit) | the suite is green with `is_service_account` unavailable; a startup assertion that `current_user` is the expected capability role; a test that a GUC-only transaction under `ibex_runtime` fails `42501`; recorded as the stage-1 exit evidence | C3a |
| C4 (parent) | Derived copies and fan-out | C4a–C4b | — |
| C4a | Locator contract: embedding-cache digest semantics and ClickHouse per-memory refs (S09) | locator receipt per store | owner decision on cache semantics |
| C4b | Restore replay showing no resurrection (R05) | recorded replay; a forget with copies absent and receipted across all four stores within a stated deadline | C4a |
| C5 (parent) | Stage-2 recovery, upgrade and lifecycle evidence | C5a–C5e | — |
| C5a | Same-host PITR plus post-restore isolation, committed | delivered `engineering/evidence/pitr/pitr-report.json` at code commit `cc91d959` (targeted scratch restore, target `2026-12-16T23:58:15Z`, replay `2026-12-16T23:58:13.123853Z`, `tenant_isolation_post_restore: true`, no RPO/RTO claim); committed report; the `35:444`/`37:51` conflict stays unresolved and `P0-10` does not close here | — |
| C5b | Snapshot-backed application upgrade and rollback rehearsal (B6) | recorded rehearsal — delivered `engineering/evidence/upgrade-rollback/rehearsal-report.json` + transcript + README from isolated disposable `ibex-c5b-ev3` `v0.1.10` (`0c693bc0`)→`origin/main` head (`99beb69a`) core slice: schema `76:false`→`80:false`, pgBackRest full backup `20261217-020705F` (stanza `ibex-main`, isolated S3 repo), rollback restore `--delta --type=immediate --target-action=promote` plus recreated Redis volume back to `76:false`, memory/outbox digests equal to snapshot, tombstoned row `3df5704b-0ee6-4ccb-9d25-703baeda54b9` preserved and post-snapshot marker absent; all 8 services healthy, PAT login 200 and overview 200 in all three phases. Limits: `v0.1.10`→head only (`v0.1.9` predates profile/context/console and lifecycle columns; 39→80 migration span remains P1-22); TEI/embedder/memory/worker/context not started on 14 GB host (no chat/search/context assembly); snapshot is pgBackRest online full backup after app stop (not stopped-cluster copy); no post-snapshot revocation/legal-hold/delete/forget external replay; no RPO/RTO claim; P0-10 open and `35:444`/`37:51` unresolved; ClickHouse/object-store projections outside profile | C5a |
| C5c | Credential lookup and P1-17 rotation first, then S04 per-org identity and S05 per-org lookup; `failed_tasks` retention evidence or decision (P1-21), object-store purge lifecycle rule (P1-24), keyset-grace runbook or removal (P2-06), typed lifecycle (GAP-007), retention windows ratified (P2-12), D-S9 retention decision | each row closed by its own merged change | C5b; D-S9 owner decision |
| C5d | T1.7 final re-run after per-org authority | the same suite is green after S04/S05 land | C3d, C5c |
| C5e | Full-store isolation matrix | the matrix is recorded, every store covered | C5d |
| C6 (parent) | Release integrity | C6a–C6c | ADR-0097 B1/B4/B5, D-A |
| C6a | Signed tag and signed release manifest (P1-07, P1-08) | tag and manifest verify; signature checked against D-A's key | D-A |
| C6b | Cosign verification, matrix reconciliation, reproducible build, manifest wiring, production-profile start, required checks, claims owner (P1-04, P1-09, P1-10, P1-11, P0-22, P1-25, GAP-001 owner, D02, W7.5) | each row closed by its named evidence; the matrix is reconciled, the build is reproducible, and the bundle result is wired into the manifest | C6a |
| C6c | Stage-3 rows from `37:65`: P1-14 (`mcp-memory` host allow-list), P1-16 (OTLP TLS by scheme), P1-47 (soak record), P2-25 (waivers and Dependabot coverage) | each row closed by merged change — `allowed_hosts` populated and enforced; OTLP TLS honoured by scheme; a recorded soak; every Dockerfile covered or its waiver closed | — |
| C7 (parent) | Console mutations and provisioning | C7a–C7b | decision 2; C2a |
| C7a | Console core mutations (P0-05) | mutation journey with two orgs | C2a |
| C7b | Org provisioning and the two preview surfaces (P1-40, P2-05) | provisioning journey; both preview surfaces resolved | C7a |
| C8 (parent) | Remaining rows with no dedicated child: P2-02 (package pruning), GAP-001's four residuals, GAP-002, GAP-003, GAP-009 | C8a–C8c, C8e and C8f plus one merged change per remaining row (P2-02 included) | — |
| C8a | Remove no-op task skeletons, generate Console schemas from OpenAPI, unify the error envelopes (P2-01, P1-41, P1-42, P2-19) | one merged change per row | — |
| C8b | Whole-body cap, pagination, `packages/mcp_runtime` tests (P2-09, P2-18, mcp_runtime) — package-local tests in `packages/mcp_runtime/tests/test_middleware.py`, `packages/mcp_runtime/tests/test_ratelimit.py`, and `packages/mcp_runtime/tests/test_http_metrics.py`; one-time CI wiring in `infra/scripts/mcp-runtime-test-ci.sh` called from `infra/scripts/mcp-operator-test-ci.sh`; P2-09 remains open | one merged change per row; package tests green | — |
| C8c | Reported token total then heuristic accuracy; GAP-006 settlement, reconciliation and usage export (P2-16, P2-17, GAP-006) | reported total defined and asserted; usage export exists; budget reconciliation balances a settlement run; crash/replay evidence recorded | — |
| C8e | GAP-001's four residuals: management API idempotency coverage, a reconciliation worker, retention/legal-hold policy, broader task/memory lifecycle paths | one merged change per residual, each named | — |
| C8f | S08 guard corrections: the documented limits — order/branch sensitivity, one table-reference shape, cross-file callers, runtime-assembled SQL, the trusted no-caller helper | each limit either closed or recorded as an accepted limit in the guard docstring | — |
| C9 | AST differential and cutover | parity over the tree, parser deleted | — |

Stage prerequisites are not release acceptance: C2a can be developed and proven without closing stage 3, and an unrelated owner decision does not stop C3.

### 7.1 Row → slice map

| Rows | Slice |
|---|---|
| P0-04, P0-21, P2-07 | C2a (the journeys already exist; `C2a` provides prerequisite/partial evidence for the session path; full closure of `P0-21` and `P2-07` is a supported-profile, full-store acceptance checkpoint, not `C2a` alone — see `C2b` and `C5d`) |
| P0-05 | C7a |
| P1-40, P2-05 | C7b |
| P0-06, S08 | C3a, C3c, C3d, C5d, C5e, C8f |
| D6 | C3 (stage-1 entry condition; `37` §2.6) |
| P0-10, P1-22, P1-23 | C5a–C5b |
| P1-17, P1-21, P1-24, P2-06, GAP-007, P2-12, D-S9 | C5c |
| S04, S05 | C5c |
| P0-19 | C6 with a workflow and owner step |
| P0-20, D03 | provenance is a gate, not backlog: a published number must carry a recorded source before it is cited (`37` decision 5); no new benchmark number is published for V1. Slice: `C6b`. |
| P1-26/27/33/38/39, P1-52, GAP-004, W6.3 | measurement backlog; no acceptance gate, no published number |
| P1-07, P1-08, D-A | C6a |
| P0-22, P1-09, P1-25, D02, W7.5, GAP-001 | C6b |
| D1, D4, D11 | C6 |
| P1-04, P1-10, P1-11 | C6 |
| P1-14, P1-16, P1-47, P2-25 | C6c |
| P2-01, P1-41, P1-42, P2-19 | C8a |
| P2-09, P2-18, `packages/mcp_runtime` | C8b |
| P2-16, P2-17, GAP-006 | C8c |
| GAP-001's four residuals | C8e |
| P2-02 | C8 (stage 4 per `37:69`) |
| GAP-002, GAP-003, GAP-009 | C8 with C3 where tenant authority is the subject |
| GAP-005, GAP-011 | C3c, C3d, C5, C5d, C5e |
| S01, S06, S07, S11, S13 | C3a |
| P2-22, S14 | C3c |
| T1.7 | C3d (initial) and C5d (final) |
| S09, S10 (closed), R05 | C4 |
| D-S1…D-S8 | their landed status in §3.7; the open ones sit in C3/C8 |
| W-wave items | mapped in `35` §8; each inherits its row's slice |

## 8. What is not claimed

No ledger status moves. The matrix does not prove isolation, deletion, recovery, session authority or performance: it records what exists and what does not. The 201 records are a count of records, not of work. The count is records, not work; alias and historical rows are marked, and §7.1 is what maps records to executable slices. Downloaded proposals are proposals. The Console is 18 surfaces, 10 core (8 live, 2 preview) and 8 platform previews, unchanged; a design board is not a backend contract, and "Console later" is not a disposition.
