# packages/proto

Protobuf source of truth for IBEX Harness internal gRPC contracts.

## Layout

```text
proto/ibex/<domain>/v1/*.proto
```

Generated output (when run locally) goes to `gen/` and is **not committed** — see [ADR-0004](../../engineering/adr/0004-protobuf-and-codegen-policy.md).

## Prerequisites

- [Buf CLI](https://buf.build/docs/installation)
- From repo root: `pnpm install` (pulls `@bufbuild/protobuf` for TypeScript stub type resolution via this package’s `package.json`)

## Commands

From this directory (`packages/proto`):

```bash
# Lint
buf lint

# Breaking changes vs the repository main contract
buf breaking --against "https://github.com/Rick1330/ibex-harness.git#branch=main,subdir=packages/proto"

# Generate stubs (writes under gen/; CI runs the same step for Python)
buf generate

# Or from repository root:
make proto-gen
```

`buf generate` emits:

| Output | Plugins |
| --- | --- |
| `gen/go/` | `protocolbuffers/go` + `grpc/go` |
| `gen/python/` | `protocolbuffers/python` |
| `gen/typescript/` | `bufbuild/es` (needs `@bufbuild/protobuf` from this workspace package for IDE/tsc) |

The Python plugin is pinned to `v36.2`, which emits gencode `7.36.2` — the protobuf version
`services/context/uv.lock` pins. A Python runtime refuses gencode newer than itself, so the two move
together; `services/context/tests/test_proto_codegen_pin.py` fails when they drift. The Go and
TypeScript plugins are still unpinned.

Generated files are **not committed** — see [ADR-0004](../../engineering/adr/0004-protobuf-and-codegen-policy.md).

## Contract tests

From repository root:

```bash
make proto-test              # unit: ADR-0006 descriptor assertions (no buf generate)
make proto-test-integration  # integration: buf generate + gRPC stub smoke (requires buf)
```

CI runs both in the `proto-contract` job (ephemeral `buf generate`; `gen/` must not appear in git).

## Contracts

| Package | Status | Service | Source |
|---------|--------|---------|--------|
| `ibex.auth.v1` | **Shipped** | AuthService (`ValidateToken`, `ValidateAgent`, PAT lifecycle) | [ADR-0006](../../engineering/adr/0006-auth-proto-contract.md) |
| `ibex.context.v1` | **Implemented; rollout/auth coverage pending** | ContextAssemblyService | `proto/ibex/context/v1/context.proto`, `context_contract_test.go`, `services/context/app/server.py` |
| Memory / other domains | Planned **3+** | As milestones require | Add under `proto/ibex/<domain>/v1/` with ADR when inventing a new domain |

Contract inventory may grow with the redesigned roadmap. Prefer extending existing packages over inventing parallel RPCs; record breaking changes with `buf breaking` + ADR.
