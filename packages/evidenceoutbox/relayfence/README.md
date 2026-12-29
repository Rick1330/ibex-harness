# `packages/evidenceoutbox/relayfence`

Shared PostgreSQL role-pinning and authoritative session fence checks for the evidence relay.

## Contract and ownership

This is a shared package, not a deployable process. Consumers must preserve its fail-closed
boundaries: every pooled connection assumes the least-privilege NOLOGIN role
`ibex_evidence_relay` via the PostgreSQL startup option, and `AssertRole` refuses a connection
that did not actually assume it. `SessionFenceChecker.CheckFence` returns `nil` only when the
authoritative session fence reports the row alive; tombstoned, stale, missing, malformed, and
unsupported fence identities fail closed, while database errors stay retryable.

The role-pinning helpers (`RoleName`, `PinRole`, `AssertRole`, `OpenDB`, pool limits `4`/`2`)
and session fence checker (`SessionResourceType`, `NewSessionFenceChecker`, `CheckFence`) were
extracted verbatim from `services/relay`; do not copy them back into a service. The checker
calls `ibex_core.evidence_outbox_check_session_fence` (SECURITY DEFINER helper from migration
`000047`) and continues to import `packages/evidenceoutbox` for `TombstoneFence` and its error
sentinels.

Status is **implemented in this repository** when source and tests are present; this README does
not claim hosted production readiness. Changes that alter the connection or fence contract
require an ADR, consumer updates, and fail-closed negative tests.

## Verification

From the repository root:

```bash
go vet ./packages/evidenceoutbox/relayfence/...
go test -race -count=1 ./packages/evidenceoutbox/relayfence/...
```
