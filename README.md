<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/public/brand/ibex-mark-dark.png">
    <img alt="IBEX Harness" src="site/public/brand/ibex-mark-light.png" width="96" height="96">
  </picture>
</p>

<h1 align="center">IBEX Harness</h1>

<p align="center">
  <a href="https://github.com/Rick1330/ibex-harness/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Rick1330/ibex-harness/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://codecov.io/gh/Rick1330/ibex-harness"><img alt="codecov" src="https://codecov.io/gh/Rick1330/ibex-harness/graph/badge.svg"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/Rick1330/ibex-harness&platform=github.com"><img alt="OpenSSF Scorecard" src="https://api.securityscorecards.dev/projects/github.com/Rick1330/ibex-harness/badge"></a>
  <a href="https://www.bestpractices.dev/projects/13590"><img alt="OpenSSF Best Practices" src="https://www.bestpractices.dev/projects/13590/badge"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/License-Apache%202.0-blue.svg"></a></p>

<p align="center">
  <strong>Self-hosted memory and context for multi-tenant AI agents.</strong>
</p>

<p align="center">
  <a href="#quick-start">Run locally</a> ·
  <a href="https://ibexharness.com/demo/#session-conversation/7c3f9e21/turn-2">Try the Console</a> ·
  <a href="https://ibexharness.com/docs">Documentation</a> ·
  <a href="#status-and-evidence">Project status</a>
</p>

## Between your agent and the model

A customer changes their delivery address on Monday. On Friday they ask your agent to
“send it to my office.” Which address does the model see?

IBEX Harness sits behind your OpenAI-compatible client. The proxy verifies the caller and
agent, retrieves memories within the tenant, and fits the relevant context into a token
budget before forwarding the request. If retrieval times out, the directive alone can
still guide the model.

The [sample Console](https://ibexharness.com/demo/) opens directly on synthetic records.
Try these investigations without an account.

| Question | Where to look |
| --- | --- |
| Why did the agent use Pine Street? | [Compare the selected and superseded addresses](https://ibexharness.com/demo/#session-memories/7c3f9e21) |
| Who supplied the new address? | [Follow the memory back to its source turn](https://ibexharness.com/demo/#memory-lineage/2b70d9e3) |
| Did the provider answer? | [Find the timeout in a separate run](https://ibexharness.com/demo/#run-detail/c41d09aa) |

Evidence capture is best effort. A successful response [can leave an incomplete trace](https://ibexharness.com/blog/successful-response-missing-evidence).
For direct memory reads and writes, see the [MCP server](services/mcp-memory/README.md).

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

## Inside the repository

| Work on | Start here |
| --- | --- |
| Request handling | [Proxy](services/proxy/README.md) · [Auth](services/auth/README.md) · [Context assembly](services/context/README.md) |
| Memory lifecycle | [Memory](services/memory/README.md) · [Embeddings](services/embedder/README.md) · [Workers](services/worker/README.md) |
| Operations | [Console](services/console/README.md) · [Operator API](services/api/README.md) · [Evidence relay](services/relay/README.md) |
| MCP integrations | [Memory tools](services/mcp-memory/README.md) · [Operator reads](services/mcp-operator/README.md) |
| Infrastructure | [Compose and deployment](infra/README.md) · [Shared packages](packages/README.md) · [Service inventory](services/README.md) |

The Console’s [surface registry](services/console/shared/operator/surfaces.ts) identifies live reads and previews.
The public demo uses a static snapshot. Use [a partial trace](https://ibexharness.com/demo/#run-detail/c41d09aa)
to investigate a provider timeout, or [a failed erasure](https://ibexharness.com/demo/#erasure-receipt/clickhouse)
to see which store has yet to confirm deletion.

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

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.pt-BR.md">Português (Brasil)</a> ·
  <a href="README.zh-CN.md">中文</a> ·
  <a href="README.ar.md">العربية</a>
</p>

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
