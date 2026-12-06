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

Distinct canonical IDs in this matrix: **198**.

| Group | Count | Where defined |
|---|---|---|
| `P0-*` | 22 | `27` §3, `35` |
| `P1-*` | 51 | `27` §4, `35` |
| `P2-*` | 25 | `27` §5, `35` |
| `GAP-*` | 11 | `18` |
| `S*` | 14 | `35` §5 |
| `G*`, `R*`, `O*`, `W*`, `D0*` | 22 | `35` §3–§6 |
| `D1`/`D4`/`D6`/`D11` | 4 | `35` §4.2/§5.2 |
| `D-S1…D-S9` | 9 | `36` |
| `37` decisions 1–10, `D-A`/`D-B`/`D-C`/`D-D` | 14 | `37` §1, §2.6 |
| `T1.1…T1.8` | 8 | `37` §3.8 |
| `G0…G11` | 12 | `17` |
| `ADR0097-B1…B6` | 6 | ADR-0097 Evidence |

`GAP-003` is an alias of `P0-14`, not a separate row, so the GAP group is 11 here against 12 in `18`.

No completion percentage is claimed: several rows are unverifiable without a run, and a percentage over a mixed-evidence population is a false precision.

## 3. Per-row disposition

Legend: **D** = disposition, **C** = evidence class (§1), **Next** = the bounded chunk that changes it, **Dec** = a decision only the owner can take.

### 3.1 `P0-*` — 22 rows

