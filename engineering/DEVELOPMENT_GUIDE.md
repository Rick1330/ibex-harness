# IBEX Harness — Development Guide

> **Architecture v2 notice (2026-10-03):** The canonical target architecture, status vocabulary, authority matrix, contract registry, failure semantics, memory lifecycle, evidence model, and implementation gates live in [`engineering/architecture-v2/README.md`](architecture-v2/README.md). This document remains useful for its detailed subject matter, but any conflicting topology, status, SLO, fallback, or production-readiness claim is superseded by architecture-v2 until reconciled through an ADR.

## 1) Purpose

This document defines **how we build IBEX Harness** so that:

- The codebase stays coherent across many services and languages
- AI-assisted development remains reliable (no drift, no hallucinated APIs, no framework violations)
- Quality is enforced automatically (lint/typecheck/tests/security) and culturally (review standards)
- Work can be executed in parallel without integration chaos

If there is any conflict between this guide and actual CI rules, **CI wins**. Update this document to match reality.

---

## 2) Operating Principles (Non‑Negotiables)

### 2.1 “Production-quality by default”

- No placeholder logic in core paths (auth, proxy, tenant isolation, storage)
- All new behavior ships with tests
- All interfaces are explicit and versioned
- All services are observable (metrics/logs/traces)

### 2.2 Defense-in-depth multi‑tenancy

Even with PostgreSQL RLS enabled:

- Every query still includes `org_id` filtering (defense in depth)
- Every Redis key is namespaced with `org_id` (or explicitly global if safe)
- Every ClickHouse query must include `org_id` (ClickHouse has no RLS)

### 2.3 Strict contract discipline

- Protobuf is the internal contract source of truth
- REST endpoints are versioned (`/v1/...`) with a stable error shape
- Any contract change requires:
  - Compatibility plan (migration, fallback)
  - Updated docs
  - Tests for the new behavior

### 2.4 “Fast critical path, async everything else”

The LLM Proxy and Context Assembly are latency-sensitive. Everything else must be designed to avoid blocking that path.

---

## 3) Repository Structure (Monorepo)

Current and planned layout (see [`services/README.md`](../services/README.md),
[`packages/README.md`](../packages/README.md), [`FILE_STRUCTURE.md`](FILE_STRUCTURE.md)):

```text
ibex-harness/
  services/                 # deployable processes
    proxy/                  # Go — shipped (Phase 2); grows in 2.5+
    auth/                   # Go — shipped (Phase 2); grows in 4
    embedder/               # Python — shipped (Phase 2.5)
    mcp-memory/             # Python — shipped/partial MCP resource server
    memory/                 # Python — active Phase 3 memory substrate
    worker/                 # Python Celery — active Phase 3.5 worker
    context/                # Python — active Phase 3.5 context clients
    api/                    # Python FastAPI — shipped 4.A.1 foundations; D1/D2 reads mounted
    console/                # Nuxt 4 + Nitro — canonical operator UI; core-tier live reads

  packages/                 # shared libraries + contracts
    proto/                  # protobuf source of truth
    provider/               # LLM providers (extends in 2.5+)
    evidenceoutbox/         # durable evidence writers and transactional outbox
    # additional shared packages are listed in packages/README.md
    # planned SDKs/CLI: sdk-python/, sdk-typescript/, sdk-go/, cli/

  infra/
    compose/                # local/dev/test compose
    migrations/             # Postgres + ClickHouse
    scripts/                # operational helpers
    # planned: docker/, helm/, terraform/, monitoring/

  benchmarks/               # proxy/load pipeline (retrieval eval later)
  site/                     # Nuxt 4 + Docus public site (Cloudflare Pages)
    content/docs/           # public /docs + ADRs
    content/blog/           # historical blog posts
    app/                    # landing, benchmarks, releases, blog
  engineering/              # living engineering docs (this guide lives here)
```

**Rule:** Don’t invent new top-level directories casually. If you need one, justify it with an ADR and update the inventories above.

