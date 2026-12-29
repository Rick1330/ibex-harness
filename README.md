<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/public/brand/ibex-mark-dark.png">
    <img alt="IBEX Harness" src="site/public/brand/ibex-mark-light.png" width="96" height="96">
  </picture>
</p>

<h1 align="center">IBEX Harness</h1>

<p align="center"><strong>Self-hosted memory and context for multi-tenant AI agents.</strong></p>

<p align="center">
  Keep your OpenAI-compatible client. IBEX verifies the caller, selects relevant memories
  within a token budget and forwards the request to the model.
</p>

<p align="center">
  <a href="https://ibexharness.com/demo/#overview"><strong>Explore the demo</strong></a> ·
  <a href="#quick-start"><strong>Run locally</strong></a> ·
  <a href="https://ibexharness.com/docs"><strong>Read the docs</strong></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.pt-BR.md">Português (Brasil)</a> ·
  <a href="README.zh-CN.md">中文</a> ·
  <a href="README.ar.md">العربية</a>
</p>

<p align="center">
  <a href="https://github.com/Rick1330/ibex-harness/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Rick1330/ibex-harness/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://codecov.io/gh/Rick1330/ibex-harness"><img alt="codecov" src="https://codecov.io/gh/Rick1330/ibex-harness/graph/badge.svg"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/Rick1330/ibex-harness&platform=github.com"><img alt="OpenSSF Scorecard" src="https://api.securityscorecards.dev/projects/github.com/Rick1330/ibex-harness/badge"></a>
  <a href="https://www.bestpractices.dev/projects/13590"><img alt="OpenSSF Best Practices" src="https://www.bestpractices.dev/projects/13590/badge"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/License-Apache%202.0-blue.svg"></a>
</p>

## Why IBEX

“Send it to my office” sounds simple until a customer changes offices. The agent needs the current
address, the authority to read it and a way for an operator to explain which record it used.