| ID | D | C | Evidence / source | Residual and next | Dec |
|---|---|---|---|---|---|
| P0-01 | closed | artifact | `31:36`, `35` §8 | — | — |
| P0-02 | closed | artifact | `31:37` | — | — |
| P0-03 | closed by exclusion | artifact | `31:38`, `37:26` | Helm retired | — |
| **P0-04** | **stale — journey now exists** | test-src | `services/console/e2e/real-clean-browser-journey.spec.ts` (#1368) | The test source asserts the journey on the reduced stack; nobody re-ran it for this matrix. Production-session proof is chunk C2 | — |
| P0-05 | open | code | no operator mutation route; three session POSTs only | Console core mutations (stage 4) | D-C answered |
| P0-06 | open | code | DSNs on capability logins; two-tenant proof partial | Full-profile isolation | — |
| P0-07 | closed | artifact | `31:42` | — | — |
| P0-08 | closed | artifact | `31:43` | — | — |
| P0-09 | post-V1 | code | `37:20` | Off-host target | D-D |
| P0-10 | open | artifact | `engineering/evidence/pitr/pitr-report.json` (targeted, `rpo_pass:false`) | Untargeted restore, post-restore isolation, per-release drill | §5.7 ruling |
| P0-11 | post-V1 | code | `37:20` | Signed numbers | D-D |
| P0-12 | closed | artifact | `35` §3.1 | — | — |
| P0-13 | closed | artifact | `35` §3.1 | — | — |
| P0-14 | closed | artifact | registry 77 routes / 20 gRPC / 8 MCP | Events out of scope | — |
| P0-15 | closed | artifact | truth pass, `35` §6.1 | — | — |
| P0-16 | closed | artifact | `31:51` | GAP-004 measurement separate | — |
| P0-17 | closed | artifact | ADR-0097 | — | — |
| P0-18 | closed | artifact | `31:54` | — | — |
| P0-19 | open | code | routing built; in-network URL | Human paging destination | owner + workflow |
| P0-20 | open (narrowed) | code | `37:22` provenance only | Provenance block on artifacts | — |
| P0-21 | open | test-src | route and proxy/chat negatives green; the test source asserts a two-tenant browser journey (#1353/#1357); no run is cited here | Full-profile two-tenant acceptance | — |
| P0-22 | open | code | only staging+mock start recorded | Production-profile chat acceptance | — |

### 3.2 `P1-*` — 51 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| P1-01..03 | closed | artifact | `35` §3.1 | — |
| P1-04 | open | code | dependency matrix disagrees across dev/bundle/CI | reconcile matrix |
| P1-05 | not in V1 | code | `35` §7 | — |
| P1-06 | closed | test-src | `35` §4.1 | — |
| P1-07 | open | code | lightweight, unsigned tags | D-A |
| P1-08 | open | code | manifest unsigned | signing + verification |
| P1-09 | open | code | SBOMs exist; no verify | cosign verify |
| P1-10 | open | code | not reproducible | reproducible builds |
| P1-11 | open/partial | code | bundle smoke in CI; manifest `unverified` | wire the bundle result |
| P1-12..13 | closed | test-src | `35` §5.1 | — |
| P1-14 | open | code | `allowed_hosts=[]` | host allow-list |
| P1-15 | closed | artifact | truth pass | — |
| P1-16 | open | code | OTLP scheme ignored | TLS by scheme |
| P1-17 | open | code | no token rotation | rotation runbook |
| P1-18 | closed | artifact | truth pass | — |
| P1-20 | closed | artifact | `35` §8 | — |
| P1-21 | open/partial | code | `failed_tasks` sweep; no RLS | RLS |
| P1-22 | open/partial | code | no released-tag start | rehearsal |
| P1-23 | open/partial | code | full down impossible | migration reversibility |
| P1-24 | open/partial | code | purge exists; no lifecycle rule | bucket rule |
| P1-25 | open/partial | code | gate wired (`memory-benchmark.yml`:944-978, `check-required-ci-gates.sh`:18,68-79); the live `main` rule does not enforce it. The five-of-nine figure belongs to branch protection (`35` §3.2), not this gate | enforce the gate |
| P1-26/27 | post-V1 | code | `37:22` | — |
| P1-28/29 | not in V1 | code | `35` §7 | — |
| P1-30/31 | not in V1 remainder | code | `35` §7 | — |
| P1-32 | not in V1 | code | `35` §7 | — |
| P1-33 | post-V1 | code | `37:22` | — |
| P1-34/35 | closed | artifact | `35` §8 | — |
| P1-36/37 | not in V1 | code | `35` §7 | — |
| P1-38/39 | post-V1 | code | `37:22` | — |
| P1-40 | open | code | no provisioning route | provisioning (stage 4) |
| P1-41 | open | code | duplicated Zod schemas | generate from OpenAPI |
| P1-42 | open | code | memory `{"detail"}` vs `{"error"}` | unify envelope |
| P1-43..45 | closed | artifact | `35` §3.1 | — |
| P1-46 | open → record-only | code | support window unsigned | decision 8 records it |
| P1-47 | open | code | no soak evidence | load evidence |
| P1-48/49 | closed | code | `35` §4.1 | — |
| P1-50 | closed | artifact | truth pass | — |
| P1-51 | closed | artifact | `35` §8 | — |
| P1-52 | open | code | proxy 20 ms is a target; no published p99 | measurement, not a gate |

### 3.3 `P2-*` — 25 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| P2-01 | open | code | no-op task skeletons | remove or implement |
| **P2-02** | **conflict** | code | `37:69`; `35:319` | stage 4 in `37:69`, excluded in `35:319`; `37` wins |
| P2-03/04 | closed | artifact | `35` §3.1 | — |
| P2-05 | open | code | policies/settings preview | stage 4 |
| P2-06 | open | code | `JWT_KEYSET_GRACE_SECONDS` unread | runbook or remove |
| **P2-07** | **stale — evidence exists** | test-src | `real-tenant-journey.spec.ts` (#1357) | full hosted/RS256 journey |
| P2-08 | closed | test-src | `35` §5.1 | — |
| P2-09 | open | code | no whole-body cap | cap |
| P2-10/11 | closed | artifact | `35` §3.1 | — |
| P2-12 | open/partial | code | monthly purge; finance period unratified | finance |
| P2-13..15 | closed | artifact | truth pass | — |
| P2-16 | open | test-src | `budget.py:213-215` subtracts once; `assemble.py:373-375` reports narrower total | reporting gap, not double count (§5.6) |
| P2-17 | open | code | heuristics with buffers | accuracy study |
| P2-18 | open | code | unpaginated | paginate |
| P2-19 | open | code | ad-hoc SSE envelope | stable envelope |
| P2-20/21 | closed | code | `35` §4.1 | — |
| P2-22 | open | code | no login rate limit | limit |
| P2-23 | closed | artifact | `35` §3.1 | — |
| P2-24 | not in V1 | code | `37:26` | — |
| P2-25 | open/partial | code | 2 of 11 Dockerfiles | coverage |

### 3.4 `GAP-*` — 11 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| GAP-001 | open | code | checker exists; no claim owner | owner |
| GAP-002 | open | code | authority/PolicySnapshot/async continuation open | §5.8 |
| GAP-004 | open | code | conflicting ms claims | measurement |
| GAP-005 | open | code | isolation/deletion not end-to-end | acceptance |
| GAP-006 | open | code | `budget_ledger.py:12-15` no usage export | settlement/replay |
| GAP-007 | open | code | typed lifecycle partial | lifecycle |
| GAP-008/010/012 | not in V1 | code | `35` §7 | — |
| GAP-009 | open | code | MCP/operator audit mixed | audit |
| GAP-011 | open | code | recovery evidence incomplete | drill |

### 3.5 `S*` — 14 rows

| ID | D | C | Evidence | Residual |
|---|---|---|---|---|
| S01 | open | code | signed claim; key equals bearer secret | split key |
| **S02** | **stale — step-up exists** | code | `organizations.py:73`, `:82-86`, action `org.delete` | mask unchanged by design |
| S03 | closed | test-src | #1355 bit-19 proof | — |
| S04 | open | code | per-install credentials | per-org identity |
| S05 | open | code | one PAT per org | per-org lookup |
| S06/S07 | open — decision 10 records them as fixed | code | argv / plain-str secrets | `REDISCLI_AUTH` is still in the Redis service environment (`infra/compose/v1-single-node/compose.yml:108-111`); `auth_lifecycle_token` and `auth_issue_token` are still `str \| None` (`services/api/app/config.py:59,67`) |
| **S08** | **open — limits narrowed** | test-src | `check-tenant-pin.py` + `tenant_pin_rules.py` (#1366) | model limits in §5.4 |
| S09 | open | code | embedding cache + no ClickHouse producer | derived-copy locators |
| S10 | closed | artifact | PR #1260 | — |
| S11 | open — decision 10 records them as fixed | code | MCP default env | `services/mcp-memory/app/config.py:58-61` still defaults `env="development"` |
| S12 | closed | code | token permissions | — |
| S13 | open → decision 6 | code | write-gated forget | record-only |
| S14 | open | code | exception reaches ASGI log | redact |

### 3.6 `G*`, `R*`, `O*`, `W*`, `D0*`, `D1/D4/D6/D11` — 26 rows

| ID | D | C | Evidence |
|---|---|---|---|
| G01–G03 | closed | artifact | `35` §3.1 |
| R01–R05 | closed except R05 partial | artifact / code | `35` §3.1, §4.2 |
| O01–O03, O05–O08 | closed | code | `35` §4.1 |
| O04 | open → decision 7 | code | Redis is the broker |
| W4.6 | closed | artifact | `35` §4.1 |
| W6.3 | open/partial | code | SLO burn unratified |
| W7.5 | open | code | `v1-smoke` green on main; no tag-triggered run |
| D01 | closed | artifact | `35` §6.1 |
| D02 | open | code | README does not reach the profile |
| D03 | open → decision 5 | code | 146 unrecorded runs |
| D1 | open | code | no independent reviewer |
| D4/D11 | open → decision 4 | code | recorded, not implemented |
| D6 | open | code | unsigned PrincipalContext |

### 3.7 `D-S1…D-S9` — 9 rows

The decision pass that wrote them implemented nothing itself (`36:6`); subsequent work landed `D-S1` (capability DSNs, `infra/compose/v1-single-node/compose.yml`:291,334,377,586), `D-S2` (worker claim verification, `services/worker/app/enqueue_http.py`:137-197) and `D-S3` (org-delete step-up, `services/api/app/routers/organizations.py`:82-86), while the decision records stay open — `D-S3` still sits open in `37` §2.6. They are dispositions, not work items; each becomes work when its row in `35` moves.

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
| T1.8 | pending | P2-22 + S14 |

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
| B5 matrix + exclusions verbatim in docs and release note | partial | code | matrix drifted (P1-04) |
| B6 `v0.1.9`→1.0 upgrade and rollback rehearsal | partial | test-src | `P1-22` records only a migration rehearsal (`v0.1.9`→head→`v0.1.9`→head) and explicitly exercises neither a released-tag binary nor an application start. Two pieces are missing: a snapshot-backed application upgrade (start the upgraded build on a real snapshot) and the rollback rehearsal (the `P1-22` down leg stops at 39 and deletes the tombstoned row, so it is not a clean rollback of the irreversible family). |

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
| Licence self-retraction: the owner cannot relicense alone with contributors | proposal; see §6 |
| Stop claiming "cannot leak", accuracy, or erase before the probe and derived-item tests | not accepted; owner action |
| Do not re-specify the ten images, merge services, or add a CLA | proposal |

## 5. Corrections to records that are now stale

None of these rewrites a dated record. They are the current reading, with evidence.

1. **P0-04** (`35:274`): "no test drives login → live page → refresh → logout" is false at this base. The test source asserts that journey (`real-clean-browser-journey.spec.ts`, #1368). `test:e2e:real` has no CI caller, and the spec is excluded from the default Playwright project. Residual: the reduced stack and the development session path.
2. **P2-07** (`35:219`): "no two-tenant browser evidence" is false. The test source asserts two real orgs, own reads, 404 not 403, and no identifier leak (`real-tenant-journey.spec.ts`, #1357). `test:e2e:real` has no CI caller, and the spec is excluded from the default Playwright project. Residual: hosted, RS256, full profile.
3. **S02** (`35:228`): "org deletion needs no step-up" is false. `organizations.py:82-86` enforces step-up with action `org.delete`; landed in `3778902a`. The permission-mask note remains true.
4. **S08** (`35:233`): still open, but its stated gap is narrower than the current guard. The guard is function-scoped; what remains is: not path- or order-sensitive, one table-reference shape, cross-file callers invisible, runtime-assembled SQL unresolved, a helper with no in-file caller trusted.
5. **CONFORMANCE §8** (`engineering/console-v2/CONFORMANCE.md:103-111`): still says the session-timeseries chart draws "the proposed series". `services/console/app/lib/session-content.ts:22-25` reads `operator.timeseries.read.v1` live. §8 is stale.
6. **P2-16**: `budget.py:213-215` subtracts tool-schema and formatter overhead exactly once; `assemble.py:373-375` reports a narrower total. The gap is **reporting**, not double counting. Any fix must first define the reported total.
7. **`35:444` vs `37:20`**: `35` says Stage 2's exit is defined by a signed target; `37` removes off-host backup and signed RPO/RTO. `37` supersedes, and `35` was not rewritten. A same-host PITR and post-restore isolation rehearsal can proceed; `P0-10` does not close from the targeted scratch report.
8. **GAP-002 / GAP-006**: remain real. `budget_ledger.py:12-15` states extraction usage is not exported.
9. **Dead citations**: `lifecycle_erasure.py` is the package `services/worker/app/tasks/lifecycle_erasure/`; `35:203,217,234` cite the removed file. `route_inventory.json` lives under `services/api/scripts/`.
10. **Counts**: 84 (`37:8`) and 75 (`35:388`) are both historical; use the 198-ID enumeration in §3.
11. **S06/S07/S11**: decision 10 records S06/S07/S11 as fixed; the code at this base still shows all three gaps (`infra/compose/v1-single-node/compose.yml:108-111`, `services/api/app/config.py:59,67`, `services/mcp-memory/app/config.py:58-61`), so the rows stay open.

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

One chunk at a time, in `37`'s stage order. Each entry states its exit evidence and its dependencies. It is not a schedule.

| # | Chunk | Exit evidence | Depends on |
|---|---|---|---|
| C1 | This matrix (documentation) | merged, docs gates green | — |
| C2 | Non-development Auth-owned session proof (real PG capability roles, Auth TLS gRPC, ephemeral RS256, distinct issue/lifecycle credentials, API+BFF+browser; clean login, rotation, replay, logout revocation, cross-org refusal, fail-closed when auth is unavailable, no secrets in artefacts) and the full ADR-0097 B2 critical journey (authenticated chat with context, memory write, memory search, plus the Console read — not the Console read alone) | one recorded run covering all four B2 legs, each session assertion named | C1; no owner decision |
| C3 | Tenancy-spine residuals: S01 key split, S04 per-org identity, S05 per-org lookup, T1.7 suite with bypass unavailable, T1.8 (P2-22 login rate limit and the S14 exception-log rule); fix and record S06/S07/S11 per decision 10; the residuals are open at this base | cross-tenant suite green with `is_service_account` unavailable; T1.8: both rows closed by merged change; S06/S07/S11: each residual closed with the cited evidence and recorded per decision 10 | not gated by C2 |
| C4 | Derived-copy locators and fan-out: S09 embedding-cache digest semantics, ClickHouse per-memory refs, restore-replay no-resurrection | locator receipt per store, plus a recorded restore replay showing the erased rows do not reappear | owner decision on cache semantics |
| C5 | Committed PITR + post-restore isolation + upgrade/rollback rehearsal (ADR-0097 B6) | committed report, `rpo`/`rto` disposition per §5.7 | depends on nothing new; D-D is answered post-V1 by decision 3 |
| C6 | Release integrity: signed tag and manifest, cosign verify, production-profile start, required checks, claims owner | ADR-0097 B1/B4/B5 | D-A |
| C7 | Console core mutations and provisioning (P0-05, P1-40, P2-05) | mutation journey with two orgs | decision 2; C2 for session authority |
| C8 | Guard maintenance: AST differential and cutover | parity over the whole tree, parser deleted | none; not an acceptance item |

Stage prerequisites are not release acceptance: C2 can be developed and proven without closing stage 3, and an unrelated owner decision does not stop C3.

## 8. What is not claimed

No ledger status moves. The matrix does not prove isolation, deletion, recovery, session authority or performance: it records what exists and what does not. The 198 IDs are a count of records, not of remaining work. Downloaded proposals are proposals. The Console is 18 surfaces, 10 core (8 live, 2 preview) and 8 platform previews, unchanged; a design board is not a backend contract, and "Console later" is not a disposition.
