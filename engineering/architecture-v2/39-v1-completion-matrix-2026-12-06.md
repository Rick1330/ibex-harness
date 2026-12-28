# V1 completion matrix — 2026-12-06

**Title:** Every canonical row that gates V1, its disposition at this base, the corrections to records that are now stale, and the intake of the newer proposals — so nothing disappears and no stale count governs sequencing.
**Base:** `main` at `d22330aa` (2026-12-21) for the reconciliation and grouped remaining inventory in §9; the original per-row enumeration was taken at `ad09174e` (2026-12-06), and each row's evidence names the commit its `file:line` resolves at when it differs.
**Status:** Execution view. It promotes no ledger row, closes no gap, and rewrites no dated record. `17` remains the gate ladder, `37` the accepted decisions and stage sequencing, `35` the row identity, `18` the gap register, `31` the W-wave map, `00` the capability-status authority, `36` the tenancy posture, `38` the execution addendum. §9 is the reconciled view at `d22330aa` (2026-12-21), and §9.4 supersedes §7 for remaining sequencing.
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

Legend: **D** = disposition — one of `satisfied`, `partial`, `open`, or `deferred`, with a parenthetical qualifier where the row needs one; **C** = evidence class (§1), **Next** = the bounded chunk that changes it, **Dec** = a decision only the owner can take.

### 3.1 `P0-*` — 22 rows

