# C2a evidence — non-development Auth-owned session proof

One recorded run of `services/console/e2e/real-auth-session.spec.ts` against the **real non-development stack**,
not a stand-in: staging `AuthService` (Go, HTTP + gRPC over TLS), the Python management API (uvicorn with TLS), a
real Redis, the Nuxt Console with its same-origin Nitro BFF, and Playwright's Chromium. TEI, the memory service,
the workers and ClickHouse are skipped, as the profile intends for operator reads.

This is the exit evidence for matrix row **C2a**
(`engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md:363`): one recorded run with each assertion
named. It records what the run asserted and, separately, what the launcher guaranteed; the two are not the same
kind of evidence and are labelled as such below.

## Run

| | |
|---|---|
| Command | `cd services/console && ../../node_modules/.bin/playwright test -c e2e/playwright.real-auth.config.ts` |
| Result | **6 passed (2.1m)**, exit 0 |
| Ran at | `32a9e7e91204326aa6a3a24d89b80f96aabfef37`, tree `f2ada639a08c97221b1f9b26186658947d3a503f` |
| Tree anchor | `origin/main` `55a0b8e6c56d2f7d10558a9075d987ceba23b2f3` carries the identical tree (it is the squash merge of `test/c2a-session-proof-record`), verified with `git rev-parse 55a0b8e6^{tree}` |
| Profile | `IBEX_REAL_PROFILE=nondev`, set at `playwright.real-auth.config.ts:38` and again for the web server at `:45` |
| Recorded environment | `"environment": "staging"` in `run-evidence.json` |
| Host | 14 GB RAM, Linux, Podman |

## Assertions, as named by the run

| # | Assertion | Time |
|---|---|---|
| S1 | login mints an Auth-owned RS256 session with Secure cookies | 25.3 s |
| S2 | rotation returns a new pair and the new access reads | 4.0 s |
| S3 | replaying a consumed refresh revokes the family; the control survives | 10.7 s |
| S4 | logout revokes the family; the earlier access, rotated access and refresh are refused | 9.4 s |
| S5 | two organisations read their own records and the lifecycle org fence refuses a mismatch | 9.2 s |
| S6 | a frozen AuthService fails closed with `SERVICE_DEGRADED` and recovers | 8.1 s |

`playwright-transcript.txt` is the complete, unedited reporter output. `run-evidence.json` is the run's own record,
redacted: scenario names and counts, profile, environment, permission mask and org labels, with the organisation
UUIDs removed.

## What the run asserts, and what the launcher guarantees

| Acceptance element | Evidence | Kind |
|---|---|---|
| Non-development `IBEX_ENV` | `playwright.real-auth.config.ts:38`, `:45`; `"environment": "staging"` in `run-evidence.json` | recorded |
| Auth TLS gRPC | S5 dials `https://127.0.0.1:9091` with the CA and `rejectUnauthorized: true` and observes grpc-status 0 and 7; S6's freeze proves the API's gRPC path | asserted |
| Ephemeral RS256 | a fresh key pair per run in a `mkdtemp` state directory (`generateNonDevMaterial`); S1 rejects any non-RS256 header | asserted (S1) / minted per run |
| Real PostgreSQL capability roles | `real-stack.mjs:961` starts Auth as `ibex_auth`; `:964` starts the API as `ibex_runtime` | **enforced at bring-up; no assertion reads `current_user`** |
| Distinct issue/lifecycle credentials | `real-stack-nondev.mjs:573-575` regenerates the lifecycle token until it differs from the issue token | **enforced at bring-up; no assertion compares them** |
| API + BFF + browser | S1 browser form and BFF cookies, S6 BFF `/api/operator/context`, S5 direct API | asserted |
| Clean login | S1 | asserted |
| Refresh rotation | S2 | asserted |
| Replay refused | S3 — `401 INVALID_TOKEN`, family revoked, control still 200 | asserted |
| Logout revokes the family | S4 | asserted |
| Cross-org refusal | S5 — `404 NOT_FOUND`, exact envelope, no foreign identifier, lifecycle fence 0/7 | asserted |
| Auth unavailable fails closed | S6 — `503 SERVICE_DEGRADED`, then recovery | asserted |
| No cookies/PATs/keys in output or traces | tracing and video off; transcript scanned; see below | asserted by inspection |

The two capability rows are the honest limit of this record: the launcher provisions those logins and forces the
tokens apart, and the run passed with that launcher, but no test asserts the database role or compares the two
tokens. A run with a different launcher configuration would produce the same six ticks. Treat those two as
inherited from the launcher, not demonstrated by an assertion.

## What this establishes, and what it does not

**Establishes:** a non-development session proof on the reduced real stack — Auth-owned RS256 issuance with Secure
cookies, clean login, refresh rotation, replay refusal with the control surviving, logout revocation, two-org reads
with the lifecycle fence refusing a mismatch, fail-closed behaviour when Auth is frozen and recovery afterwards —
with the launcher-enforced capability roles and distinct tokens described above.

**Does not establish:** any memory, chat or Console read against the full profile (that is C2b, #1384, still open and
capacity-blocked); the supported-profile acceptance; real PostgreSQL capability-role assertions (see the table);
`P0-21`, `P2-07`, `P0-22`; or model quality. The stack is reduced: two real provisioned organisations behind real
services, not the whole profile.

## Redaction

The transcript contains no PAT, cookie value, key material or DSN; the run logged no request bodies. `grep -ciE
'pat_[a-z0-9]{8,}|bearer [a-z0-9]|ibex_session=|ibex_refresh=|password' playwright-transcript.txt` returns 0.
`run-evidence.json` drops the organisation UUIDs, keeping only the `alpha`/`beta` labels.

The development characterisation stays: this change is evidence only. `services/console/playwright.config.ts`
still ignores `real-auth-session.spec.ts`, and the development journeys keep their own config and fixtures,
unchanged.