**Living docs:** When phase scope or service/package inventory changes, update
`engineering/architecture-v2/00-status-and-evidence.md`, `engineering/architecture-v2/18-gap-register.md`,
the public [status page](https://ibexharness.com/docs/architecture/status-and-evidence), `services/README.md`,
`packages/README.md`, and the affected files under `engineering/` in the same change set (or an immediately
follow-up docs PR).

---

## 4) Local Development (the “one hour rule”)

A new contributor should be able to get productive in **≤ 1 hour**.

### 4.1 Prerequisites

- Docker Compose v2 or Podman + Podman Compose
- GNU Make
- Go, Python, and Node versions from [`infra/tool-versions.conf`](../infra/tool-versions.conf)
- Buf CLI
- Bash (Git Bash on Windows)

See [TOOLCHAIN.md](TOOLCHAIN.md) for installation instructions and sanity checks. Versions are defined in [`infra/tool-versions.conf`](../infra/tool-versions.conf).

### 4.0 Development roadmap

Implementation status is recorded in the public [status ledger](https://ibexharness.com/docs/architecture/status-and-evidence) and the engineering status source. Update them after every milestone merges to `main` (what works, what does not, next evidence gate). Legacy planning material remains under [`engineering/roadmap-archive/legacy-roadmap/`](roadmap-archive/legacy-roadmap/) for history and must be labeled as such.

**Agent guidance** lives in [AGENTS.md](../AGENTS.md) and [CLAUDE.md](../CLAUDE.md). Optional local workspace prompts (if used) stay outside the git repo.

Session notes and closed audits live in the **session workspace** (sibling `ibex-harness-workspace`, not in git). See §12.

### 4.1.1 Canonical local commands

Use the root `Makefile` for common local tasks. A fresh checkout should start with `make setup`; use `make env-doctor` when the runtime, ports, or sandbox telemetry are unusual:

```bash
make setup
make check-tools
make help
make repo-guards
make lint-docs
make proto-lint
make compose-dev-up
```

### 4.1.2 Windows / Docker Desktop first-run

On **Windows**, note the following:

- **Shell:** `make` targets require a Make-capable shell such as **Git Bash** (shipped with Git for Windows). Do not run `make` from raw `cmd.exe` or PowerShell — see [TROUBLESHOOTING.md](./TROUBLESHOOTING.md) for the `db-seed` / `psql` workaround if you do not have `psql` on `PATH`.
- **Docker Desktop:** Ensure Docker Desktop is **running** before running `make compose-dev-up`. The command will fail with a connection error if the Docker daemon is not available.
- **Line endings:** Git may auto-convert line endings on Windows. Use `git config core.autocrlf input` to keep LF endings consistent with CI.

### 4.2 Local infra

We run local dependencies via Compose:

- PostgreSQL (pgvector)
- Redis (prefer Redis Stack)
- ClickHouse
- MinIO (S3-compatible)
- (Optional) Monitoring stack

Expected command (bridge networking example):

```bash
docker compose -f infra/compose/dev/docker-compose.yml --env-file infra/compose/dev/.env.example up -d
```

Podman and restricted sandboxes are supported through the same command surface:

```bash
IBEX_RUNTIME=podman IBEX_NETWORK=host make setup
```

Host mode uses committed overlays under `infra/compose/overlays/host/`; it has no Compose service DNS or `host.docker.internal` gateway. See [TOOLCHAIN.md](TOOLCHAIN.md) for the port map and troubleshooting.

### 4.3 Migrations and seed

After local infra is running:

```bash
make compose-dev-up
make db-migrate
```

Re-running `make db-migrate` is idempotent (no pending migrations). Roll back one step in dev only: `make db-migrate-down`. Check version: `make db-version`.

### Seed data (`make db-seed`)

After migrations, seed fixed development rows (org, user, agent, PAT):

```bash
make db-seed
```

- **Idempotent:** safe to run multiple times (`ON CONFLICT DO NOTHING`).
- **Never run against staging or production** — `db-seed` refuses non-local DSN hosts and `IBEX_ENV=production`.
- **Dev PAT (ADR-0007 wire form):** `ibex_pat_00000000-0000-0000-0000-000000000004_LOCALDEVELOPMENTONLY`
- **Fixed IDs:** org `...0001`, agent `...0003` (see `infra/scripts/seed_dev.sql`).
- Hash embedded in SQL is generated via `go run ./infra/tools/hashtoken <bearer>`.

### Local smoke test (`make dev-smoke`)

With Compose, migrations, seed, auth, and proxy running:

```bash
make dev-smoke
```

Checks `/health`, `/ready`, auth failures (401/400), auth probe routes, and chat completions. Default `IBEX_LLM_MODE=mock` returns HTTP **200** for registered models; **501** `PROVIDER_NOT_CONFIGURED` means the model is not in the registry. Optional rate-limit WARN if 429 is not observed in 65 rapid requests.

Proxy must reach auth gRPC on `IBEX_AUTH_GRPC_ADDR` (default `127.0.0.1:9091`). For local dev, set `IBEX_AUTH_VALIDATE_TIMEOUT=2s` on the proxy — the default `50ms` production budget is often too low for Argon2 token verification on developer machines; without it, bearer requests return **503** `SERVICE_DEGRADED` before the missing-agent **400** check runs.

### Local observability (`make observability-up`)

Phase 2.5 exit pulls forward a local LGTM stack (ADR-0051):

```bash
make observability-up
# Point Go services at the collector (optional; host:port, no scheme):
export OTEL_EXPORTER_OTLP_ENDPOINT=127.0.0.1:4317
make observability-traffic   # scrape /health+/metrics on running services
make observability-smoke
# Full prior-phase behaviour under Grafana (auth/proxy/embedder/mcp on demo ports):
make observability-live-verify
# Grafana <http://localhost:3000>  ·  Prometheus <http://localhost:19090>
```

Default host `:8080` is often busy/unreachable; live-verify scrapes **demo** ports (`18080`/`18081`/`18004`/`18090`) which Prometheus also scrapes as `*-demo` jobs.

Grafana (loopback, anonymous Viewer): <http://127.0.0.1:3000> — dashboards under folder **IBEX** (System Overview, Proxy Critical Path, Auth, Embedder+MCP). Prometheus host port defaults to **19090** (avoids clashing with a host Prometheus on 9090).

### Phase 2.5 exit verification

```bash
make verify-phase25                 # package + Python suites (CI)
IBEX_VERIFY_PHASE25_E2E=1 make verify-phase25   # + multi-service e2e + MCP conformance
make e2e-phase25                    # auth+proxy+embedder+mcp (starts processes by default)
make mcp-conformance                # Streamable HTTP stub handshake evidence
```

### 4.4 Run services

Recommended pattern: run infra and the configured Worker containers in Docker, run the remaining services on host for
fast iteration. There is no single `make dev-stack` target; start each host service in its own terminal with explicit
process environment variables. Services do not auto-load `.env` files.

```bash
make compose-dev-up
make db-migrate
make db-seed          # fixed local org, user, agent, and PAT; never against a shared environment
```

| Service | Command (from the repository root) | Port |
|---|---|---|
| AuthService | `IBEX_ENV=development POSTGRES_DSN=postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable IBEX_PORT=8081 IBEX_GRPC_PORT=9091 go run ./services/auth/cmd/auth` | 8081 HTTP, 9091 gRPC |
| Proxy | `IBEX_ENV=development IBEX_AUTH_GRPC_ADDR=127.0.0.1:9091 REDIS_URL=redis://localhost:6379/0 IBEX_AUTH_VALIDATE_TIMEOUT=2s go run ./services/proxy/cmd/proxy` | 8080 |
| Management API | `cd services/api && uv sync --frozen --extra dev`, then `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8010 --no-proxy-headers` | 8010 |
| Memory | `cd services/memory && uv sync --group dev`, then `uv run --directory services/memory uvicorn app.main:app --host 127.0.0.1 --port 8005` | 8005 |
| Embedder | `cd services/embedder && uv sync --frozen --extra dev`, then `IBEX_EMBEDDING_PROFILE=cpu .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8080` | 8080 |
| Context | `bash infra/scripts/context-uv-sync.sh`, then `IBEX_ENV=development PYTHONPATH=packages/proto/gen/python services/context/.venv/bin/python -m app` | configured gRPC |
| Worker / Worker Beat | Started by `make compose-dev-up` from `infra/compose/dev/docker-compose.yml` | 8006 metrics, 8007 enqueue |
| Console | `pnpm --filter @ibex/console dev` | 3000 |

Memory requires AuthService gRPC and the Embedder, plus PostgreSQL with pgvector and applied migrations. Console live
reads require `IBEX_OPERATOR_API_ORIGIN` and an operator session cookie; without them the live surfaces fail closed.
The Console exposes exactly three agent lifecycle mutation routes —
`POST /api/operator/agents/{agentId}/{activate,pause,archive}` — each guarded by an owner/admin session with
`ORG_SETTINGS_WRITE`, a per-action TOTP step-up via `POST /v1/auth/step-up/session`, CSRF/Origin checks, and an
optional `Idempotency-Key`; the API records a same-transaction operator audit event. Every other Console data route
remains read-only. [ADR-0107](adr/0107-console-agent-lifecycle-mutations.md) amends ADR-0091; P0-05 remains open
pending real two-organization mutation journey evidence, and `CONSOLE_READ_ONLY` stays reserved and ignored (no
runtime flag).

### 4.5 Health checks

```bash
curl -s http://localhost:8000/v1/health | jq
curl -s http://localhost:8080/health | jq
```

**Rule:** Every service must expose:

- `GET /health` (liveness; minimal dependencies)
- `GET /ready` (readiness; verifies critical dependencies)

---

## 5) Environment Configuration

### 5.1 Environment variable rules

- Use `.env.example` files as reference lists for host services; export the values into the service process environment.
- The Go and Python services do not auto-load a `.env` file, so copying an example file alone has no effect. The Console
  is the exception: `nuxt dev` in `services/console` loads that directory's `.env`.
- The root Make targets automatically pass the appropriate Compose `.env.example` with `--env-file`. Compose also reads a
  project `.env` for interpolation by default. `--env-file` selects the file, but an exported shell variable still wins
  over the file, so the shell can decide which credentials reach a container.
- Never commit `.env` files.
- Secrets must be injected via environment variables in dev, and via Vault/Secrets Manager in production.

### 5.2 Precedence rules

1. CLI flags
2. Process environment variables
3. Documented defaults (safe defaults)

### 5.3 Required variables (typical)

- `POSTGRES_DSN`
- `REDIS_URL`
- `CLICKHOUSE_DSN`
- `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`
- `JWT_PRIVATE_KEY` (auth service), `JWT_PUBLIC_KEYS` (verifiers)
- `SENTRY_DSN` (optional in dev)

---

## 6) Branching Strategy

### 6.1 Branch names

Use:

- `feature/IBEX-1234-short-description`
- `fix/IBEX-1234-short-description`
- `perf/IBEX-1234-short-description`
- `security/IBEX-1234-short-description`
- `refactor/IBEX-1234-short-description`
- `chore/IBEX-1234-short-description`

### 6.1.1 Milestone branches (roadmap)

When implementing a milestone from [`engineering/roadmap-archive/legacy-roadmap/`](roadmap-archive/legacy-roadmap/) (public `/roadmap`), use this pattern until a GitHub issue exists:

```text
<type>/m{phase}-{goal}-{milestone}-{kebab-slug}
```

| Type | Use for |
| --- | --- |
| `chore` | Migrations, proto/codegen, observability scaffolding, docs-only roadmap |
| `feature` | Auth, proxy, or other user-visible behavior |
| `fix` / `security` | Defect or security work scoped to one milestone |

**Examples:** `chore/m1-1-1-postgres-migrations`, `feature/m1-2-1-proxy-auth-client`.

**Ticket override:** When tracked as `IBEX-####`, prefer `feature/IBEX-####-same-slug` (or `chore/` / `fix/` as appropriate) instead of the `m*` prefix.

**PR title:** Conventional commit + milestone tag, e.g. `chore(db): postgres migrations (m1.1.1)`.

**Historical:** Foundation work used `chore/foundation-00N-*` without ticket IDs; do not reuse that pattern for Phase 1+ milestones.

One milestone per branch (see §6.2). Branch names and PR titles for each milestone are listed in the milestone file under `engineering/roadmap-archive/legacy-roadmap/`.

### 6.2 Branch scope rule (AI-friendly)

A branch should correspond to **one coherent unit of change**:

- one story or a small cluster of tasks
- one contract change + its consumers
- one refactor (no feature mixing)

**Avoid:** branches that touch every service “a little bit”. That’s where AI-assisted work becomes unreviewable.

### 6.3 Branch protection + PR-only workflow

**Direct pushes to `main` are forbidden** once branch protection is enabled on GitHub.

All changes must:

1. Be made on a feature branch (see §6.1 naming).
2. Open a pull request against `main`.
3. Pass required CI status checks before merge:
   - `repo-guards`
   - `markdownlint`
   - `gitleaks`
4. Update or rebase the PR branch onto `main` as good practice; branch protection no longer requires branches to be up to date (`strict: false`, [ADR-0003](adr/0003-branch-protection-and-merge-policy.md)). Merge conflicts with `main` still block merge.

Solo maintainer mode uses **zero required approvals** (the PR author cannot approve their own PR on GitHub). Use the PR description and checklist for self-review until team reviewers exist.

Policy details: [CONTRIBUTING.md](../CONTRIBUTING.md), [ADR-0003](adr/0003-branch-protection-and-merge-policy.md).

### 6.4 Post-merge checklist (milestones)

After a milestone PR is approved on GitHub:

1. **Squash merge and delete the remote branch** (required — avoids stale `feature/m*` branches):

   ```bash
   gh pr merge <PR_NUMBER> --squash --delete-branch
   ```

2. **Update local `main`:**

   ```bash
   git checkout main && git pull origin main
   git fetch origin --prune
   ```

3. **Optional local cleanup:** `git branch -d feature/m1-x-x-slug` if the branch still exists locally.

4. **STATUS:** Open a small docs PR updating `site/app/data/ledger.ts` and `site/content/docs/02.architecture/05.status-and-evidence.md` with the merge SHA and evidence — do not fold unrelated product code into that PR.

5. **Workspace archive:** Add a session note under `ibex-harness-workspace/archive/` when the milestone closes.

---

## 7) Pull Requests (PRs)

### 7.1 PR size limits

To keep reviews effective (especially with AI-generated code):

- Prefer ≤ 400 lines changed (excluding generated code, lockfiles)
- Prefer ≤ 10 files changed
- If larger: split into multiple PRs with explicit merge order

### 7.2 PR template (required)

Every PR description must include:

```markdown
## What and Why
[What changed and why it matters]

## How
[Approach taken, key design decisions]

## Testing
- [ ] Unit tests
- [ ] Integration tests
- [ ] Manual verification (describe)

## Performance
[Impact on critical path / benchmarks if relevant]

## Security
[Auth, tenant isolation, input validation considerations]

## Migrations / Ops
[DB migration, config updates, rollout notes]

## Docs
[What docs were updated; links]
```

### 7.3 Review requirements

- 1 approval: docs-only, small chores
- 2 approvals: features/fixes/refactors
- Security review required: auth, permissions, crypto, tenant isolation, token handling

### 7.4 “Definition of Done” (DoD)

A PR is mergeable only if:

- [ ] Lint passes
- [ ] Typecheck passes
- [ ] Unit tests pass
- [ ] Integration tests pass (if DB/cache touched)
- [ ] Docs updated if behavior/contracts changed
- [ ] No secrets in code/logs/tests
- [ ] Multi-tenancy constraints explicitly satisfied

---

## 8) CI/CD Expectations

### 8.1 CI gates (typical)

On PR:

- Go: `golangci-lint`, `go test ./...`
- Python: `ruff`, `mypy`, `pytest`

#### Go architecture lint (`depguard`)

Import boundaries and complexity are enforced in CI via `golangci-lint` (not a separate `go-arch-lint` job). Full policy: [`GOLANGCI_POLICY.md`](./GOLANGCI_POLICY.md).

- **Import boundary (always, no grandfathering):** `packages/**` must not import `github.com/Rick1330/ibex-harness/services/**` via `.golangci.depguard.yml` rule `packages-no-services` (runs without `issues.new`).
- **Base linters:** `.golangci.yml` (`govet` / `staticcheck` / `revive` / `errcheck`) — full tree, no `whole-files`.
- **Complexity:** `.golangci.complexity.yml` (`funlen` / `gocognit`) with `issues.new` + `new-from-rev: origin/main` + `whole-files: true` (scoped so touching a file does not re-surface non-complexity findings).
- **Local run:** `make lint-go` fetches/verifies `origin/main`, then runs all three configs (golangci-lint v2.4+; CI uses v2.8.0).
- **MF-001 / Phase 1 proxy DB:** Identity stays on auth gRPC (no proxy DB for tokens/agents). Accepted exception ([ADR-0039](../engineering/adr/0039-proxy-postgres-session-directive.md)): `services/proxy/internal/bootstrap` may open Postgres for **session and directive** stores only — same wording as [AGENTS.md](../AGENTS.md) and `GOLANGCI_POLICY.md`. Depguard rule `proxy-no-database-sql` enforces the boundary.
- **Interface ports:** Prefer consumer-owned ports for service-local transport contracts; shared multi-consumer package interfaces (`session` / `idempotency` / `directive` / `ratelimit`) are intentional — see [`ARCHITECTURE_LAYERING.md`](./ARCHITECTURE_LAYERING.md).
- TypeScript: `eslint`, `tsc`, `vitest`
- Security: secret scan, dependency scan, container scan
- Contract checks: protobuf compilation + generated code consistency

### 8.2 No “lower the bar” fixes

If a PR fails CI:

- Fix the code
- Do not disable the rule unless there is a documented, reviewed reason
- If disabling is needed, add an ADR and update `CODING_STANDARDS.md`

### 8.3 Optional pre-commit hooks

Local pre-commit hooks mirror the fast CI checks where practical. They are recommended for contributors and AI-assisted workflows.

Install:

```bash
python -m pip install pre-commit
pre-commit install
```

Run manually:

```bash
pre-commit run --all-files
```

Emergency skip:

```bash
git commit --no-verify
```

Only skip hooks for urgent or tooling-related cases. The PR description must explain what was skipped and how the equivalent CI checks were verified.

#### Pre-commit / CI golangci-lint parity

The local pre-commit hook `lint-go` runs **`make lint-go`**, the same three-config
entrypoint used in CI (`.golangci.depguard.yml` + `.golangci.yml` +
`.golangci.complexity.yml`). Contributors do not need a separate manual
`make lint-go` step when pre-commit is installed and hooks are enabled.

The upstream `golangci-lint` pre-commit mirror (single implicit config, older
pin) was removed so local hooks cannot silently diverge from CI.

---

## 9) Contract & Schema Change Process

### 9.1 Protobuf changes

When updating `.proto`:

- Add fields only (never reuse field numbers)
- Keep old fields for compatibility (deprecate before removal)
- Regenerate clients for Go/Python/TypeScript
- Update docs + add contract tests

### 9.2 Database migrations (expand/contract)

All DB changes follow:

1. Expand: add new schema elements (safe)
2. Dual-write / backfill if needed
3. Contract: remove old elements in a later migration

**Rule:** migrations must be safe under live traffic.

---

## 10) Documentation Rules (living docs)

Documentation is part of the system. AI-assisted development depends on it.

### 10.1 Docs that must stay current

- `engineering/ARCHITECTURE.md`
- `engineering/API_DOCUMENTATION.md`
- `engineering/DATABASE_SCHEMA.md`
- `engineering/SECURITY.md`
- `engineering/TESTING_STRATEGY.md`
- `engineering/CODING_STANDARDS.md`

### 10.2 ADRs (Architecture Decision Records)

Any decision that changes:

- service boundaries
- data model and lifecycle
- authz model
- scaling strategy
- migration path
- major dependency

…requires an ADR in [`engineering/adr/`](../engineering/adr/) (the public `/docs/adr` route redirects to GitHub).

**ADR format (required):**

```markdown
# ADR-XXXX: Title

## Status
Proposed | Accepted | Deprecated

## Context
[Why this decision is needed]

## Options Considered
1. Option A — pros/cons
2. Option B — pros/cons

## Decision
[What we chose]

## Consequences
[Tradeoffs we accept]

## Rollout / Migration Plan
[How we implement safely]

## References
[Links]
```

---

## 11) AI-Assisted Development Workflow (Core of this Project)

### 11.1 Tool roles (what each is best for)

- Cursor/Copilot: fast local edits, pattern completion, test scaffolding
- Claude: architectural reasoning, algorithm design, cross-service consistency
- CLI models (Gemini, etc.): quick checks, diff summaries, doc drafts

### 11.2 Agent session structure (prevents drift)

A productive session has 5 phases:

1. **Orientation (5–10 min)**
   - confirm target issue + constraints
   - inspect existing code patterns
   - list assumptions + how to verify them

2. **Design checkpoint (5–10 min)**
   - sketch the minimal structure
   - define interfaces and error shapes
   - confirm where files go (framework conventions)

3. **Implementation**
   - happy path first
   - then failure paths
   - then instrumentation (metrics/logs)

4. **Verification**
   - run lint/typecheck/tests locally
   - add missing tests
   - check tenant isolation and authz

5. **Handoff**
   - update notes + decisions
   - record what’s done / what remains

### 11.3 Hallucination control (practical rules)

AI assistants hallucinate most often when:

- asked to implement across too many files at once
- missing actual repository references
- asked to “fill in the rest” without constraints

**Required behavior:**

- If you can’t point to the file or type in the repo, do not invent it.
- Prefer: “I cannot find X in the repo. Should we create it as Y?”

### 11.4 Issue decomposition (AI-friendly)

A good AI-executable task:

- touches ≤ 5–8 files
- introduces ≤ 1 new abstraction
- has explicit acceptance criteria
- includes failure cases and tests

Avoid tasks like:

- “Implement the entire memory system”
- “Set up all infra”

These become drift factories.

---

## 12) Session Workspace (required layout, outside repo)

AI sessions lose context. Keep a **session workspace** next to the git clone (never committed). The versioned roadmap in `engineering/roadmap-archive/legacy-roadmap/` describes *what to build*; the workspace holds *session continuity*, *archived audits*, and *execution prompts*.

### 12.0 Recommended host layout

Use a parent directory with **two siblings**:

```text
<parent>/
  ibex-harness/                 # git clone (this repository)
  ibex-harness-workspace/       # local only — see below
```

Examples:

- Windows: `X:\src\ibex-r\ibex-harness` and `X:\src\ibex-r\ibex-harness-workspace` (any drive/path layout matching §12)
- macOS/Linux: `~/ibex-r/ibex-harness` and `~/ibex-r/ibex-harness-workspace`

After cloning, create the workspace folder manually or copy the structure from this section. **Do not** store session files under `reports/` inside the repo (removed).

### 12.1 Discovery

**Default:** If the repository root is `<parent>/ibex-harness`, the workspace is `<parent>/ibex-harness-workspace`.

**Override:** Set `IBEX_WORKSPACE_DIR` to the workspace root (absolute path). Tools and agents should read [DEVELOPMENT_GUIDE.md](DEVELOPMENT_GUIDE.md) §12 rather than hardcoding host paths.

### 12.2 Workspace tree

```text
ibex-harness-workspace/
  current_state.md          # session scratch; pointers to https://ibexharness.com/docs/architecture/status-and-evidence
  decisions.md
  active_task.md
  handoff.md
  known_issues.md
  contracts.md
  pr-bodies/                # PR description drafts (full template); never commit to git repo
    pr-<number>-<slug>.md
  session_log/
    2026-05-30-session-01.md
  archive/
    foundation/               # closed implementation audits (formerly repo-local reports/)
      INDEX.md
      001-....md
```

### 12.3 Sync with the roadmap

After each milestone merges to `main`:

1. Update `engineering/architecture-v2/00-status-and-evidence.md`, the gap register, and the public status page (via PR).
2. Refresh workspace `current_state.md` and `handoff.md`.
3. Log surprises in [`engineering/roadmap-archive/legacy-roadmap/findings.mdx`](roadmap-archive/legacy-roadmap/findings.mdx) when the plan changes.
4. Do **not** rewrite files under `archive/`; add new session log entries instead.

### 12.4 Minimal templates

**current_state.md**

```markdown
# Session current state

Canonical status: `engineering/architecture-v2/00-status-and-evidence.md` and the public [status ledger](https://ibexharness.com/docs/architecture/status-and-evidence).

| Field | Value |
| --- | --- |
| main SHA | ... |
| Next milestone | ... |

## This session
- ...
```

**handoff.md**

```markdown
# Handoff

## What was attempted
...

## What was completed
- ...

## What remains
- ...

## Decisions made
- ...

## Risks / gotchas
- ...

## How to verify
- commands to run
- expected outputs
```

**contracts.md**

```markdown
# Contract Registry

## Protobuf
- packages/proto/...

## REST
- engineering/API_DOCUMENTATION.md sections updated

## DB
- engineering/DATABASE_SCHEMA.md updated
- migration file: services/.../alembic/versions/...
```

---

## 13) Refactoring Policy (planned, not accidental)

Refactoring is expected. AI-generated code tends to accumulate:

- duplicated patterns
- overly long functions
- inconsistent naming
- weak error boundaries

### 13.1 When refactoring is required

Refactor before adding features if:

- cyclomatic complexity > limits
- repeated logic appears in 3+ places
- a module is both high-churn and high-complexity
- cross-service duplication exists in critical logic (authz, tenant scoping)

### 13.2 Refactor constraints

- Refactor PRs do not change behavior (unless explicitly stated)
- Require tests first (or in same PR)
- Prefer small refactors over “rewrite everything”

---

## 14) Release Discipline (lightweight)

### 14.1 Versioning

- Services: semantic versioning
- Public REST API: major version in URL (`/v1`)
- Protobuf: additive evolution only; breaking changes require new message/service

### 14.2 Release checklist (minimum)

- [ ] All CI green
- [ ] Migrations reviewed and safe
- [ ] Rollback plan documented
- [ ] Metrics/alerts updated for new features
- [ ] Sentry release created (if enabled)

---

## 15) Getting Started Checklist (first day)

1. Clone under a parent directory (e.g. `ibex-r/ibex-harness`) and create sibling `ibex-harness-workspace/` per §12
2. Start local infra via Compose
3. Run migrations + seed
4. Run one service at a time (auth → proxy → memory)
5. Call health endpoints
6. Run test suite
7. Create first small issue (e.g., `/health` endpoints)
8. Enforce CI early (do not defer quality gates)

---

## Appendix A: Commands (recommended Make targets)

These are recommended and should be implemented as the repo matures:

```bash
make dev                 # start core services and deps
make lint                # run all linters
make typecheck           # mypy + tsc + go build checks
make test                # unit tests
make compose-test-up     # Postgres on port 5433 for integration tests (default local mode)
make stack-init PROFILE=test
make test-integration    # applies test ClickHouse migrations, then runs all Go integration tests
make db-migrate          # apply migrations
make db-seed             # seed dev org/user/agent
make proto-gen           # regenerate protobuf clients
make format              # gofmt + ruff format + prettier
```

**Integration tests (Go):**

- Default: `make compose-test-up`, `make stack-init PROFILE=test`, then `make test-integration` (derives
  the test Postgres/ClickHouse DSNs when they are not exported).
- Self-contained testcontainers: deferred (see `DEPENDENCIES.md` §8.2.1); use compose test stack for now.
- CI uses GitHub Actions service Postgres in `auth-validate-smoke` / `db-migrate-smoke` (no testcontainers in merge gates).

**Windows (PowerShell):**

- Set env vars with `$env:NAME = "value"` then run the command on the next line — do **not** paste bash `VAR=value cmd` or `\` line continuations.
- Integration tests with `compose-dev-up` only: `$env:POSTGRES_TEST_DSN = "postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable"` before `go test -tags=integration ./...`
- Service runbooks: [services/auth/README.md](../services/auth/README.md), [services/proxy/README.md](../services/proxy/README.md)

---

This development guide defines how we keep IBEX Harness consistent and high quality as we build it with AI assistance.