| ID | D | C | Evidence / source | Residual and next | Dec |
|---|---|---|---|---|---|
| P0-01 | satisfied | artifact | `31:36`, `35` §8 | — | — |
| P0-02 | satisfied | artifact | `31:37` | — | — |
| P0-03 | deferred (closed by exclusion) | artifact | `31:38`, `37:26` | Helm retired | — |
| **P0-04** | **partial** (journey exists; no clean-browser run) | test-src | `services/console/e2e/real-clean-browser-journey.spec.ts` (#1368) asserts the journey on the dev stack; excluded from default Playwright (`services/console/playwright.config.ts:13-19`), no `test:e2e:real` CI caller; C2a `77db1f30` is `real-auth-session.spec.ts` on a reduced nondev stack and explicitly disclaims `P0-21`/`P2-07`/`P0-22` | No clean-browser run cited; development session path and production-session proof remain | — |
| P0-05 | open | code | no operator mutation route; three session POSTs only | Console core mutations (stage 4) | D-C answered |
| P0-06 | open | code | Capability DSNs (`infra/compose/v1-single-node/compose.yml:296,344,387`) and startup assertions (`services/api/app/db.py:38-50`, `services/auth/cmd/auth/login.go:58-84`, `services/proxy/internal/bootstrap/postgres.go:281-306`, `services/memory/app/capability_login.py:31-39`, `services/worker/app/db.py:106-120`) exist; C2a reduced-stack nondev session proof delivered (`77db1f30`); C2b has a historical staging+mock pass (`8acb84d5`, reused images, `image_source_binding: unknown`), a labelled reconstruction recorded as `blocked-capacity` (attribution unverified), and PR `#1383` (not merged) adds a pre-start host-memory gate that records `blocked-capacity` on this host before any stack starts (`engineering/evidence/c2b/20261223T044746Z-6845c2586ebe-KBQDUD/`) | Full-profile two-tenant proof remains | — |
| P0-07 | satisfied | artifact | `31:42` | — | — |
| P0-08 | satisfied | artifact | `31:43` | — | — |
| P0-09 | deferred (post-V1) | code | `37:20` | Off-host target | D-D |
| P0-10 | open | artifact | `engineering/evidence/pitr/pitr-report.json` (targeted, `rpo_pass:false`) | Untargeted restore; C5a `tenant_isolation_post_restore:true` covers organizations only and claims no RPO/RTO; full-store isolation (`C5e`); per-release drill; §5.7 ruling | §5.7 ruling |
| P0-11 | deferred (post-V1) | code | `37:20` | Signed numbers | D-D |
| P0-12 | satisfied | artifact | `35` §3.1 | — | — |
| P0-13 | satisfied | artifact | `35` §3.1 | — | — |
| P0-14 | satisfied | artifact | registry 77 routes / 20 gRPC / 8 MCP | Events out of scope | — |
| P0-15 | satisfied | artifact | truth pass, `35` §6.1 | — | — |
| P0-16 | satisfied | artifact | `31:51` | GAP-004 measurement separate | — |
| P0-17 | satisfied | artifact | ADR-0097 | — | — |
| P0-18 | satisfied | artifact | `31:54` | — | — |
| P0-19 | open | code | Workflow gate wired (`.github/workflows/ci.yml:140`); `37:35,61` reclassifies to in-profile/operator-supplied half | Human paging destination | owner/deployment destination |
| P0-20 | open (narrowed) | code | `37:22` decision 5 (146 unrecorded at that date); current `benchmarks/scripts/check_reproducibility.py`: 5 artifacts, 153 runs, 2 with `provenance.status=recorded` (151 unrecorded); ranking baseline lacks `sha`/`gold_set_hash`/`seed` | Provenance block on artifacts | — |
| P0-21 | open | test-src | Test sources: `services/proxy/proxy_security_chat_cross_tenant_test.go:58-103,108-126`; `services/api/tests/integration/test_operator_route_tenancy.py` (#1192); `services/console/e2e/real-tenant-journey.spec.ts` (#1357). C2a disclaims `P0-21`; C2b has a historical staging+mock pass (`8acb84d5`, reused images, `image_source_binding: unknown`), a labelled reconstruction recorded as `blocked-capacity` (attribution unverified, not a pass), and PR `#1383` (not merged) adds a pre-start host-memory gate that blocks on this host before any stack starts | Supported-profile two-tenant acceptance | — |
| P0-22 | open | code | Only staging+mock start recorded; C2a is staging and disclaims `P0-22`; C2b labelled reconstruction records `blocked-capacity` (attribution unverified) | Production-profile chat acceptance | — |

### 3.2 `P1-*` — 51 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| P1-01..03 | satisfied | artifact | `35` §3.1 | — |
| P1-04 | satisfied | test-src | Canonical ADR-0097 §8 pins agree across dev/test/overlays/bundle/profile/CI/docs: `pgvector/pgvector:0.8.6-pg16@sha256:ccc6e83d…` (`infra/compose/dev/docker-compose.yml`:17, `infra/compose/test/docker-compose.yml`:4, `infra/compose/overlays/host/dev.yml`:3, `infra/compose/overlays/host/test.yml`:3, `infra/compose/bundles/memory-context.yml`:19,44, `.github/workflows/ci.yml`:789, `benchmark.yml`:151, `infra/compose/v1-single-node/postgres/Dockerfile`:14); `redis:7.4.2@sha256:fbdbaea4…` (`infra/compose/dev/docker-compose.yml`:35, `infra/compose/test/docker-compose.yml`:47, `infra/compose/overlays/host/dev.yml`:18, `infra/compose/overlays/host/test.yml`:19, `infra/compose/v1-single-node/compose.yml`:99, `.github/workflows/ci.yml`:1476,1810,1852,2073,2195,2391,2468,2526,2589,2651,2701,3313,3364, `.github/workflows/benchmark.yml`:164); `clickhouse/clickhouse-server:24.8.14.39@sha256:1ffa82ed…` (`infra/compose/dev/docker-compose.yml`:49, `infra/compose/test/docker-compose.yml`:57, `infra/compose/overlays/host/dev.yml`:30, `infra/compose/overlays/host/test.yml`:29, `.github/workflows/ci.yml`:2218,3215). Docs `site/content/docs/12.deployment/01.docker-compose.md`:48-52, ADR amendment `engineering/adr/0097-v1-supported-profile.md`:287-295, and guard `infra/scripts/check-dependency-pins.py` + `infra/scripts/test_check_dependency_pins.py` wired in repo-guards. Retired Helm sentinel (`37` decision 9; ADR-0097 §10) and reference-only TEI (P1-05, outside V1) unchanged and excluded | — |
| P1-05 | deferred (not in V1) | code | `35` §7 | — |
| P1-06 | satisfied | test-src | `35` §4.1 | — |
| P1-07 | open | code | lightweight, unsigned tags | D-A |
| P1-08 | open | code | manifest unsigned | signing + verification |
| P1-09 | partial | code | `infra/scripts/verify-release-images.sh` resolves every release image digest and runs `cosign verify` for the exact `docker-publish.yml@refs/tags/<tag>` identity and `https://token.actions.githubusercontent.com` issuer; `.github/workflows/release-docker.yml` installs cosign in `verify-published-images` before `release-manifest`; `infra/scripts/verify-release-sbom.sh` runs `cosign verify-blob` for the signed source-tree `sbom.spdx.json.sigstore` bundle with exact `release.yml@refs/tags/<tag>` (or documented `release.yml@refs/heads/main` repair) identity via `.github/workflows/release.yml` job `verify-release-sbom`; tests `infra/scripts/test_verify_release_images.sh` and `infra/scripts/test_verify_release_sbom.sh` cover success and fail-closed cases and are wired into `repo-guards` with explicit `python` path-filter triggers; release workflows install cosign `v3.1.7` explicitly through the SHA-pinned installer (above the GHSA-fx35-mq7g-6g98 patch floor `v3.1.3`) | per-image `<service>.sbom.spdx.json` files remain unsigned digest-bound assets and are not claimed as signed; P1-08 manifest signing and P1-07 tag signing remain open |
| P1-10 | open | code | `engineering/quality/base-images.md:418-428` says the reproducibility acceptance test is unmet: two builds of the same commit still differ because the image config carries a `created` timestamp and layer mtimes carry the build clock; build-time `apt-get upgrade` runs in all 11 `services/*/Dockerfile` (`api:61`, `auth:29`, `console:84`, `context:113`, `embedder:65`, `mcp-memory:79`, `mcp-operator:96`, `memory:64`, `proxy:30`, `relay:46`, `worker:61`), after `48bca517` removed it from seven and `bd8cb554`/`f3554c50` re-applied it; weekly image refresh is cache-only/non-publishing (`.github/workflows/image-security-refresh.yml:73-94,155-182`) | reproducible builds; `#1390` open and draft `#1391` (4 files) not merged; owner decision on re-removing the upgrade |
| P1-11 | satisfied | test-src | merged `d7ff50b6` wires the release workflow to fetch and pass bundle smoke results into the release manifest (`.github/workflows/release-docker.yml:115-176,371-404`); `infra/scripts/release-manifest.py:317,355-382` promotes only matching results (pre-existing, not changed in that commit); tests `infra/scripts/test_release_manifest.py:190-215` | — |
| P1-12..13 | satisfied | test-src | `35` §5.1 | — |
| P1-14 | satisfied | test-src | `f9a58e5f` made the Host/Origin lists env-configurable (`services/mcp-memory/app/config.py:98-130` exposes `IBEX_MCP_ALLOWED_HOSTS`/`_CSV` and `IBEX_MCP_ALLOWED_ORIGINS`/`_CSV` with empty fail-closed default); `c41cc09f` added the protected-profile gate `allow_test_hosts=cfg.env == "development"`. At matrix base `ad09174e`, `services/mcp-memory/app/main.py:80-82` forwards parsed lists and `services/mcp-memory/app/server.py:263-287` enables SDK DNS-rebinding protection outside development with the configured lists. Direct tests: `tests/test_transport_security.py` (allowed/unknown/unconfigured/development + missing-Host under configured allow-list), `tests/test_config.py` (parsing + all four env aliases), `tests/test_main_memory.py` (wiring). Empty default stays fail-closed outside development; ADR-0097 selects `v1-single-node` as the one supported profile with MCP memory optional/default-off, and that profile does not launch or configure `mcp-memory`, so no deployment Host is defined there to derive a default from | — |
| P1-15 | satisfied | artifact | truth pass | — |
| P1-16 | satisfied | test-src | `packages/telemetry/env.go:17-130` parses scheme-authoritative OTLP endpoints (`https://` selects TLS; `http://` and schemeless stay cleartext; malformed/unsupported endpoints fail `ConfigFromEnv`); `packages/telemetry/tls.go:32-154` loads standard OTel CA/client certificate variables with trace-specific precedence and fails closed on unreadable, empty, malformed, incomplete, or mismatched inputs (TLS 1.2 minimum); `packages/telemetry/exporter.go:36-55` supplies explicit per-scheme transport credentials so certificate variables cannot upgrade cleartext and `OTEL_EXPORTER_OTLP[_TRACES]_INSECURE` cannot downgrade `https://`. Direct tests: `packages/telemetry/env_test.go:131-176` (endpoint scheme table), `packages/telemetry/tls_internal_test.go:18-82` (clientTLSConfig defaults and CA pool), `packages/telemetry/tls_test.go:224-479` (fail-closed, precedence, and Init file revalidation), `packages/telemetry/exporter_transport_test.go:159-518` (loopback TLS/cleartext, mTLS, wrong-CA, hostname-mismatch, untrusted-client, traces-precedence rejection). Docs aligned: `engineering/ENVIRONMENT_VARIABLES.md`, `engineering/adr/0019-opentelemetry-provider-configuration.md`, `site/content/docs/11.operations/01.observability.md`, `packages/telemetry/README.md`; `infra/scripts/e2e_phase25.sh` passes endpoint schemes through unchanged | — |
| P1-17 | satisfied | artifact | rotation model documented as single-active-value coordinated restart with no overlap window (accepted ADR-0096 `engineering/adr/0096-context-grpc-caller-authentication.md`:106-107); current-facing docs aligned (`engineering/DEPLOYMENT.md` §10.3, `engineering/SECURITY.md` §6.3, `engineering/ARCHITECTURE.md`, `engineering/runbooks/RUNBOOKS.md`) and procedure added in `engineering/runbooks/RUNBOOK-credential-rotation.md` | — |
| P1-18 | satisfied | artifact | truth pass | — |
| P1-20 | satisfied | artifact | `35` §8 | — |
| P1-21 | partial | code | `failed_tasks` retention is grant-based by design: the table has no RLS because `org_id` is nullable. `ibex_app` holds INSERT only (`000021`:29; SELECT revoked in `000022`:2); `ibex_service` holds the column-scoped SELECT/UPDATE/DELETE the retention definers need, and `ibex_worker` holds only EXECUTE (`000076`:10-13,174-184) | The guarantee is grant-based; evidence or a decision is needed before any policy-based claim |
| P1-22 | partial | artifact | C5b `engineering/evidence/upgrade-rollback/README.md:3-12,20-28`: `v0.1.10`→head core-slice start/upgrade/rollback, schema 76→80, pgBackRest snapshot, no RPO/RTO, no `v0.1.9` application start; `v0.1.9` 39→80 migration span remains `TestUpgradeRehearsal_V019ToHead` | `v0.1.9` application start impossible (predates profile); full profile/TEI excluded; no concurrency, ClickHouse or clean irreversible rollback; snapshot is online full backup, not stopped-cluster; `v0.1.9` 39→80 migration span remains P1-22 |
| P1-23 | satisfied | artifact | Structural limits recorded in `site/content/docs/12.deployment/06.upgrade.md`:104-120 and `engineering/evidence/upgrade-rollback/README.md`:340-350; three up→down→up cycles remain (`infra/migrations/postgres/migrate_memory_artifact_refs_integration_test.go`:36-57, `migrate_memory_lifecycle_erasure_state_integration_test.go`:37, `tenancy_provision_integration_test.go`:145): destructive down guards refuse while lifecycle/erasure state, rows or receipts exist (`infra/migrations/postgres/000045_memory_lifecycle.down.sql`:7-16, `000072_memory_artifact_refs.down.sql`:11-12, `000073_erasure_store_receipts.down.sql`:20-21, `000074_memory_lifecycle_erasure_state.down.sql`:13-23, `000078_memory_cache_erasure.down.sql`:22-38, `000080_erasure_receipt_coverage.down.sql`:63-68), and cluster-global role drops are blocked with SQLSTATE `2BP01` while another database in the cluster holds the grants (`migrate_integration_main_test.go`:14-55) | — |
| P1-24 | open (decision-blocked) | code | purge exists (`services/worker/app/tasks/lifecycle_erasure/`); no lifecycle rule | bucket rule — owner policy choices open: object-store expiry window, legal-hold-safe behavior, bucket scope |
| P1-25 | satisfied | executed | `.github/branch-protection-main.json:4-14` declares all nine required contexts including `ci-gate-memory-benchmark`; executed `bash .github/scripts/check-required-ci-gates.sh` at this base exited 0 with `All 9 protected contexts match exactly one workflow job name.` and `All 9 declared contexts are enforced by the live main rule.`; gate workflow `.github/workflows/memory-benchmark.yml:954-988`. The `35` §3.2 and §4 statements that only five of nine were enforced are stale | — |
| P1-26/27 | deferred (post-V1) | code | `37:22` | — |
| P1-28/29 | deferred (not in V1) | code | `35` §7 | — |
| P1-30/31 | deferred (not in V1 remainder) | code | `35` §7 | — |
| P1-32 | deferred (not in V1) | code | `35` §7 | — |
| P1-33 | deferred (post-V1) | code | `37:22` | — |
| P1-34/35 | satisfied | artifact | `35` §8 | — |
| P1-36/37 | deferred (not in V1) | code | `35` §7 | — |
| P1-38/39 | deferred (post-V1) | code | `37:22` | — |
| P1-40 | open | none | No provisioning route exists; the nearest seam is org suspend/delete in `organizations.py` | Provisioning (stage 4) |
| P1-41 | satisfied | test-src | Generated Console operator contracts from OpenAPI merged on `main` at `0c4b0f40acd05a99e303f5736f74db9f402e9491` (PR #1483, issue #1482 closed): `services/console/openapi-ts.config.ts`, `services/console/scripts/check-generated-contracts.sh`, generated `services/console/shared/operator/generated/`, reduced hand-written `services/console/shared/operator/contracts.ts`, and API schema/streaming-media normalization; tests `services/console/tests/check-generated-contracts.test.ts` and `services/console/tests/generated-stream-sdk.test.ts` | — |
| P1-42 | satisfied | test-src | Memory HTTP errors unified on the IBEX envelope with request ids merged on `main` at `581e3755e3121e080bc2b43021fabf26c97caf8f` (PR #1546, issue #1472 closed): `services/memory/app/errors.py`, `services/memory/app/http_validation.py`, `services/memory/app/main.py`, `services/memory/app/middleware/request_id.py`, `services/memory/app/reqid.py`; tests `services/memory/tests/unit/test_error_envelope.py`, `services/memory/tests/unit/test_memory_openapi_contract.py`, `services/memory/tests/unit/test_unhandled_error_envelope.py`, `packages/apierror_py/tests/test_envelope.py` | — |
| P1-43..45 | satisfied | artifact | `35` §3.1 | — |
| P1-46 | open (record-only; owner sign-off) | code | Docs already state no support window (`site/content/docs/12.deployment/06.upgrade.md:113`, `engineering/RELEASING.md:211-217`); decision 8 (`37:25,40`) | Record edits in `06.upgrade.md:125`, `35:93`, `00:40` need owner sign-off per `38:122-125` |
| P1-47 | open | code | no soak evidence | load evidence |
| P1-48/49 | satisfied | code | `35` §4.1 | — |
| P1-50 | satisfied | artifact | truth pass | — |
| P1-51 | satisfied | artifact | `35` §8 | — |
| P1-52 | open | code | proxy 20 ms is a target; no published p99 | measurement, not a gate |

### 3.3 `P2-*` — 25 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| P2-01 | satisfied | test-src | No-op/probe worker registrations (`extraction_noop`, `embedding_noop`, `mcp_audit_noop`, `result_probe`, `noop_sweep`, `always_fail`) and the `maintenance-noop-sweep` beat entry removed; `services/worker/app/task_names.py` keeps the seven real `ibex.worker.*` tasks, `services/worker/app/celery_app.py` keeps their routes and real beat entries, and the pre-existing real `ibex.privacy.apply_capture_redaction` task remains registered; test-only probes live in `services/worker/tests/integration/task_probes.py` with `shared=False` so they never register on production apps; regression coverage in `services/worker/tests/unit/test_celery_app.py`, `test_beat_config.py`, `test_task_time_limits.py` and `services/worker/tests/integration/test_worker_queues.py`, `test_dead_letter_integration.py`, `test_result_backend.py`, `test_beat_schedule.py` | — |
| **P2-02** | **satisfied** | code | Merged on `main` at `76e996fc` (`chore(packages): prune unused shared packages (P2-02)`, 35 files) removed the unused shared Go packages `embedder`, `objectstore`, and `usagequery`; the worker Python `objectstore_client` remains the sole object-store client; follow-up `59fdcaa5` updated the `packages/README.md` revision claim; package inventory at `a54c2657` no longer contains those directories | — |
| P2-03/04 | satisfied | artifact | `35` §3.1 | — |
| P2-05 | open | code | policies/settings preview | stage 4 |
| P2-06 | satisfied | artifact | unread `JWT_KEYSET_GRACE_SECONDS`, `JWT_PUBLIC_KEYS_PEM`, and `JWT_KEY_ID_CURRENT` marked unsupported and removed from the supported JWT table (`engineering/ENVIRONMENT_VARIABLES.md` JWT signing and verification plus API rows); supported model documented as Auth single active signing key with no supported previous-key grace, and API-local multi-PEM acceptance is not a grace mechanism (replace PEM, do not append old keys) in `engineering/runbooks/RUNBOOK-credential-rotation.md`; stale keyset/metric claims corrected (`engineering/TESTING_STRATEGY.md`, `engineering/TROUBLESHOOTING.md`, `engineering/MONITORING.md`, `engineering/runbooks/RUNBOOKS.md`) | — |
| **P2-07** | **partial** (evidence exists; supported-profile proof open) | test-src | `services/console/e2e/real-tenant-journey.spec.ts:25-34` (#1357) asserts two real orgs and a non-leaking 404 but runs development/provisional HMAC and says `P2-07` stays open; C2a disclaims `P2-07`; C2b `blocked-capacity` failed attempt, and PR `#1383` (not merged) adds a pre-start host-memory gate that records a harness-produced `blocked-capacity` record on this host without starting a stack | Supported-profile RS256 and full-store two-tenant browser proof (hosted/HA excluded) |
| P2-08 | satisfied | test-src | `35` §5.1 | — |
| P2-09 | satisfied | test-src | Whole-body request caps merged on `main` at `7b51c8a321a4f6dd54bdc311d7d9c76b2635fe86` (PR #1556, issue #1555 closed): shared ASGI `BodyLimitMiddleware` in `packages/apierror_py/src/apierror_py/body_limit.py` (re-exported by `packages/mcp_runtime`), returning 413 `PAYLOAD_TOO_LARGE` with one `X-Request-ID`; caps per `36` §9: proxy 1 MiB unchanged, Management API 128 KiB default (2 MiB rate-card version route), memory 256 KiB, MCP memory 128 KiB, MCP operator 16 KiB; tests `packages/apierror_py/tests/test_body_limit.py`, `packages/apierror_py/tests/test_body_limit_streaming.py`, `packages/mcp_runtime/tests/test_body_limit.py`, `services/api/tests/unit/test_request_body_limit.py`, `services/memory/tests/unit/test_request_body_limit.py`, `services/mcp-memory/tests/test_body_limit_http.py`, `services/mcp-operator/tests/test_body_limit_http.py` | Field-level residual bounds recorded in `36` §9: API rate-limit `agent_overrides` has no `max_length`; API rate-card `prices[].*_cents` has no digit bound; the MCP SDK protocol envelope (`initialize` metadata/`_meta`) is unbounded here, so the published MCP caps are the supported maximums |
| P2-10/11 | satisfied | artifact | `35` §3.1 | — |
| P2-12 | partial | code | monthly purge; finance period unratified | finance |
| P2-13..15 | satisfied | artifact | truth pass | — |
| P2-16 | satisfied | test-src | Complete reported total and focused tests merged on main at `5d3e5e07`/`b392d313` (PR #1493, issue #1492 closed): complete reported total implemented in `services/context/app/assemble.py:373,380-388` as directive + messages + tool schemas + formatter overhead + packed memory, each once; budget subtraction unchanged (`services/context/app/budget.py:188-216`); response mapping in `services/context/app/server.py:728-751` retains component fields; tests in `services/context/tests/test_assemble.py` (overhead once, budget invariant, no-tools, combined no-tools/empty-memories, fully empty assembly, L2 fallback, near-window large tools) and `tests/test_server.py`; contract wording in `engineering/API_DOCUMENTATION.md`, `packages/proto/proto/ibex/context/v1/context.proto`, `services/context/README.md`; assembly benchmark coverage merged on main at `d8256f645174f425e3e558f09fbf2861c1e4e59f` (PR #1497, issue #1496 closed) in `benchmarks/context/assemble_load.py` records and gates complete `tokens_used` exceeding the returned component sum, with tests in `services/context/tests/test_load_open_loop.py` and `benchmarks/scripts/test_context_assembly_artifact.py`, docs in `benchmarks/context/README.md`, and published benchmark JSON schema/payload unchanged | — |
| P2-17 | partial | test-src | OpenAI-family accuracy study merged on main at `fc2eb16caa8ffe93e9535f4db95761a87d9c0209` (PR #1509): deterministic 14-vector synthetic corpus across ASCII/prose, code/JSON/punctuation, CJK/non-ASCII, emoji, and long/near-window text with exact offline Go tokenizer counts and provenance (`engineering/evidence/p2-17-token-estimate-accuracy/corpus.v1.json`, baseline commit `d906966b397adb01768f3719dc40cbb3d3bac2b7`, canonical corpus sha256 `30cfd4057130df4f838b92778cc8729c9fc829abc701bc00f36eb7dc4dc251dd`); measured worst undercount `o200k_base` 587 tokens vs 2,560 buffer, `cl100k_base` 750 tokens vs 327 buffer on the 16,385-window model, so `cl100k_base` `safety_buffer_fraction` raised 0.02 → 0.05 (819 tokens; `packages/provider/scripts/export_capabilities/catalog.go` and generated `services/context/app/data/model_capabilities.v1.json`) for this committed corpus only; regression tests in `services/context/tests/test_estimate_accuracy.py` (including production `BudgetCalculator` buffer coupling) and Go committed-artifact freshness test; finite-corpus break-even limits documented (10-repeat CJK covered, 11 repeats exceeds `cl100k_base` 0.05; 58-repeat CJK covered, 59 exceeds `o200k_base` 0.02); Claude ground-truth measured bound/owner decision and proxy budget-admission heuristic remain outside this slice | Claude ground-truth measured bound/owner decision; proxy budget-admission heuristic |
| P2-18 | satisfied | test-src | Legacy array responses restored for `GET .../capture-policies` (`list_policies`, `services/api/app/services/capture_policies.py:123-135`) and `GET .../legal-holds` (`list_active_holds`, `services/api/app/services/legal_holds.py:128-142`); additive `/paginated` sibling routes return keyset `CursorPage` via `list_policies_paginated` (`capture_policies.py:138-151`), `list_active_holds_paginated` (`legal_holds.py:145-158`), and routers forward `ListQuery` (`services/api/app/routers/capture_policies.py:52-66`, `services/api/app/routers/legal_holds.py:33-55`); shared cursor decoder/field helpers in `services/api/app/pagination.py:34-66` map deep JSON recursion and invalid cursors to 400 `VALIDATION_ERROR`; router/service coverage in `services/api/tests/unit/test_privacy_routers.py`, `test_privacy_services.py`, and PostgreSQL keyset/tie-boundary coverage in `services/api/tests/integration/test_privacy_pagination_postgres.py`; contract registry, OpenAPI snapshot, route inventory, and API docs updated | — |
| P2-19 | satisfied | test-src | Shared IBEX envelope (`SERVICE_DEGRADED`, `request_id`, `timestamp`, `docs_url`, `X-Request-ID`) with `503` + `X-IBEX-Drain: 1` on draining SSE stream merged on `main` at `de262e06d47cc1bbdc7bf0d4c87a44864124f711` (PR #1477, issue #1476 closed): `services/api/app/routers/operator_events.py:66-75`; inbound/generated request-id and envelope asserts in `services/api/tests/unit/operator/test_operator_sse.py:300-345` | — |
| P2-20/21 | satisfied | code | `35` §4.1 | — |
| P2-22 | satisfied | test-src | merged in #1437 (`97422a63`): API-local login `429 RATE_LIMITED` and per-org authenticated management limits; real-Redis suite wired into `api-integration`; #1435 closed | — |
| P2-23 | satisfied | artifact | `35` §3.1 | — |
| P2-24 | deferred (not in V1) | code | `37:26` | — |
| P2-25 | partial | code | Merged #1530 on `main` at `a54c2657` (`7ed0adcd`, `134ca98b`, `ab16248c`, `a54c2657`): `.github/dependabot.yml` covers all 11 `services/*/Dockerfile` directories, ignores Python `semver-major`/`semver-minor` only for `/services/api` (patch and digest refreshes retained), and all 30 service `FROM` lines carry the ledger tag before the unchanged digest; 30 `docker:S8431` findings are accepted in `engineering/quality/accepted-findings.md`; `infra/scripts/test-ci-actor-guards.sh` passes 21 guards. This PR removes `GHSA-mp7h-j8pr-w35w` after a repo-pinned `osv-scanner` v2.6.0 scan of the 16 explicit lockfiles (not a recursive source scan) reported no issues; `python3 infra/scripts/check-osv-waivers.py` reports `5 waived advisories match the recorded table`, all expiring 2027-03-01; `#1314` (tar) is fixed, not waived (`engineering/DEPENDENCIES.md:415-416`); `#1359` is closed (PR #1450 merged at `ac09f653`); `#1363`/`#1364` become stale after this waiver removal; weekly image refresh is cache-only/non-publishing (`.github/workflows/image-security-refresh.yml:73-94,155-182`) | `#1363`/`#1364` stale-open close; refresh publish/postgres scan policy if in scope |

### 3.4 `GAP-*` — 12 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| GAP-001 | open | code | Idempotency partial: PostgreSQL claim/finalize/replay/conflict/lease handling exists for proxy termination, chat, worker enqueue, memory write, and bounded agent-scoped management API mutations, with a conformance suite; retention sweep landed (`infra/migrations/postgres/000076_retention_sweep.up.sql:5-15,49-121`, `services/worker/app/retention.py:59-61`); legal-hold-aware retention (`000084`), partial retention index (`000085`) with `INVALID` guard (`000086`), read-only hold-aware inspection, dedicated ledger pool, atomic management-API finalize, and shared JCS with the mcp-operator adapter are merged on main (#1570/#1578/#1590); status-vocabulary checker gates CI, but claims-set owner is unnamed (`35:94,100`) | Claims-set owner; reconciliation/expiry worker; management-API claim-lease heartbeat is version-fenced at lease/3 but event-loop-bound (no worker/reaper); ClickHouse partition hold-unaware; broader task/memory lifecycle paths; hosted evidence excluded |
| GAP-002 | open | code | PolicySnapshot slice ships (Auth-issued RS256, proxy enforcement, typed failures); general hard-cap budget exists under GAP-006; PR #1558 merged at `ba392fc0` binds protected-profile context assembly to the forwarded signed snapshot (`AssembleContextRequest.policy_snapshot`, field 14) and verifies it before retrieval, while `PrincipalContext` itself remains unsigned (D6 open, `37:95`) | Policy-bound budget/authority, 5-minute async continuation, key-revocation propagation, hosted evidence; each residual separately |
| GAP-003 | partial (alias with broader residual) | code | Aliases `P0-14` for routes, gRPC methods and MCP tools; `events` surface (schema v3) derived from declared event constants (evidence outbox, revocation, worker task names) with 17 rows and checker tests (merged #1572); branch `feat/v1-rq12-memory-lifecycle-events` merged in #1586 registers the memory-lifecycle outbox event family (7 rows, 24 total) from `services/memory/app/lifecycle.py`; this branch adds the worker privacy task name `ibex.privacy.apply_capture_redaction` from `services/worker/app/task_names.py` (25 total); `18:9` still records a broader registry residual (provider/model and other runtime event families are not yet sources) | Registry completeness beyond the covered surfaces |
| GAP-004 | open | code | `18:10` Partial: p99 ≤20 ms target; 40 ms internal deadline; context 50/100 ms unmeasured; gate is mean-based; no recent passing full-chat p99 | Measurement backlog; no published number (decision 5) |
| GAP-005 | open | code | isolation/deletion not end-to-end; local relay allowlist (`000087`) and post-write fence compensation exist | acceptance; atomic delete-vs-projection, response-bound durable ack, hosted evidence |
| GAP-006 | open | code | `services/worker/app/budget_ledger.py:12-15` states extraction usage is not exported; `services/worker/app/usage_export.py`, `services/worker/app/tasks/usage_export.py`, `infra/migrations/postgres/000081_usage_export_outbox.up.sql` and `infra/migrations/clickhouse/000007_usage_fact_events.up.sql` are absent at `d22330aa` | settlement/replay; `#1000` umbrella open, child `#1518` and draft PR `#1517` (62 files, head `1c74d849`) not merged; ADR-0101 not on `main` |
| GAP-007 | open | code | typed lifecycle partial | lifecycle |
| GAP-008/010/012 | deferred (not in V1) | code | `35` §7 | — |
| GAP-009 | open | code | Default-off read-only MCP operator (`services/mcp-operator`; `18:15`); `BitmapPolicyEvaluator` only; default logging-only audit (`services/mcp-operator/app/audit.py:3-6`) | PolicySnapshot evaluation, descriptor-change re-verification, durable rich-field audit; MCP writes/platform Console/hosted excluded |
| GAP-011 | open | code | Committed C5a PITR report (`engineering/evidence/pitr/pitr-report.json`: targeted same-host restore, `tenant_isolation_post_restore:true` on organizations only, no RPO/RTO) and C5b upgrade/rollback evidence (`engineering/evidence/upgrade-rollback/README.md`: `v0.1.10`→head core slice, no `v0.1.9` start, no RPO/RTO) now exist; relay default-off (`services/relay`, `IBEX_RELAY_ENABLED`) with required tenant/agent allowlist (`000087`, `IBEX_RELAY_ALLOWED_ORG_IDS`/`IBEX_RELAY_ALLOWED_AGENT_IDS`) and bounded post-write fence compensation | In-profile relay request-auth credential/operator surface (owner decision), atomic fence, independent review; decisions 3/4 boundaries (`37:20-21`); no production sink/hosted/HA |

### 3.5 `S*` — 14 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| S01 | satisfied | test-src | merged `c7dad8d3` (#1396): enqueue claim key separated from bearer; missing/blank/equal refused; old/bearer-signed rejected; tests `services/proxy/internal/extractionenqueue/client_claim_test.go:42-130`, `services/worker/tests/unit/test_enqueue_http.py:147-205`; shared-signer caveat (`36:64`, `37:206`) | — |
| **S02** | **partial** (step-up landed; D-S3 decision open) | code | Step-up exists (`services/api/app/routers/organizations.py:72-86`, action `org.delete`); mask excludes `ORG_SETTINGS_WRITE` (`packages/authclient/src/authclient/permissions.py:63-74`) | D-S3 open (`37:94`) on route shape/bearer retention |
| S03 | satisfied | test-src | #1355 bit-19 proof | — |
| S04 | partial | code | Merged #1562 (`152a4075`): per-org, purpose-bound credentials (`infra/migrations/postgres/000082_service_credentials.up.sql:21-36,124-163,186-294`; `services/auth/internal/repository/service_credentials.go:14,33-55`; `services/auth/internal/token/service_credential.go:55-79`); interceptor validates `x-ibex-service-token` by digest, requires `x-ibex-expected-org` on all four service-path methods, and binds purpose/org (`services/auth/internal/grpc/authz.go:34-38,85-106,110-134,139-177,194-230`); API selects `IBEX_API_AUTH_CREDENTIALS` per org with one-org legacy fallback (`services/api/app/config.py:84-94,411-438`; `services/api/app/auth/session_refresh.py:184-201`). Proof branch tests (unmerged): `services/auth/service_credentials_integration_test.go` with its in-test gRPC server wiring (`grpcserver.AuthzUnaryInterceptorWithServiceCredentials`, real service-credential repository/validator), connected as `ibex_auth` on live Postgres and seeded as `ibex_bootstrap`, proves per-org/purpose binding, rotation, inactive org, short-credential guard, a valid PAT still authorizing a management RPC under the service-credential interceptor, and a service token alone refused (`Unauthenticated`) | Residual: bootstrap-managed per-agent `service_token` rows / DB-distributed credentials (#1148); legacy single-token fallback for unmapped pairs; one API process can select any served org credential; no zero-overlap or automatic rotation; best-effort revocation publish window |
| S05 | partial | code | Merged #1562/#1574: context selects exact `(org_id, agent_id)` token from `IBEX_CONTEXT_MEMORY_CREDENTIALS` (`services/context/app/config.py:139-147`; `services/context/app/clients/memory_credentials.py:1-34`; `packages/ibex_credentials/src/ibex_credentials/memory.py:32-48`) and sends it with `X-Ibex-Org-Id` (`services/context/app/clients/memory.py:184-216`) and maps 403 to `MemoryHttpForbidden` (`services/context/app/clients/memory.py:250-254`); memory derives tenant from the token and refuses an org mismatch (`services/memory/app/deps.py:69-85,116-145`), and enforces agent mismatch in search/hot (`services/memory/app/routers/memory_search_support.py:96-102`) and writes (`services/memory/app/routers/memory_write_authz.py:27-35`); worker extraction selects an exact per-agent token (`services/worker/app/extraction/memory_writer.py:69-79,174`; `services/worker/app/config.py:83-84,317`). Proof branch test (unmerged): `services/context/tests/test_memory_credentials_http.py` proves token/header selection over a real loopback HTTP server enforcing token→(org, agent), cross-org 403, rotation refusal (401), and pair miss before HTTP | Residual: an unmapped pair falls back to the legacy single token when configured; one context process can select any served credential; no bootstrap-managed per-agent rows / DB distribution (#1148); no zero-overlap or automatic rotation |
| S06/S07 | satisfied | test-src | `8d951329` moves the Redis password into a mounted `redis.conf` and a stdin healthcheck (`AUTH <value>`) with no `REDISCLI_AUTH` or password argv: `infra/compose/v1-single-node/compose.yml:101-127`, `infra/scripts/gen-v1-secrets.sh:622-656`, and guard/rotation tests `infra/scripts/test-v1-backup-credentials.sh:31-39,216-270,351-408`, `infra/scripts/test-v1-redis-rotation.sh:1-24,146-272`. `22098bdb` holds API `auth_lifecycle_token`/`auth_issue_token` as `SecretStr` read through `secret_or_none` and masks `AuthRPC` repr: `services/api/app/config.py:16-28,59-72,436-445`, `services/api/app/auth/session_refresh.py:57-72`, with tests `services/api/tests/unit/test_config.py:59-175`, `services/api/tests/unit/operator/test_operator_session_rs256_refresh.py:161-164,319-320,453-454,539-540`, `services/api/tests/unit/test_operator_authz_step_up.py:32-33,376-377`, `services/api/tests/unit/test_operator_session_auth.py:54-55,101-102` | — |
| **S08** | **open** (limits narrowed) | test-src | `check-tenant-pin.py` + `tenant_pin_rules.py`, `tenant_pin_consts.py`, `tenant_pin_sql.py`, `tenant_pin_literals.py` (#1366) now share a bounded SQL tokenizer/parser covering qualified tenant table references across `FROM`/`JOIN` comma lists and nested `SELECT`s, DML targets, `USING` sources, `COPY`, `LOCK TABLE`, standalone `TABLE`, and `TRUNCATE` target lists, with `ONLY`/parenthesized/catalog/quoted/case-sensitive schema handling; guard and tests exist (`infra/scripts/test_check_tenant_pin.py`, `tenant_pin_table_tests.py`) | Remaining documented guard limits at `39:331` and C8f `39:390`; S08 guard-limit acceptance remains an owner decision |
| S09 | open | code | Embedding cache keys are content-digest, not per-memory (`services/embedder/app/cache/keys.py:28-68`); memory cache keys are per-memory (`services/memory/app/cache/memory_keys.py:47-58`); no per-memory ClickHouse locator producer | Derived-copy locators; cache-semantics owner decision open (`39:370`) |
| S10 | satisfied | artifact | PR #1260 | — |
| S11 | satisfied | test-src | `732d13f7` makes `mcp-memory` refuse development on a non-loopback bind (`services/mcp-memory/app/config.py:182-228`, loopback/refusal tests `services/mcp-memory/tests/test_config.py:308-410`, image CMD `services/mcp-memory/Dockerfile:99`, entrypoint `${IBEX_MCP_HOST:?}` guard `services/mcp-memory/docker-entrypoint.sh:5-7`, README `services/mcp-memory/README.md:33-40`). This change closes the `IBEX_ENV` vocabulary to development, staging, or production in both services and rejects unknown values at startup (`services/mcp-memory/app/config.py:20,166-174`; `services/mcp-memory/tests/test_config.py:412-445`) and adds the same bind guard to `mcp-operator` before the enabled check (`services/mcp-operator/app/config.py:24,157-165,173-212`), including default-off refusal, loopback development, staging dependency checks, invalid-env rejection, and startup coverage (`services/mcp-operator/tests/test_config.py:194-333`); the image CMD requires `IBEX_MCP_OPERATOR_HOST` (`services/mcp-operator/Dockerfile:81,114`), and the rule is documented in `services/mcp-operator/README.md:12-23`, `services/mcp-operator/.env.example:3-13`, `site/content/docs/09.mcp/02.operator-gateway.md:7,13,16-18,101-104`, and `engineering/ENVIRONMENT_VARIABLES.md:733,736` | — |
| S12 | satisfied | code | token permissions | — |
| S13 | satisfied | artifact | Decision 6 (`46ecfff4`): write-gated forget recorded `00:27`; code `require_memory_write` (`services/memory/app/routers/memories.py:99-100`), no role grants `MEMORY_DELETE` | — |
| S14 | satisfied | test-src | merged in #1448 (`13da31d8`): service-wide `services/memory/app` raise-site guard and runtime-checked metadata; non-vacuous production scan; ASGI boundary tests preserved; #1443 closed; earlier slices #1439/#1441 | documented guard convention limits (dependency-origin exceptions, ASGI traceback, bounded dynamic aliases) |

### 3.6 `G*`, `R*`, `O*`, `W*`, `D0*`, `D1/D4/D6/D11` — 28 rows

| ID | D | C | Evidence |
|---|---|---|---|
| G01–G03 | satisfied | artifact | `35` §3.1 |
| R01–R05 | partial (R01–R04 satisfied; R05 partial) | artifact / code | `35` §3.1, §4.2 |
| O01–O03, O05–O08 | satisfied | code | `35` §4.1 |
| O04 | open (decision 7; record-only) | code | decision 7 (`37:24`) records Redis as the required Celery broker; record edit pending owner sign-off (`38:122-125`) |
| W4.6 | satisfied | artifact | `35` §4.1 |
| W6.3 | partial | code | SLO burn unratified |
| W7.5 | open | artifact | `35:302`: the run at `44348192757` passed all four assertions; no tag-triggered run |
| D01 | satisfied | artifact | `35` §6.1 |
| D02 | satisfied | artifact | `README.md:62-138` quick start reaches `v1-single-node` (`make v1-secrets`, `make v1-up`, `make v1-bootstrap-pat`, `make v1-smoke`); `README.md:161-171` states the Console session and read-only operator data path; `#1270` is a stale-open candidate |
| D03 | open (decision 5; provenance gate) | code | executed `python3 benchmarks/scripts/check_reproducibility.py` at `d22330aa`: `5 artifact(s), 153 run(s), 0 problem(s), 5 warning(s), 151 unrecorded run(s)`; 2 recorded of 153; ranking baseline lacks `sha`/`gold_set_hash`/`seed`; decision 5 (`37:22`) still requires provenance before a number is cited |
| D1 | open | code | no independent reviewer |
| D4/D11 | open (decision 4; record-only) | code | decision 4 (`37:21`) records the post-response best-effort boundary; record-only close pending owner sign-off (`38:122-125`) |
| D6 | open | code | unsigned PrincipalContext; protected-profile context assembly now binds the signed policy-snapshot claims (merged #1558 at `ba392fc0`, ADR-0102 `Proposed`), but signing the principal itself or recording the owner's accepted alternative is still open |
| W-waves | satisfied (mapping recorded; each inherits its mapped row) | artifact | `35:389` maps `31` §4 once: W0 3, W4 6, W5 5, W6 4, W7 5, W8 6, W9 4, W10 5. Most alias a `P*` row; the mapping lives in `35` §8 and is not re-counted |
| D-E / D-F | deferred (historical; recorded, no work) | artifact | `D-E` renewed `idempotency-operation.v1` to 2027-02-06 (`31:191`); `D-F` confirmed hosted/HA stays out and its claims reword, answered by `P1-51` and ADR-0097 (`31:192`) |

### 3.7 `D-S1…D-S9` — 9 rows

The pass that wrote these implemented nothing itself (`36:6`); later work landed some of them. Each is a disposition, and becomes work when its row in `35` moves.

| ID | Decision | Landed? |
|---|---|---|
| D-S1 | Per-service DSNs and role pinning | satisfied (landed — capability DSNs, `compose.yml`:291,334,377,586) |
| D-S2 | Worker enqueue org binding | satisfied (landed — signed claim, `enqueue_http.py`:137-197) |
| D-S3 | Org deletion step-up | partial (landed at `organizations.py`:82-86; decision record open in `37` §2.6) |
| D-S4 | Auth service-token scope split | partial: per-org, purpose-bound credentials landed in #1562 (`services/auth/internal/grpc/authz.go:85-106`; `infra/migrations/postgres/000082_service_credentials.up.sql:21-36,124-163`); proof branch tests (`services/auth/service_credentials_integration_test.go`, in-test gRPC server wiring) cover live `ibex_auth` role binding, rotation, inactive org, short-credential guard, a valid PAT still authorizing a management RPC, and a service token alone refused (`Unauthenticated`). S04 residuals remain (bootstrap-managed/DB-distributed credentials, single-process credential selection, no zero-overlap or automatic rotation) |
| D-S5 | Erasure fan-out across stores | partial: four stores, derived copies open (S09) |
| D-S6 | Secrets hygiene (argv / plain str) | satisfied (landed — `8d951329` Redis config-file password; `22098bdb` `SecretStr` auth tokens); S06/S07 closed |
| D-S7 | MCP default environment | satisfied (landed — `732d13f7` `mcp-memory` guard; `mcp-operator` guard and closed `IBEX_ENV` vocabulary; S11 closed) |
| D-S8 | Whole-body caps | satisfied (landed — #1556 `7b51c8a3`; approved design/basis/residual bounds in `36` §9; issue #1555 closed) |
| D-S9 | Retention windows | partial: three windows, finance period unratified (P2-12) |

### 3.8 `37` decisions, `D-A/B/C/D`, `T1.*` — 22 rows

| ID | D | Note |
|---|---|---|
| Decisions 1–10 | satisfied (taken 2026-11-15) | `37:18-27`; not re-opened |
| D-A | open | tag-signing key |
| D-B | satisfied (answered by decision 9 — Helm retired) | `37`:26,98; `35`:318 |
| D-C | satisfied (answered by decision 2) | login + mutations |
| D-D | deferred (post-V1 by decision 3) | off-host + signed numbers |
| T1.1–T1.6 | satisfied (landed/live-proven; residuals tracked as S04/S05) | `37:187-192`; residuals S01/S04/S05 |
| T1.7 | open (pending) | cross-tenant suite with bypass unavailable; C2b supported-profile two-tenant journey still unrecorded (PR `#1383`, not merged, adds a pre-start host-memory gate; its 2026-12-23 run blocked at 4,787,468 kB available vs 10,760,192 kB required) |
| T1.8 | satisfied (landed) | P2-22 and S14 both closed (#1437 `97422a63`; #1448 `13da31d8`); #1438 reconciled |

### 3.9 `G0…G11` — 12 gates

| Gate | D | Note |
|---|---|---|
| G0 | satisfied (accepted 2026-10-10; contract text and safety semantics only) | contract text + safety semantics only (`00:3`); not a blanket blocker, and runtime seams still need their gate |
| G1–G8 | open (not exited) | ladder order |
| G9 | open (not exited; `PROPOSED`) | egress (`35:324`) |
| G10/G11 | deferred (not exited; deferred scope) | `35` §7 |

### 3.10 ADR-0097 — six release-evidence bullets

| Bullet | D | C | Evidence / residual |
|---|---|---|---|
| B1 clean start, migration gate, `/ready`, clean down | partial | artifact + code | start record is staging+mock |
| B2 critical journey (chat+context, write, search, Console read) | partial | test-src | `real-clean-browser-journey.spec.ts` + `real-tenant-journey.spec.ts` (#1368/#1357) on the reduced stack cover the Console-read part only — not chat, memory write or search. C2b historical `8acb84d5` is staging+mock with reused images (`image_source_binding: unknown`) and predates current `main`; the 2026-12-08 attempt is a labelled reconstruction (`is_evidence_for_legs: false`); PR `#1383` (not merged) adds a pre-start host-memory gate and a harness-produced `blocked-capacity` record on this host; no current-head full-profile B2 pass is recorded |
| B3 negative transport tests | partial | test-src | TLS negatives landed; ports asserted |
| B4 published, digest-pinned, signed images; bundle smoke on the release commit | partial | code | all 10 published images are keyless-signed and now verified at the release tag (P1-09), and the source-tree SBOM bundle is verified; per-image SBOMs remain unsigned; manifest/tag signing (P1-08/P1-07) is absent |
| B5 matrix + exclusions verbatim in docs and release note | partial | code | dependency matrix reconciled (P1-04); the 1.0 exclusion list is verbatim from ADR-0097 §10 in `engineering/DEPLOYMENT.md` and `site/content/docs/12.deployment/05.v1-single-node.md`; `.github/workflows/release.yml` job `append-release-exclusions` runs `infra/scripts/append-release-exclusions.sh` after release-please writes the body for `v1.*` releases only (idempotent marker; `VERSION_RELEASE_TOKEN`), with offline success/idempotence/skip/failure coverage in `infra/scripts/test_append_release_exclusions.sh` wired into `repo-guards`; residual: no published v1 release body has yet been inspected to carry the block |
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
4. **S08** (`35:233`): still open, but its stated gap is narrower than the current guard. The listed table-reference shapes (`FROM ONLY`, quoted schema, `TRUNCATE`, `ibex_billing.*`, comma-separated `FROM` lists, nested `SELECT`s, DML/`USING`/`COPY`/`LOCK TABLE`/standalone `TABLE`, and catalog-qualified names) are now covered by a bounded SQL tokenizer/parser; quoted schema identifiers preserve case, and unquoted Unicode identifiers are tokenized. The guard remains function-scoped; what remains is: not path- or order-sensitive, a pin performed by a helper it does not recognise not credited, cross-file callers invisible, concatenated or call-built SQL and SQL declared in another file unresolved (as are multi-name package const specs), a helper with no in-file caller trusted, named result params and if/for initialiser scoping not modelled, method-value caller edges and struct-tx `.tx` matching incomplete, unqualified table names unresolved, non-standard SQL string escape forms (`U&'...'`, `standard_conforming_strings=off`) unmodelled, some `TABLE` shorthand query contexts (`AS TABLE`, `INSERT INTO t TABLE`, `EXPLAIN ... TABLE`) not recognised, GUC-write statement-position/quoted-identifier/E-string limits and exact SQL-looking log-literal ambiguity, format-verb rejection inside SQL values, and Python's legacy comment/prose-blind file-scope substring rule; table-reference detection scans any SQL-looking string literal (including prose).
5. **CONFORMANCE §8** (`engineering/console-v2/CONFORMANCE.md:103-111`): still says the session-timeseries chart draws "the proposed series". `services/console/app/lib/session-content.ts:22-25` reads `operator.timeseries.read.v1` live. §8 is stale.
6. **P2-16**: `budget.py:213-215` subtracts tool-schema and formatter overhead exactly once; `assemble.py:373-375` reports a narrower total. The gap is **reporting**, not double counting. Any fix must first define the reported total.
7. **`35:444` vs `37:51` is unresolved and stays that way.** `35` says Stage 2's exit is defined by a signed target; `37:20` removes off-host backup and signed RPO/RTO, and `37:51` requires a committed drill with no signed number. This document does not choose: `38` §5 records the conflict as requiring an owner ruling, and so does this matrix. A **same-host PITR with post-restore isolation** can proceed and be recorded under the existing requirement; `P0-10` cannot close from the targeted scratch report, and no reader should infer that `37` settles the acceptance sentence.
8. **GAP-002 / GAP-006**: remain real. `budget_ledger.py:12-15` states extraction usage is not exported.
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

## 7. Serial chunk queue (2026-12-06 plan; current reconciliation in §9)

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
| C8 (parent) | Remaining rows with no dedicated child: P2-02 (package pruning), GAP-001's remaining residuals, GAP-002, GAP-003, GAP-009 | C8a–C8c, C8e and C8f plus one merged change per remaining row (P2-02 included) | — |
| C8a | Remove no-op task skeletons, generate Console schemas from OpenAPI, unify the error envelopes (P2-01, P1-41, P1-42, P2-19) | one merged change per row | — |
| C8b | Whole-body cap, pagination, `packages/mcp_runtime` tests (P2-09, P2-18, mcp_runtime) — package-local tests in `packages/mcp_runtime/tests/test_middleware.py`, `packages/mcp_runtime/tests/test_ratelimit.py`, and `packages/mcp_runtime/tests/test_http_metrics.py`; one-time CI wiring in `infra/scripts/mcp-runtime-test-ci.sh` called from `infra/scripts/mcp-operator-test-ci.sh`; P2-09 merged at `7b51c8a3` (PR #1556) | one merged change per row; package tests green | — |
| C8c | Reported token total then heuristic accuracy; GAP-006 settlement, reconciliation and usage export (P2-16, P2-17, GAP-006) | reported total defined and asserted; usage export exists; budget reconciliation balances a settlement run; crash/replay evidence recorded | — |
| C8e | GAP-001's remaining residuals: a reconciliation/expiry worker and broader task/memory lifecycle paths (management API idempotency, legal-hold-aware retention, and JCS parity merged in #1570/#1578/#1590) | one merged change per residual, each named | — |
| C8f | S08 guard corrections: the remaining documented limits — order/branch sensitivity, unrecognised helper pins, cross-file callers, concatenated or call-built SQL and SQL declared in another file, multi-name const specs, the trusted no-caller helper, named-result and if/for initialiser shadowing gaps, method-value caller edges, struct-tx `.tx` matching, unqualified table names, non-standard SQL string escape forms, some `TABLE` shorthand query contexts, GUC-write statement-position/quoted-identifier/E-string limits, format-verb and exact log-literal ambiguity, Python's legacy substring rule, and prose string-literal false positives (the qualified-tenant table-reference shape limit is closed by the bounded SQL tokenizer/parser; unqualified table names remain a listed unresolved limit) | each limit either closed or recorded as an accepted limit in the guard docstring | — |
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
| GAP-001's remaining residuals | C8e |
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

No ledger status moves. The matrix does not prove isolation, deletion, recovery, session authority or performance: it records what exists and what does not. The 201 records are a count of records, not of work. The count is records, not work; alias and historical rows are marked, and §7.1 plus §9.4 map records to executable slices. Downloaded proposals are proposals. The Console is 18 surfaces, 10 core (8 live, 2 preview) and 8 platform previews, unchanged; a design board is not a backend contract, and "Console later" is not a disposition.

## 9. Reconciliation at `d22330aa` — 2026-12-21

**Base for this section:** `main` at `d22330aaad48be5c5f9c2fced165037f65319925` (2026-12-21). Every base fact below was checked against that commit, the current open-issue set, and open pull requests; commands that were executed are named. Merges after `d22330aa` (through 2026-12-23) are recorded in §9.2–§9.4 with their merge commits and merge dates, and are identified as post-base. Live repository settings (branch protection) and CI state can change without a commit, so their checks are dated.

### 9.1 Four-status disposition and what did not change

The §3 tables now start each disposition with `satisfied`, `partial`, `open`, or `deferred`, keeping the older nuance in parentheses. `satisfied` means the row's own requirement has merged evidence on `main` at the row's stated evidence class (§1); it is not a hosted, production, multi-user, or acceptance claim. `partial` means some evidence exists and a named residual remains. `open` means the row is assigned to a chunk in §9.4. `deferred` means excluded by an accepted decision, post-V1, historical, or a record-only item awaiting owner sign-off.

No ledger status label moves (`00` still states `shipped-local`, `provisional`, `design-intent`, or `deferred` per area), no `GAP-*` row closes, and no dated record is rewritten. The matrix keeps the 201-record enumeration and the §3 identity map. §7 remains the 2026-12-06 queue; §9.4 is the current remaining sequence. The §4 proposals remain proposals, not V1 rows. The §3.9 gates stay as recorded there: G1–G9 remain not exited and close through their stage exits rather than a chunk of their own (G9 egress is still `PROPOSED`; ADR-0099 is proposed), while G10/G11 are deferred.

### 9.2 Reconciliation changes at this base

| Item | Reconciled truth | Exact evidence |
|---|---|---|
| P1-25 required check | `satisfied` — the live `main` rule now enforces all nine declared contexts | `.github/branch-protection-main.json:4-14`; executed `bash .github/scripts/check-required-ci-gates.sh` at `d22330aa` exited 0 with `All 9 declared contexts are enforced by the live main rule.`; gate workflow `.github/workflows/memory-benchmark.yml:954-988`. The `35` §3.2 and §4 statements that only five of nine were enforced are stale. |
| D02 README | `satisfied` — the README reaches the supported profile | `README.md:62-138` quick start runs `make v1-secrets`, `make v1-up`, `make v1-bootstrap-pat`, and `make v1-smoke`; `README.md:161-171` states the Console session and read-only operator data path; `#1270` is a stale-open candidate. |
| D03 and P0-20 benchmark provenance | `open` — 151 unrecorded runs, not 146 | Executed `python3 benchmarks/scripts/check_reproducibility.py` at `d22330aa`: `5 artifact(s), 153 run(s), 0 problem(s), 5 warning(s), 151 unrecorded run(s)`; 2 recorded of 153. Decision 5 still requires provenance before any number is cited. |
| P1-10 reproducible builds and #1390 | `open` — build-time `apt-get upgrade` runs in all 11 service images; the reproducibility verdict is unmet | `engineering/quality/base-images.md:418-428`; all 11 `services/*/Dockerfile` run `apt-get upgrade` (`api:61`, `auth:29`, `console:84`, `context:113`, `embedder:65`, `mcp-memory:79`, `mcp-operator:96`, `memory:64`, `proxy:30`, `relay:46`, `worker:61`); `engineering/architecture-v2/27-v1-readiness-audit.md:101` still says the upgrade was removed; open `#1390` and draft PR `#1391` (4 files, head `931b4baf`) are not merged. |
| P2-25 waivers and Dependabot | `partial` — five dated OSV waivers after this PR removes `GHSA-mp7h-j8pr-w35w`; all 11 service Dockerfiles covered by Dependabot after #1530 (`a54c2657`) | Current tree removes the `vue-i18n` waiver and its table row; `python3 infra/scripts/check-osv-waivers.py` reports `5 waived advisories match the recorded table`, all expiring 2027-03-01; `#1314` (tar) is fixed, not waived (`engineering/DEPENDENCIES.md:415-416`); `#1359` is closed (PR #1450 merged at `ac09f653`); `#1363`/`#1364` become stale after this waiver removal; `.github/workflows/image-security-refresh.yml` remains cache-only and non-publishing. |
| P1-41, P1-42, P2-19 | All three are `satisfied` by merged PRs: P1-41 merged at `0c4b0f40acd05a99e303f5736f74db9f402e9491` on 2026-12-23 (PR #1483, issue #1482 closed); P1-42 merged at `581e3755e3121e080bc2b43021fabf26c97caf8f` on 2026-12-23 (PR #1546, issue #1472 closed); P2-19 merged at `de262e06d47cc1bbdc7bf0d4c87a44864124f711` on 2026-12-23 (PR #1477, issue #1476 closed) | P1-41: generated Console contracts in `services/console/shared/operator/generated/` with `services/console/openapi-ts.config.ts`, `services/console/scripts/check-generated-contracts.sh`, reduced `services/console/shared/operator/contracts.ts`, tests `services/console/tests/check-generated-contracts.test.ts` and `services/console/tests/generated-stream-sdk.test.ts`; P1-42: memory error envelope in `services/memory/app/errors.py`, `http_validation.py`, `main.py`, `middleware/request_id.py`, `reqid.py`, tests `services/memory/tests/unit/test_error_envelope.py`, `test_memory_openapi_contract.py`, `test_unhandled_error_envelope.py`, `packages/apierror_py/tests/test_envelope.py`; P2-19: draining SSE returns the shared IBEX envelope (`services/api/app/routers/operator_events.py:66-75`, tests `services/api/tests/unit/operator/test_operator_sse.py:300-345`). |
| P2-09, D-S8 | Both are `satisfied` by merged PR #1556 at `7b51c8a321a4f6dd54bdc311d7d9c76b2635fe86` on 2026-12-23 (issue #1555 closed) | Shared ASGI `BodyLimitMiddleware` (`packages/apierror_py/src/apierror_py/body_limit.py`, re-exported by `packages/mcp_runtime`) returns 413 `PAYLOAD_TOO_LARGE` with one `X-Request-ID`; caps per `36` §9: proxy 1 MiB unchanged, Management API 128 KiB default (2 MiB rate-card version route), memory 256 KiB, MCP memory 128 KiB, MCP operator 16 KiB; residual field-level bounds (`agent_overrides` no `max_length`, rate-card `*_cents` no digit bound, MCP SDK protocol envelope unbounded here) stay recorded in `36` §9. |
| GAP-006, #1000, and #1518 | `open` — the export slice is draft work only | `services/worker/app/budget_ledger.py:12-15` still states extraction usage is not exported; `services/worker/app/usage_export.py`, `services/worker/app/tasks/usage_export.py`, `infra/migrations/postgres/000081_usage_export_outbox.up.sql`, and `infra/migrations/clickhouse/000007_usage_fact_events.up.sql` are absent at `d22330aa`; child issue `#1518` and draft PR `#1517` (62 files, head `1c74d849`, base `1b9127e6`) are open; `engineering/adr/0101-*.md` is not on `main`. |
| C5a, C5b, and the status ledger | `00` now records the committed same-host PITR and core-slice upgrade/rollback evidence without promoting recovery | `engineering/evidence/pitr/pitr-report.json` (`drill_kind: pitr`, `environment_class: local-podman-scratch`, `rpo_pass: false`, `rto_pass: false`, `tenant_isolation_post_restore: true`) and `engineering/evidence/pitr/README.md:7-13`; `engineering/evidence/upgrade-rollback/README.md:5-13` (`v0.1.10`→head core slice, no `v0.1.9` start, no RPO/RTO); `00` lines 39-40 and the site mirrors are updated; `P0-10` remains open and the §5.7 ruling stays unresolved. |
| Post-enumeration row changes already reflected in §3 | `P2-01`, `P2-16`, `P2-17` (partial), `P2-18`, `P1-14`, `P1-16`, `P1-23`, `P1-41` (merged at `0c4b0f40`), `P1-42` (merged at `581e3755`), `P2-09` (merged at `7b51c8a3`), `D-S8` (satisfied via PR #1556 at `7b51c8a3`), C8b package-test wiring, and `P2-19` (merged at `de262e06`) are reflected in their §3 rows | §3 rows; no additional row becomes `satisfied` here except `P1-25`, `D02`, `P1-41`, `P1-42`, `P2-09`, `D-S8` (satisfied via PR #1556 at `7b51c8a3`), and `P2-19` (merged at `de262e06`). `#1520` merged at `d22330aa` is CI evidence only and closes no canonical row. |

### 9.3 Open-issue reconciliation (28 open issues at `d22330aa`, plus post-base closures)

| Issue | Maps to | Disposition | Current evidence and next action |
|---|---|---|---|
| #762 | schema-doc carry-forward; no V1 row | partial | `engineering/DATABASE_SCHEMA.md:1835` documents `memory_conflict_escalations` and `:801` marks `memory_versions` not-migrated; ADR-0057 still shows TEXT + CHECK while migration `000020` creates the enum; close after the snippet/docs check. |
| #763 | P3 MCP proposal | deferred | Per-tool and per-agent MCP rate limits; not a V1 row. |
| #764 | measurement backlog; RQ8 | open | Live 100K `assemble_load` CI gate; no V1 acceptance row. |
| #765 | P3 benchmark proposal | deferred | Site and bot suite modules for contextAssembly, mcpTool, and extractionThroughput; not a V1 row. |
| #769 | GAP-004 and B-06 measurement backlog; RQ8 | open | Publish and CI-gate the contextAssembly suite; no V1 acceptance gate. |
| #905 | hosted Phase 4 | deferred | Hosted/HA acceptance is excluded by ADR-0097; not V1. |
| #992 | GAP-008 | deferred | Provider capability manifest and Responses adapter; GAP-008 is not in V1 (`35` §7). |
| #1000 | GAP-006; RQ11 | open | Umbrella; child `#1518` and draft PR `#1517`; `services/worker/app/budget_ledger.py:12-15` still has no export; GAP-006 open. |
| #1068 | owner/external action | deferred | `VERSION_RELEASE_TOKEN` secret provisioning cannot be fixed in the repository tree. |
| #1148 | no row; intake candidate for RQ3 (S05 retrieval path) | partial | Merged #1562/#1574: context and worker select exact per-`(org, agent)` memory credentials (`packages/ibex_credentials/src/ibex_credentials/memory.py:32-48`; `services/context/app/clients/memory.py:184-215`; `services/worker/app/extraction/memory_writer.py:69-79,174`), the management API creates agent-bound tokens and refuses inactive agents (`services/api/app/services/tokens.py:98-117`; `services/auth/internal/service/token_subjects.go:82-90`), and archiving/deleting an agent revokes its tokens in the same transaction (`services/api/app/services/agents.py:158-166,528-544,588-590`; archive call path `:627`). Proof branch test (unmerged): `services/context/tests/test_memory_credentials_http.py`. Residual: bootstrap-managed per-agent `service_token` rows / DB-distributed credentials are not implemented; the retrieval lookup is an env map, not a row per agent. |
| #1150 | no row; RQ14 | partial | Items 1, 3, and 6 are satisfied on `main` (`infra/compose/v1-single-node/compose.yml:728`, `.github/workflows/ci.yml:750-793`, `infra/scripts/gen-v1-secrets.sh` preserves the master key); item 4 PR `#1488` merged 2026-12-20; re-audit the remaining items. |
| #1153 | no row; RQ8 | open | Filtered HNSW recall test and ANN contract; `iterative_scan` exists in `services/memory/app/vectorstore/base.py:50-107`; acceptance criteria remain open. |
| #1270 | D02; no row | satisfied | `README.md:62-138` and `:161-171` now lead with the supported profile and describe login plus read-only operator data routes; stale-open candidate to verify and close. |
| #1276 | no row; RQ14 | open | `services/console/package.json:9` still runs `nuxt dev` without a host default; developer UX. |
| #1312 | no row; test reliability | satisfied | Test anchored to the wall clock at `services/memory/tests/unit/test_rank_weights_settings_wiring_unit.py:95-98` (commit `b29a1769`); stale-open candidate. |
| #1314 | P2-25 | satisfied | Tar is fixed by the pnpm override 8.0.5, not waived (`engineering/DEPENDENCIES.md:415-416`); no tar waiver exists in `osv-scanner.toml`; stale-open candidate to close. |
| #1319 | no row; RQ8 | open | `services/memory/app/read/ranking.py:156` says `memory_id`, `:177` sorts `str(item[1])`; doc-only fix. |
| #1346 | RQ14 | open | `services/console/package.json:30` still declares unused `@tanstack/vue-table`; open PR `#1500` (3 files, head `66019cc4`) is not merged. |
| #1359 | P2-25; security gate | closed (PR #1450 merged at `ac09f653`) | OSV findings and `ci-gate-security` tracker; issue `#1359` closed 2026-12-21T23:09:20Z as completed after PR `#1450` (semver lockfile resolution 7.8.6). This PR removes `GHSA-mp7h-j8pr-w35w` from `osv-scanner.toml`, so five waivers remain. |
| #1363 | P2-25 | satisfied after this PR | This PR removes the `vue-i18n` waiver after a repo-pinned `osv-scanner` v2.6.0 scan of the 16 explicit lockfiles (not a recursive source scan) reported no issues; `check-osv-waivers.py` reports five waived advisories; `#1364` is superseded by this removal and should be closed as stale-open. |
| #1384 | RQ2/RQ7; B2; C2b | open | PR `#1383` is open and not merged; its branch merges current main `a6d8337e` and adds a pre-start host-memory gate to the C2b journey; the harness-produced `engineering/evidence/c2b/20261223T044746Z-6845c2586ebe-KBQDUD/run.json` is `outcome: blocked-capacity` (MemAvailable 4,787,468 kB vs required 10,760,192 kB, no stack started); the older `2026-12-08T18-37-24+0300-attempt-tei-oom/run.json` is a labelled reconstruction with `is_evidence_for_legs: false`; the historical `8acb84d5` pass is staging+mock with reused images (`image_source_binding: unknown`); no current-head full-profile B2 pass exists on `main`. |
| #1390 | P1-10; RQ6 | open | `engineering/architecture-v2/27-v1-readiness-audit.md:101` is stale; all 11 service Dockerfiles run `apt-get upgrade`; draft PR `#1391` (4 files, head `931b4baf`) is not merged. |
| #1446 | security signal; RQ14 | open | Five Codacy SRM findings; separate from V1 acceptance; needs current-source disposition. |
| #1472 | P1-42; RQ10 | closed (PR #1546 merged at `581e3755e3121e080bc2b43021fabf26c97caf8f`) | Memory HTTP errors use the shared IBEX envelope with request ids (`services/memory/app/errors.py`, `services/memory/app/http_validation.py`, `services/memory/app/reqid.py`; tests `services/memory/tests/unit/test_error_envelope.py`, `test_memory_openapi_contract.py`, `test_unhandled_error_envelope.py`). |
| #1476 | P2-19; RQ10 | closed (PR #1477 merged at `de262e06d47cc1bbdc7bf0d4c87a44864124f711`) | Draining SSE returns the shared IBEX envelope (`services/api/app/routers/operator_events.py:66-75`; tests `services/api/tests/unit/operator/test_operator_sse.py:300-345`). |
| #1482 | P1-41; RQ9 | closed (PR #1483 merged at `0c4b0f40acd05a99e303f5736f74db9f402e9491`) | Console operator contracts are generated from OpenAPI under `services/console/shared/operator/generated/`; hand-written `services/console/shared/operator/contracts.ts` is reduced; tests `services/console/tests/check-generated-contracts.test.ts`, `services/console/tests/generated-stream-sdk.test.ts`. |
| #1516 | no row; RQ14 | open | Intermittent `TestRedisJTIStore_*ErrorsAfterClose` failure in `services/auth/internal/sessionjwt/jti_store_coverage_test.go`; test reliability. |
| #1518 | GAP-006; RQ11 | open | Draft PR `#1517` (62 files, head `1c74d849`, base `1b9127e6`) is not merged; ADR-0101 is absent from `main`; `budget_ledger.py:12-15` still has no export. |
| #1555 | P2-09; D-S8; RQ10 | closed (PR #1556 merged at `7b51c8a321a4f6dd54bdc311d7d9c76b2635fe86`) | Whole-body request caps shipped via shared ASGI `BodyLimitMiddleware` (`packages/apierror_py/src/apierror_py/body_limit.py`, re-exported by `packages/mcp_runtime`) with 413 `PAYLOAD_TOO_LARGE` and one `X-Request-ID`; caps and residual field-level bounds recorded in `36` §9. |

### 9.4 Grouped remaining-gap inventory and proposed sequence

Order follows `37`'s accepted stage order and dependency order: RQ1–RQ2 cover stage 1 (tenancy spine; no S04 per-org work gates the stage-1 exit); RQ3–RQ5 cover stage 2 (§3.7 per-org authority and lookup, lifecycle/erasure/retention, recovery/upgrade/relay and records); RQ6–RQ8 cover stage 3; RQ9–RQ13 cover stage 4; RQ14 is non-V1 maintenance sequenced after the V1-gating chunks unless the operator pulls one small hygiene PR forward. RQ13 is the stage-4 `P2-02` package-cleanup row and is V1-gating; `37:69` resolves the `35:319` conflict, so it is not maintenance. In-flight PRs are listed for context and are not evidence until merged. Every planned PR is capped below 100 changed files; a chunk that would exceed that is split by service or contract along the boundary named in its row.

| Chunk | Rows and statuses | Shared code or contract | Dependencies and owner decisions | Proposed pull requests and file cap |
|---|---|---|---|---|
| RQ1 | S08 (open), GAP-002 (open), D6 (open) | `packages/policysnapshot`, `services/context` principal, `packages/proto`, proxy/API policy propagation, `infra/scripts/check-tenant-pin.py` guard | Stage 1 per `37:57`; S08's two-tenant proof is RQ2/T1.7. Owner: D6 signed `PrincipalContext` or recorded accepted alternative; GAP-002 authority and async scope; S08 accepted guard-limit decision. No S04/S05 per-org work gates stage 1. Slice (a)'s policy/principal propagation is merged (#1558 at `ba392fc0`), while D6 and the GAP-002 residuals stay open. | Split PRs, each <100: (a) policy/principal propagation across Go/Python surfaces (est. 20–60) — merged at `ba392fc0`; (b) tenant-pin guard limits or documented accepted limits (est. 5–15). |
| RQ2 | P0-06 (open), P0-21 (open), P2-07 (partial), T1.7 (open) | `services/console/e2e`, `infra/scripts` probes and `v1-smoke`, API/proxy/memory cross-tenant suites, supported-profile evidence | Stage-1 exit per `37:50,57`; depends on RQ1 and explicitly does not depend on RQ3 per-org authority/lookup. C2b directory holds a historical staging+mock pass (`8acb84d5`, reused images, `image_source_binding: unknown`), a labelled `blocked-capacity` reconstruction (`is_evidence_for_legs: false`), and a harness-produced `blocked-capacity` record on this host (PR `#1383`, not merged, adds the pre-start host-memory gate); host capacity must hold TEI, memory, and workers. | Split PRs, each <100: clean-browser/RS256/full-store proof on a host clearing the capacity gate, and T1.7 re-run (est. 15–40 each). |
| RQ3 | S04 (partial, D-S4), S05 (partial), `#1148` (partial) | `services/auth` (`authz.go`, `token/service_credential.go`, `repository/service_credentials.go`, `000082`), `services/context` memory client and credential map, `services/memory` token org lookup, worker memory credential lookup, credential rotation lifecycle | Stage 2 per `37` §3.7 (`37:178-179`); merged #1562 (`152a4075`) adds per-org/purpose-bound AuthService credentials (`services/auth/internal/grpc/authz.go:85-106`; `infra/migrations/postgres/000082_service_credentials.up.sql:21-36,124-163`; API selection `services/api/app/auth/session_refresh.py:184-201`) and exact per-org/per-agent context lookup (`services/context/app/clients/memory.py:184-215`); merged #1574 (`0ab618fd`) adds worker per-agent lookup and the shared parser (`packages/ibex_credentials/src/ibex_credentials/memory.py:32-48`; `services/worker/app/extraction/memory_writer.py:69-79,174`). Proof branch tests (unmerged): `services/auth/service_credentials_integration_test.go` (in-test gRPC server wiring, live Postgres `ibex_auth` proof) and `services/context/tests/test_memory_credentials_http.py` (loopback HTTP proof); see ADR-0103 `Verification and residual disposition (2026-12-28)`. Residuals keep the rows partial: no bootstrap-managed per-agent `service_token` rows / DB-distributed credentials; legacy single-token fallback for unmapped pairs; one process can select any served credential; no zero-overlap or automatic rotation; best-effort revocation publish window. | Split PRs, each <100: remaining residual slices (bootstrap-managed/DB-distributed per-agent credentials; zero-overlap and automatic rotation) (est. 10–30); no T1.7/B2 evidence claimed. |
| RQ4 | GAP-007 (open), S09 (open), R05 (partial), P1-21 (partial), P1-24 (open, decision-blocked), P2-12 (partial), S02 (partial, D-S3), D-S5 (partial), D-S9 (partial) | `services/memory/app/lifecycle.py`, worker lifecycle/erasure/retention tasks, embedder cache keys, ClickHouse locators, object-store purge, restore replay harness | Stage 2 per `37:61`; depends on RQ1 and RQ2. Owner: P1-24 bucket expiry, legal-hold behavior, and bucket scope; P2-12 finance period; S09 per-memory cache semantics; P1-21 `failed_tasks` retention policy; S02/D-S3 route shape and bearer retention. | Split PRs, each <100: GAP-007 typed lifecycle/revision ledger (memory, worker, migrations; split by service if >100); S09 locator contract; P1-24 purge rule; R05 restore-replay erasure proof; P2-12, P1-21, D-S9, and S02 records. |
| RQ5 | P0-10 (open), P1-22 (partial), GAP-011 (open), GAP-005 (open), P0-19 (open; `37:61` reclassified), B6 (partial), D4/D11 (open, record-only), O04 (open, record-only) | `infra/scripts` pgBackRest and restore, upgrade rehearsal tests (`TestUpgradeRehearsal_V019ToHead`), `services/relay`, evidence outbox, paging/recovery records | Stage 2 per `37:61`; depends on RQ1 and RQ2, and GAP-005 closes last after RQ4 and RQ5. Owner: §5.7 ruling on `35:444` versus `37:51`; D-D off-host and signed numbers are post-V1; P0-19 paging destination is owner/deployment; record-only sign-off per `38:122-125`; C5a/C5b evidence claims no RPO/RTO. | Split PRs, each <100: P0-10 untargeted restore, full-store isolation, per-release drill; P1-22 `v0.1.9` 39→80 and full-profile rehearsal; GAP-011 relay request-auth credential/operator surface (owner decision), atomic fence, and review (allowlist landed locally in `000087`); GAP-005 end-to-end evidence; P0-19 paging destination; D4/D11/O04 record edits. |
| RQ6 | P1-07 (open), P1-08 (open), P1-09 (partial), P1-10 (open), P2-25 (partial), D-A (open), B4 (partial) | `.github/workflows/release-docker.yml`, `.github/workflows/release.yml`, `infra/scripts/release-manifest.py`, `infra/scripts/verify-release-images.sh`, `infra/scripts/verify-release-sbom.sh`, `osv-scanner.toml`, `.github/dependabot.yml`, `services/*/Dockerfile`, `engineering/quality/base-images.md`, `image-security-refresh.yml` | Stage 3 per `37:65`; depends on the stage-1/2 exit for honest certification. Owner: D-A signing key; P1-10 whether to re-remove the upgrade and the builder timestamp decision; `#1363` waiver policy is stale after this PR's waiver removal. In-flight PR `#1364` is superseded by this waiver removal; draft PR `#1391` (4 files) is not merged. Live: all 11 Dockerfiles run `apt-get upgrade`; five waivers after this PR; `#1359` is closed by PR `#1450` (`ac09f653`); Dependabot covers 11 of 11 service Dockerfiles (#1530); P1-09 verifies the 10 signed release image digests and the signed source-tree SBOM bundle (per-image SBOMs remain unsigned). | Merge `#1391`; then signed tag/manifest (P1-07/P1-08), reproducible build, and waiver/Dependabot coverage; per-image SBOM signing only if required by the acceptance decision; each <100. |
| RQ7 | P0-20 (open), D03 (open), P0-22 (open), P1-46 (open, record-only), W7.5 (open), GAP-001 claims-checker owner (open; idempotency residuals in RQ12), B1 (partial), B2 (partial), B3 (partial), B5 (partial), D1 (open) | benchmark provenance checker, release and smoke workflows, `00`/`35`/upgrade docs, claims vocabulary, supported-profile evidence harness | Stage 3 per `37:65` and the ADR-0097 release-evidence bullets; depends on RQ6. Owner sign-off for record-only edits per `38:122-125`; P0-22 production-profile chat acceptance; GAP-001 claims-set owner per `37:65`; D1 independent reviewer is a process decision; decisions 4, 5, 7, and 8 are already taken. In-flight PR `#1383` (open, not merged) updates the C2b harness and evidence (pre-start capacity gate; no full-profile pass). B5 release-note append code/docs/tests are implemented; a published v1 release body still has to be verified. | PR `#1383` in flight; then provenance gate; W7.5 tag-triggered `v1-smoke`; P0-22 production-profile chat evidence; B1/B2/B3/B5 evidence (B5 next v1 release body); record-only edits and claims-owner decision; each <100. |
| RQ8 | P1-47 (open), P1-52 (open), GAP-004 (open), W6.3 (partial) | `benchmarks/scripts`, k6 and Go benchmark gates, SLO docs, benchmark harness | Stage 3 per `37:65`; measurement is not an acceptance gate and decision 5 publishes no new v2 number. Owner: W6.3 burn ratification. Proposals `#764` and `#769` stay outside V1 unless promoted (RQ14). | Small PRs, each <100: P1-47 soak record; p99 and context measurement artifacts; SLO decision docs. |
| RQ9 | P0-04 (partial), P0-05 (open), P1-40 (open), P1-41 (satisfied; merged at `0c4b0f40`), P2-05 (open) | `services/console` BFF/UI, `services/console/shared/operator/contracts.ts`, `services/api` provisioning and probes, OpenAPI snapshot | Stage 4 per `37:69`; depends on RQ1/RQ2; decision 2 is taken and C2a is delivered. P1-41 merged at `0c4b0f40acd05a99e303f5736f74db9f402e9491` (PR #1483, issue #1482 closed). Owner: P2-05 preview-surface resolution. | P0-05 mutations (split API/BFF/UI), then P1-40 provisioning (split API/console), P0-04 clean-browser journey, and P2-05 previews; each <100. |
| RQ10 | P1-42 (satisfied; merged at `581e3755`), P2-19 (satisfied; merged at `de262e06`), P2-09 (satisfied; merged at `7b51c8a3`), D-S8 (satisfied; landed `7b51c8a3`; design/residual bounds in `36` §9; issue #1555 closed) | `packages/apierror_py`, API/memory error middleware, operator SSE drain route, body-limit middleware | Stage 4 per `37:69`; all four rows merged — P1-42 at `581e3755e3121e080bc2b43021fabf26c97caf8f` (PR #1546, issue #1472 closed), P2-19 at `de262e06d47cc1bbdc7bf0d4c87a44864124f711` (PR #1477, issue #1476 closed), P2-09 and D-S8 at `7b51c8a321a4f6dd54bdc311d7d9c76b2635fe86` (PR #1556, issue #1555 closed). Residual field-level bounds stay recorded in `36` §9. | No remaining RQ10 slice. |
| RQ11 | GAP-006 (open), P2-17 Claude-bound residual (open), P2-17 proxy budget-admission residual (open) | `services/worker/app/budget_ledger.py`, absent `usage_export.py` and `tasks/usage_export.py`, `packages/budgetledger`, proxy `budget_admission.go`, ClickHouse `usage_facts`, `usagequery`, provider tokenizer exports | Stage 4 per `37:69`; in-flight draft PR `#1517` (62 files) and issue `#1518` are not merged; ADR-0101 is not on `main`; GAP-006 remains provisional and open. Owner: provider-invoice actuals scope and independent acceptance; P2-17 Claude ground-truth measured bound; the proxy budget-admission heuristic shares the admission contract. | PR `#1517` in flight (62 files); then settlement, reconciliation, and crash/replay evidence; P2-17 Claude bound; proxy budget heuristic; each <100. |
| RQ12 | GAP-001 idempotency residuals (open; claims checker/owner is RQ7; merged #1570/#1578/#1590 deliver cross-language JCS parity, bounded management-API idempotency, legal-hold-aware retention with `000084`/`000085`/`000086`, read-only hold-aware inspection, dedicated ledger pool, and atomic management-API finalize, leaving the reconciliation/expiry worker, event-loop-bound management-API claim-lease heartbeat (version-fenced lease/3, no worker/reaper; proxy/chat/memory/worker claim paths not heartbeated), hold-unaware ClickHouse partition drop, and broader lifecycle paths), GAP-003 (partial alias), GAP-009 (open) | `packages/ibex_idempotency`, worker reconciliation, `services/mcp-operator`, `packages/mcp_gateway`, contract registry | Stage 4 per `37:69` for GAP-009 and the remaining residuals; depends on RQ1/RQ2 for tenant authority. Owner: GAP-009 PolicySnapshot and durable-audit acceptance; registry event contracts stay out of P0-14. | Split PRs, each <100: reconciliation/expiry worker residual; broader task/memory lifecycle paths; MCP operator PolicySnapshot/descriptor/audit; GAP-003 registry gap. Management-API idempotency, JCS parity, and legal-hold retention are merged on main via #1570/#1578/#1590. |
| RQ13 | P2-02 (satisfied; merged at `76e996fc`, docs at `59fdcaa5`) | Dead shared packages (`worker` Python `objectstore_client` remains the sole object-store client) | Stage 4 V1-gating row per `37:69`; it has a V1 gate dependency and is not maintenance. No new owner decision is needed because `37` wins the conflict. | No remaining slice. |
| RQ14 | Open issues `#1150`, `#1276`, `#1346/#1500`, `#1446`, `#1516`; stale/satisfied candidates `#762`, `#1270`, `#1312`, `#1314`; deferred/owner/proposal `#763`, `#764`, `#765`, `#769`, `#905`, `#992`, `#1068` | Console dev config, auth test flakiness, console dependency, security signal docs, schema docs, proposal harnesses | Non-V1 maintenance; these are not canonical V1 rows and no V1 gate depends on this chunk. `#905` and `#992` are deferred by ADR-0097 and `35` §7; `#1068` needs an owner secret; `#763` and `#765` are P3 proposals; `#764` and `#769` are measurement proposals. | Small PRs, each <100: PR `#1500` in flight (3 files); `#1276`; `#1516`; `#1446`; `#1150` remaining; stale-issue close/re-audit. |

**Deferred inventory (no chunk work):** `P0-03`, `P0-09`, `P0-11`, `P1-05`, `P1-26/27`, `P1-28/29`, `P1-30/31`, `P1-32`, `P1-33`, `P1-36/37`, `P1-38/39`, `P2-24`, `GAP-008/010/012`, `D-D`, `G10/G11`, and historical `D-E`/`D-F`. Deferred does not mean deleted: each retains its §3 citation. The §4 proposals remain outside V1.

**Satisfied rows** remain in §3 with the evidence cited there; no chunk reopens a satisfied row. Nothing in §9 promotes a capability status, closes a `GAP-*` row, claims an in-flight pull request's effect, or treats a blocked-capacity attempt as evidence. Open PR numbers are context only and become evidence after merge and a fresh check on the merged head.
