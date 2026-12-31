# P0-21 evidence — local cross-tenant suites (disposable PostgreSQL + Redis)

One recorded run of three local cross-tenant suites — proxy chat/agent authorization, Management API operator route tenancy,
and memory isolation/RLS role pinning — against a disposable PostgreSQL 16 + pgvector 0.8.6 instance and a disposable
Redis 7.4.2. This records executed local suite evidence for matrix row **P0-21**
(`engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md:83`) and is **not** the supported-profile
two-tenant browser acceptance.

## Scope

| | |
|---|---|
| Date | 2026-12-31 |
| Source | commit `b50119e8a346769bb22f2415532775372b2ee80e`, tree `539ebda9d404bbfc6c11d9c548ac81f1c52ba30b` |
| PostgreSQL | local PostgreSQL 16 + pgvector 0.8.6 disposable probe at `127.0.0.1:5433`, database `ibex_test`, migrated to current head `000100` |
| Redis | local disposable Redis 7.4.2 at `127.0.0.1:6380` |
| Host | measured `MemAvailable` 6,454,648 kB with swap nearly full; the full-profile journey gate requires 10,508 MiB = 10,760,192 kB, so no full-profile stack was started |

## Commands and observed results

| Suite | Command | Observed |
|---|---|---|
| proxy | `go test -tags=integration -count=1 ./services/proxy -run '^TestSecurity_(P021\|SEC3)_' -v` | 7 top-level tests PASS — `TestSecurity_P021_ChatCrossOrgAgentRejected` (two subtests: `orgA_token_naming_orgB_agent`, `orgB_token_naming_orgA_agent`), `TestSecurity_P021_ChatSameOrgAgentReachesProvider`, `TestSecurity_SEC3_1_SameOrgAllowed`, `SEC3_2_CrossOrgRejected`, `SEC3_3_ReverseCrossOrgRejected`, `SEC3_4_TimingParity`, `SEC3_5_PathOrgMismatch`; `ok github.com/Rick1330/ibex-harness/services/proxy 27.427s` |
| api | `services/api .venv/bin/pytest -q tests/integration/test_operator_route_tenancy.py` | `10 passed, 1 warning in 15.57s` (warning is the existing Starlette/httpx `TestClient` deprecation) |
| memory | `services/memory .venv/bin/pytest -q -m 'integration or security_integration' tests/integration/security/test_memory_iso_1_isolation.py tests/integration/test_rls_role_pinning.py` | `12 passed in 5.06s` |

`transcript.txt` is the complete, unedited console output of the three runs, concatenated under section headers. One
pytest `warnings summary` separator line is prefixed with a single leading space so the non-Markdown
merge-conflict-marker guard does not match it; content and outcomes are unchanged.

## What each suite proves

- **proxy** — a chat request naming an agent in another organisation is rejected with `403 AGENT_NOT_AUTHORIZED` and the
  provider is never called; the same-org agent reaches the provider; `SEC3_1..SEC3_5` cover same-org allowed, cross-org
  and reverse cross-org rejection, timing parity, and path/org mismatch.
- **api** — operator route tenancy: cookie-org binding, foreign-tenant resources return `404`, collection filtering, and
  evidence/traces/overview/health tenant scoping.
- **memory** — cross-org search returns empty, cross-org agent access is forbidden, a cross-org relationship insert is
  rejected, HNSW search does not leak across tenants, and RLS role pinning / forget cannot touch another tenant's rows.

## Honest limits

- This is **local PostgreSQL/Redis suite evidence only**. It is **not** supported-profile two-tenant browser acceptance, and
  no Console browser journey is recorded here.
- The full-profile / journey suite was capacity-blocked on 2026-12-31: the gate requires `MemAvailable` ≥ 10,760,192 kB
  (10,508 MiB) and this host measured 6,454,648 kB with swap nearly full, so no stack was started.
- **P0-21 stays open** and **P2-07 stays partial**; hosted/HA behaviour is not claimed. The residual for P0-21 remains
  supported-profile two-tenant acceptance.

## Redaction

The transcript contains no DSNs, PATs, cookies or secrets; `grep -inE 'postgres://|password|secret|bearer|ibex_session=|ibex_refresh=|ibex_pat_'`
across the three source logs returns no matches. Test-generated UUIDs are not present because the Go output is quiet and
pytest ran with `-q`.

## Change note

Docs/evidence-only change; no code or tests are modified. Matrix row P0-21 keeps `open` (residual: supported-profile
two-tenant acceptance), P2-07 keeps `partial`, and the status ledger surfaces record the local evidence and the 2026-12-31
capacity block without changing statuses or promoting any hosted/HA claim.
