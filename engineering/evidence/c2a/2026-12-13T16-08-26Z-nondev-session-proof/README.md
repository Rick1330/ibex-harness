# C2a evidence — non-development Auth-owned session proof

One recorded run of `services/console/e2e/real-auth-session.spec.ts` against the **real non-development stack**,
not a stand-in: staging `AuthService` (Go, HTTP + gRPC over TLS), the Python management API (uvicorn with TLS), a
real Redis, the Nuxt Console with its same-origin Nitro BFF, and Playwright's Chromium. TEI, the memory service,
the workers and ClickHouse are skipped, as the profile intends for operator reads.

This record satisfies the exit evidence for matrix row **C2a**
(`engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md:363`): one recorded run, each assertion named.
The development journeys keep their own config and fixtures and are unchanged.

## Run

| | |
|---|---|
| Started (UTC) | 2026-12-13T16:05Z (approximate; the transcript is the record) |
| Command | `cd services/console && ../../node_modules/.bin/playwright test -c e2e/playwright.real-auth.config.ts` |
| Result | **6 passed (2.1m)**, exit 0 |
| Profile | `IBEX_REAL_PROFILE=nondev` (set by `playwright.real-auth.config.ts:41`) |
| Source commit | `55a0b8e6c56d2f7d10558a9075d987ceba23b2f3`, tree `f2ada639a08c97221b1f9b26186658947d3a503f`; the worktree used was verified tree-identical |
| Host | 14 GB RAM, Linux, Podman; the stack ran alongside the session with no swap growth |

## Assertions, as named by the run

| # | Assertion | Time |
|---|---|---|
| S1 | login mints an Auth-owned RS256 session with Secure cookies | 25.3 s |
| S2 | rotation returns a new pair and the new access reads | 4.0 s |
| S3 | replaying a consumed refresh revokes the family; the control survives | 10.7 s |
| S4 | logout revokes the family; the earlier access, rotated access and refresh are refused | 9.4 s |
| S5 | two organisations read their own records and the lifecycle org fence refuses a mismatch | 9.2 s |
| S6 | a frozen AuthService fails closed with `SERVICE_DEGRADED` and recovers | 8.1 s |

`playwright-transcript.txt` is the complete, unedited reporter output.

## What this establishes, and what it does not

**Establishes:** a non-development `IBEX_ENV`; session issuance owned by AuthService over TLS gRPC with an ephemeral
RS256 key; clean login; refresh rotation; replay of a consumed refresh revoking the family while the control
survives; logout revoking the family; two provisioned organisations with a cross-org read refused at the lifecycle
org fence; AuthService unavailability failing closed with `SERVICE_DEGRADED` and recovering; and no cookie, PAT or
key in the output or the trace (tracing and video are off by design, because the login body carries a bootstrap PAT).

**Does not establish:** any memory, chat or Console read against the full profile (that is C2b, #1384, still open and
capacity-blocked); the supported-profile acceptance; `P0-21`, `P2-07`, `P0-22`; or model quality. The stack is
reduced: it is two real provisioned organisations behind real services, not the whole profile.

## Redaction

The transcript contains no PAT, cookie value, key material or DSN; the run logged no request bodies. `grep -ciE
'pat_[a-z0-9]{8,}|bearer [a-z0-9]|ibex_session=|ibex_refresh=|password' playwright-transcript.txt` returns 0.