Follow the example in the **[interactive Console](https://ibexharness.com/product/console)**.
It uses synthetic records and requires no account or credentials.

| Question | Open the example | What to look for |
| --- | --- | --- |
| Which address did the agent use? | [Conversation · turn 2](https://ibexharness.com/demo/#session-conversation/7c3f9e21/turn-2) | Compare the request with the rerouting tool call. |
| Where did that address come from? | [Memory lineage](https://ibexharness.com/demo/#memory-lineage/2b70d9e3) | Follow the replacement record back to the source session. |
| Why did a different request fail? | [Trace waterfall](https://ibexharness.com/demo/#run-detail/c41d09aa) | Compare retrieval time with the provider timeout. |

## Between your agent and the model

```mermaid
flowchart LR
    A[Agent] --> P[IBEX proxy]
    P -->|Verify caller| I[Auth service]
    P -->|Tenant and budget| C[Context assembly]
    C <-->|Scoped retrieval| M[(Memory)]
    C -->|Selected context| P
    P -->|Forward request| L[Model provider]
    P -.->|After response| E[(Evidence outbox)]
```

**Identity comes first.** The proxy verifies the caller and the agent before retrieving memory.
If retrieval misses its deadline, the request can continue with the directive alone.
For direct search and write operations, see the [MCP memory server](services/mcp-memory/README.md).

**Capture is best effort.** The dotted path applies to governed sessions with evidence configured.
A successful reply alone cannot prove that a trace was saved.
[Read the failure walkthrough](https://ibexharness.com/blog/successful-response-missing-evidence)
or check the [evidence boundaries](#status-and-evidence).

## Quick start

Choose the [mock completion quickstart](https://ibexharness.com/docs/getting-started/quickstart)
to try the proxy in development. For a self-hosted installation, use the
[`v1-single-node` profile](engineering/adr/0097-v1-supported-profile.md) below.

### Start a single node

Install GNU Make and Docker Compose v2 or Podman Compose. Check the
[toolchain](engineering/TOOLCHAIN.md) for [pinned versions](infra/tool-versions.conf).
For Podman, run `export IBEX_RUNTIME=podman` in the same shell before setup.
Leave `IBEX_NETWORK` unset for this profile.

```bash
git clone https://github.com/Rick1330/ibex-harness.git
cd ibex-harness
make setup
make check-tools
make v1-secrets
make v1-up
make v1-smoke
```

The first start pulls the embedding model into `tei-cache`. Pre-seed the volume for offline use.
The startup command prints the local URL. The smoke test sends an authenticated request through the edge.

> [!IMPORTANT]
> Keep the bootstrap token file until the smoke test passes. Run `make v1-bootstrap-pat` in a private terminal,
> store the one-time personal access token in a secret manager, then remove
> `infra/compose/v1-single-node/bootstrap/bootstrap.pat`. A missing token makes the smoke test exit with code 4.
> Keep the token out of logs, chat and issue reports.

| Task | Command |
| --- | --- |
| Inspect services | `make v1-ps` |
| Diagnose ports, DNS or the container runtime | `make env-doctor` |
| Stop the profile and keep its volumes | `make v1-down` |

### Contributor path

Use a separate local development database for the contributor stack.
Only run the seed command against that disposable database.

```bash
make compose-dev-up
make db-migrate
make db-seed
```

Start AuthService and the proxy in separate terminals using the
[development guide](engineering/DEVELOPMENT_GUIDE.md#44-run-services), then run `make dev-smoke`.

### Run the Console

For a live read, set `IBEX_OPERATOR_API_ORIGIN` to your operator API’s HTTPS origin.
Follow the [Console setup guide](services/console/README.md#local-commands) for session configuration.

```bash
pnpm install --frozen-lockfile --ignore-scripts
pnpm --filter @ibex/console dev
```

Open `/login` on the local Console and sign in with a personal access token.
Live reads require a reachable API. Use the [public sample workspace](https://ibexharness.com/demo/#overview)
to explore the interface without connecting a tenant.

## Services

| Service | Runtime | What it does | Status |
| --- | --- | --- | --- |
| [`auth/`](services/auth/README.md) | Go | Token and agent validation, PAT lifecycle, provider-credential metadata | Local |
| [`proxy/`](services/proxy/README.md) | Go | OpenAI-compatible LLM proxy: auth, rate limits, context injection, streaming | Local |
| [`memory/`](services/memory/README.md) | Python / FastAPI | Tenant-scoped memory writes, semantic search, dedup, conflicts, PII | Local |
| [`context/`](services/context/README.md) | Python / gRPC | Budgeted retrieval, ranking, and packing behind a caller-token boundary | Provisional |
| [`embedder/`](services/embedder/README.md) | Python | Embedding contract and backend selection | Profile-dependent |
| [`api/`](services/api/README.md) | Python / FastAPI | Management plane: tenants, tokens, providers, policies, operator reads | Provisional |
| [`worker/`](services/worker/README.md) | Python / Celery | Extraction, erasure, billing rollups, maintenance | Mixed |
| [`mcp-memory/`](services/mcp-memory/README.md) | Python | MCP memory tools over Streamable HTTP | Partial |
| [`mcp-operator/`](services/mcp-operator/README.md) | Python | Read-only operator MCP tools | Default-off |
| [`relay/`](services/relay/README.md) | Go | Evidence outbox relay daemon | Default-off |
| [`console/`](services/console/README.md) | Nuxt 4 + Nitro | Operator application and its server-only BFF | Provisional |

See the [service inventory](services/README.md), [shared packages](packages/README.md)
and [local infrastructure](infra/README.md) for implementation details.

## Console

The [operator application](services/console/README.md) runs on Nuxt and Nitro.
Its server handles session cookies and sends authorized read requests to the operator API.
Use the [surface registry](services/console/shared/operator/surfaces.ts) to check which pages have live data
and which show labelled previews. [ADR-0089](engineering/adr/0089-product-shape-and-console-scope.md)
explains the core and platform tiers.

## Security and tenancy

PostgreSQL row-level security and explicit `org_id` filters protect tenant reads.
Tenant-specific Redis keys include the organization ID. Report suspected leaks privately
through the [security policy](engineering/SECURITY.md).

## Status and evidence

| Area | Evidence and limits |
| --- | --- |
| Single node | The local profile has passed service health checks and a cross-tenant route check. End-to-end tenant-isolation acceptance remains open. |
| Recovery | Same-host targeted point-in-time recovery and a limited upgrade and rollback have been rehearsed. Clean-cluster recovery and recovery time and data loss objectives remain open. |
| Performance | The [benchmark reports](https://ibexharness.com/benchmarks) describe specific workloads. Hosted latency objectives and high availability remain unverified. |

For governed chat completions, the proxy attempts a post-response outbox write when PostgreSQL evidence
is configured and the authoritative session fence is available. The session can still be open.
A missing fence, a full queue, a write failure or shutdown before draining can leave a gap.
The [relay](services/relay/README.md) defaults to off.

Check the [public status ledger](https://ibexharness.com/docs/architecture/status-and-evidence)
or the [engineering evidence record](engineering/architecture-v2/00-status-and-evidence.md)
before relying on a capability.

## Documentation

| Build | Operate | Contribute |
| --- | --- | --- |
| [Architecture](engineering/ARCHITECTURE.md) | [Configuration](engineering/ENVIRONMENT_VARIABLES.md) | [Developer guide](engineering/DEVELOPMENT_GUIDE.md) |
| [API reference](engineering/API_DOCUMENTATION.md) | [Security](engineering/SECURITY.md) | [Test strategy](engineering/TESTING_STRATEGY.md) |
| [Design decisions](engineering/adr/index.md) | [Releases](https://ibexharness.com/releases) | [Community](https://ibexharness.com/community) |

## Contributing

Read [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`AGENTS.md`](AGENTS.md). Every commit needs a DCO sign-off
(`git commit -s`), and every pull request must link a tracking issue. Conventional Commits are enforced by CI.

## License

[Apache-2.0](LICENSE), with a [NOTICE](NOTICE) that records the MIT era and the
contributor-retained portions. Releases tagged before the cutover remain MIT and are not
retroactively relicensed.

Contributor-authored material stays under MIT — wholly contributor-authored files in full, and
mixed-origin files as Apache-2.0 for the project's expression with the MIT terms retained for
theirs. The exact boundary is machine-readable in
[`engineering/spdx-license-map.toml`](engineering/spdx-license-map.toml) and enforced by
`infra/scripts/check-license-map.py`. Third-party components keep their own terms — see
[THIRD-PARTY-NOTICES.md](engineering/THIRD-PARTY-NOTICES.md).
