# Runbook: Credential rotation (P1/P2)

**Scope.** Shared service credentials and the session-JWT signing key in the
supported v1 profile:

- `IBEX_AUTH_LIFECYCLE_TOKEN` and `IBEX_AUTH_ISSUE_TOKEN` (plus per-org
  `IBEX_API_AUTH_CREDENTIALS` entries)
- `IBEX_CONTEXT_GRPC_SERVICE_TOKEN`
- `IBEX_WORKER_ENQUEUE_API_TOKEN` and `IBEX_WORKER_ENQUEUE_CLAIM_KEY`
- `IBEX_MEMORY_API_TOKEN`, scoped `IBEX_CONTEXT_MEMORY_CREDENTIALS` and
  `IBEX_WORKER_MEMORY_CREDENTIALS` entries (legacy env mode), bootstrap-managed
  per-agent sealed rows in `ibex_core.agent_memory_credentials`, and the
  dedicated `IBEX_MEMORY_CREDENTIAL_KEY` / `IBEX_MEMORY_CREDENTIAL_KEY_ID`
  (ADR-0108)
- JWT signing keys (`JWT_PRIVATE_KEY_PEM` / `JWT_PRIVATE_KEY_FILE` on Auth;
  `DASHBOARD_JWT_PUBLIC_KEYS_PEM` / `DASHBOARD_JWT_PUBLIC_KEYS_FILE` and
  `JWT_KEY_ID` on the API)

**Model and hard rule.** Every credential has **exactly one active value**.
Rotation is a coordinated **recreation** of every holder container with the
updated configuration together; there is no overlap window and no previous-value
grace period. The old value is invalid immediately after the new value takes
effect. A partial rollout rejects requests until every holder is on the same
value.

**Applying updated environment values.** Changing an env file does not update a
running container. In the supported v1 profile, run `make v1-up`
(`Makefile:187-247`): its Compose `up -d` recreates containers whose
configuration changed. Plain `docker compose restart` does **not** apply env
changes and leaves the old credential active; do not use it for credential
rotation. Other deployments must recreate the affected containers through their
deployment tooling with the updated configuration.

**Mounted file secrets.** Replacing the contents of a Compose file secret does
not change Compose service configuration, so `make v1-up` alone does not
recreate a container for a file-content change. The v1 profile's JWT keys are
mounted this way: `infra/compose/v1-single-node/secrets/jwt_private.pem` and
`jwt_public.pem` are mounted as `/run/secrets/jwt_private.pem` and
`/run/secrets/jwt_public.pem` (`infra/compose/v1-single-node/compose.yml`:351,459,763-766).
The v1 Makefile has change markers for `redis.conf` and TLS certificates, not
for the JWT key files. For mounted JWT key files in the supported v1 profile,
stop the profile with `make v1-down` (volumes preserved), replace both key
files, then run `make v1-up` to create fresh containers. `make v1-secrets`
alone preserves an existing valid matching pair and does not rotate it.
`infra/scripts/gen-v1-secrets.sh --force` regenerates both RSA keypairs (JWT
and policy-signing) and the other generated secrets, except the explicitly
preserved `IBEX_CREDENTIALS_MASTER_KEY`, `IBEX_MEMORY_CREDENTIAL_KEY`,
`PGBACKREST_REPO1_CIPHER_PASS`, and `IBEX_V1_BOOTSTRAP_DIR` private bootstrap
directory; it still does not rotate
the TLS CA or valid leaves (`infra/scripts/gen-v1-secrets.sh`:302-358,905). Do
not use it as a JWT-only rotation. Other deployments must explicitly
force-recreate Auth and API through their deployment tooling after replacing
the files.

**Compromise rule.** If rotation is triggered by suspected compromise of a
credential or signing key, never restore the previous value or key during
rollback or recovery. Issue a fresh replacement and complete the coordinated
update for every holder; restoring a leaked value can reactivate the exposure.
The rollback steps in each section apply only to a planned rotation of an
uncompromised old value.

**Out of scope.** The policy-snapshot signing keyset is distinct
(`IBEX_AUTH_POLICY_SIGNING_KEY_PEM` / `_FILE`,
`IBEX_AUTH_POLICY_SIGNING_KEY_ID`, `IBEX_AUTH_POLICY_EPOCH`,
`IBEX_PROXY_POLICY_PUBLIC_KEYS_FILE`, `IBEX_PROXY_POLICY_MIN_EPOCH`,
`IBEX_PROXY_POLICY_REVOKED_KEY_IDS`) and is not covered here. Context assembly
is a co-verifier of the same public key set (`policy_public_keys.json` mounted as
`IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE`, `IBEX_CONTEXT_POLICY_MIN_EPOCH`,
`IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS`, `IBEX_CONTEXT_POLICY_PUBLIC_KEYS`);
rotating the signing key or revoking a key id requires recreating both the
proxy and context containers together, from a coordinated `IBEX_ENV=staging`
or `production` configuration. Live key-revocation propagation is not claimed;
policy-keyset rotation remains out of scope here. Per-org AuthService
credentials (`ibex_core.service_credentials`, `IBEX_API_AUTH_CREDENTIALS`) and
scoped memory lookup (`IBEX_CONTEXT_MEMORY_CREDENTIALS`) and worker extraction
writes (`IBEX_WORKER_MEMORY_CREDENTIALS`) and bootstrap-managed per-agent
`memory-agent-service` `service_token` rows are in scope below (ADR-0103);
hosted/HA remains out of scope.

## Preflight

1. List every holder of the credential in the deployment before changing
   anything. The sections below name the shipped holders; a deployment can add
   consumers, so check the rendered environment and secret mounts too.
2. Pick a maintenance window or accept a short coordinated failure window.
   Rotation does not require a full cluster restart, but it does require
   recreating every holder container of the affected credential with the
   updated configuration. In the supported v1 profile this is `make v1-up` for
   env-backed values; mounted file secrets (including the profile's JWT key
   files) need the explicit stop/replace/start path below because a file-content
   change alone does not make `make v1-up` recreate containers. Plain
   `docker compose restart` does not apply env changes.
3. Update secrets through the deployment secret store or a mode-`0600` env file;
   never put secret values in shell arguments, logs, tickets, or terminal
   history, and never print `.env` or PEM files.
4. Do not use `infra/scripts/gen-v1-secrets.sh --force` as a targeted
   single-credential rotation. It rewrites the profile `.env` and regenerates
   all generated secrets and both RSA keypairs (JWT and policy-signing), while
   preserving only the values it explicitly protects (the credentials master
   key, the memory credential sealing key, the repository passphrase, and
   `IBEX_V1_BOOTSTRAP_DIR` / the private bootstrap directory;
   `infra/scripts/gen-v1-secrets.sh`:330-353). It does not
   rotate the TLS CA or leaves. Rotate only the value you intend to change.

## 1. Per-org AuthService credentials

`IBEX_AUTH_LIFECYCLE_TOKEN` authenticates `ValidateOperatorSession`,
`RevokeOperatorSession`, `ConsumeStepUp`, and `CreateSessionStepUpToken` (added
by ADR-0107); `IBEX_AUTH_ISSUE_TOKEN` authenticates `IssueOperatorSession` only.
Since ADR-0103 the values are held
by the **API** and the **bootstrap one-shot** only; AuthService does not receive
the plaintext (`services/auth/internal/config/config.go` no longer reads them).
Bootstrap stores their SHA-256 digests as the organization's `auth_lifecycle`
and `auth_issue` rows in `ibex_core.service_credentials` (migration
`000082`; `bootstrap_upsert_service_credential`). `requiresAuthServiceToken`
and the static token comparison were removed from AuthService; the interceptor
validates `x-ibex-service-token` through
`auth_find_service_credential_by_hash`, requires `x-ibex-expected-org` on all
five service-path methods, and binds the credential's org and purpose to the
call. The API selects an org-specific pair from `IBEX_API_AUTH_CREDENTIALS` when
the map is non-empty; that map is exact-org-only and ignores the legacy env
pair (startup warns naming only the env vars). The legacy env pair is the
bootstrap-org compatibility path only when the map is empty, and is also
bound to one org by its row.

Holders in the supported v1 profile: API (`IBEX_AUTH_LIFECYCLE_TOKEN`,
`IBEX_AUTH_ISSUE_TOKEN`, optional `IBEX_API_AUTH_CREDENTIALS`;
`services/api/app/config.py`, `app/auth/session_refresh.py`, `app/routers/session.py`,
`app/step_up.py`, `app/operator_session_auth.py`) and bootstrap (same two values;
`infra/compose/v1-single-node/compose.yml`). The Auth container no longer
receives either value. Auth does not wait for `bootstrap`: it validates each
credential by digest lookup and fails closed until bootstrap has written the
row, so bootstrap must seed before operator-session calls are served.

Procedure:

1. Generate two new distinct values of at least 32 bytes (the profile generator
   uses 32 random bytes as hex). Each value must differ from the other and from
   every other org's credential.
2. Update `IBEX_AUTH_LIFECYCLE_TOKEN` and `IBEX_AUTH_ISSUE_TOKEN` for the
   bootstrap org in the profile `.env`, and update any matching
   `IBEX_API_AUTH_CREDENTIALS` entry for the API. For another org, run the
   bootstrap one-shot with that org's slug and its own pair, and add that pair's
   exact values to `IBEX_API_AUTH_CREDENTIALS` — never reuse one pair across
   orgs (`bootstrap_upsert_service_credential` returns `hash_conflict`).
3. In the supported v1 profile run `make v1-up` after changing the profile
   `.env`; bootstrap recreates and replaces the stored digest, and the auth and
   API containers recreate with the new configuration. Plain
   `docker compose restart` does not apply env changes. Other deployments must
   run the bootstrap seed/reconcile and recreate Auth + API through their
   deployment tooling. Rotation is an atomic replace of the single active row
   per `(org, purpose)`; there is no overlap window.
4. Verify operator session login, refresh, `/me`, logout, and step-up flows;
   confirm the old value is rejected (`UNAUTHENTICATED`/`PermissionDenied` on the
   Auth gRPC path or the API's session error) and neither value appears in
   logs. With a non-empty `IBEX_API_AUTH_CREDENTIALS` map, an org absent from it
   fails closed with a generic invalid-session refusal and never uses the
   legacy bootstrap-org pair; the legacy pair is used only when the map is
   empty. Removing a pair from the map now fails that org, so include every
   served org.

Revocation: set the row's `is_revoked = true` / `revoked_at = now()` through an
authorized database maintenance action or replace the value with a fresh one;
the lookup returns active non-revoked rows only, and replacing a revoked value
with a new digest is allowed while the revoked value itself is never
reactivated. Suspending the organization also makes its credentials ineligible.
Use a fresh value on suspected compromise; never restore a leaked value.

Rollback: for a planned rotation of an uncompromised old value, restore the
previous pair on bootstrap and API (and the `IBEX_API_AUTH_CREDENTIALS` entry),
rerun bootstrap to write the previous digest, and recreate the affected
containers together with the updated configuration (`make v1-up` in the
supported v1 profile; plain Compose restart does not apply env changes). A
partial rollback leaves one holder on a value the AuthService no longer accepts.
If rotation was triggered by suspected compromise, never restore the previous
pair; issue fresh values and complete the coordinated update.

## 2. Context gRPC service token

`IBEX_CONTEXT_GRPC_SERVICE_TOKEN` is the shared caller credential for the
proxy → context assembly gRPC hop. It is required when context is enabled and
the target is set, must be 32–512 characters of `[A-Za-z0-9_-]`, and must differ
from `IBEX_CONTEXT_MEMORY_API_TOKEN` (`services/context/app/grpc_auth.py`:11-85;
`services/context/app/server.py`:315-335;
`services/proxy/internal/config/config_validate.go`:328-334). Holders: proxy
(`services/proxy/internal/config/env_config.go`:32) and context server
(`services/context/app/config.py`:104). The hop is loopback-only plaintext
(`127.0.0.1` or `::1`); outside development the proxy requires the explicit
`IBEX_CONTEXT_COLOCATED=true` opt-in (shared network namespace), which never
relaxes the loopback-target rule or bypasses caller-token authentication, and
there is no TLS or bypass flag (ADR-0096/ADR-0097 §4;
`services/proxy/internal/config/config_validate.go`:335-360).

Procedure:

1. Generate a new value matching the allowed shape, distinct from the memory
   token.
2. Update `IBEX_CONTEXT_GRPC_SERVICE_TOKEN` on both proxy and context.
3. Recreate the proxy and context containers together with the updated
   configuration. In the supported v1 profile, run `make v1-up` after changing
   the profile `.env`; plain `docker compose restart` does not apply env
   changes. Other deployments must recreate the affected containers through
   their deployment tooling. A mismatch is `UNAUTHENTICATED`; the proxy degrades
   to directive-only and its startup probe can fail, so do not leave one side
   on the old value.
4. Verify a chat request with context enabled succeeds and context assembly
   advances; check the proxy startup log does not report a caller-auth probe
   failure.

Rollback: for a planned rotation of an uncompromised old value, restore the
previous token on both proxy and context, then recreate both containers together
with the updated configuration (`make v1-up` in the supported v1 profile; plain
Compose restart does not apply env changes). If the rotation was triggered by
suspected compromise, never restore the previous token; issue a fresh token and
complete the coordinated update. Because the hop is plaintext, confirm it
remains loopback-only before and after rotation.

## 3. Worker enqueue bearer and claim key

`IBEX_WORKER_ENQUEUE_API_TOKEN` is the static bearer for the proxy → worker
extraction-enqueue HTTP surface. `IBEX_WORKER_ENQUEUE_CLAIM_KEY` is the HMAC
key for the `x-ibex-claim` tenant claim. The claim key must differ from the
bearer (`services/proxy/internal/config/config_validate.go`:60-68;
`services/worker/app/enqueue_http.py`:104-114). Holders: proxy
(`services/proxy/internal/config/env_config.go`:94-95;
`services/proxy/internal/extractionenqueue/client.go`) and worker
(`services/worker/app/config.py`:219-225;
`services/worker/app/enqueue_http.py`:186-213). The worker accepts exactly one
claim key, with no grace period; a claim signed with the previous key is
rejected (`claim_invalid`, HTTP 403).

Procedure:

1. Generate a new bearer and a new claim key, ensuring the two values differ.
2. Update both values on proxy and worker together.
3. Recreate the proxy and worker containers together with the updated
   configuration. In the supported v1 profile, run `make v1-up` after changing
   the profile `.env`; plain `docker compose restart` does not apply env
   changes. Other deployments must recreate the affected containers through
   their deployment tooling. Claims already in flight were signed with the old
   key and can be rejected until the producer switches; the claim TTL is 60
   seconds, and there is no overlap acceptance.
4. Verify proxy and worker readiness, then verify a new enqueue succeeds. A
   stale claim is rejected with `claim_invalid`, and a wrong bearer is rejected
   with HTTP 401.

Rollback: for a planned rotation of an uncompromised old value, restore the
previous bearer and claim key on both proxy and worker, then recreate both
containers together with the updated configuration (`make v1-up` in the
supported v1 profile; plain Compose restart does not apply env changes); there
is no old-key fallback. If the rotation was triggered by suspected compromise,
never restore the previous values; issue a fresh bearer and claim key and
complete the coordinated update.

## 4. Memory service and scoped agent credentials

`IBEX_MEMORY_API_TOKEN` is a PAT-shaped (`ibex_pat_<uuid>_<secret>`) service
credential with `MemoryRead|MemoryWrite`. Auth bootstrap stores only its
Argon2id hash in the organization's managed `service_token` row; updating the
row replaces the hash and prefix, so the previous value is invalid immediately
(`services/auth/internal/bootstrap/bootstrap.go`:640-690; definer
`bootstrap_upsert_service_token` in
`infra/migrations/postgres/000069_bootstrap_definers.up.sql`:458-600). Memory
validates the bearer through AuthService `ValidateToken`
(`services/memory/app/deps.py`:70-89). Holders: the Auth bootstrap one-shot
(`/usr/local/bin/ibex-bootstrap`, Compose service `bootstrap`), and — only in
legacy `env` credential mode — context (`IBEX_CONTEXT_MEMORY_API_TOKEN`) and
worker (`IBEX_WORKER_MEMORY_API_TOKEN`). In the v1-single-node profile context
and worker use `db` credential mode (ADR-0108) and no longer receive
`IBEX_MEMORY_API_TOKEN`; bootstrap still reconciles the legacy `memory-service`
row.

Scoped per-org/per-agent credentials are the v1 default in `db` mode (sealed
rows in `ibex_core.agent_memory_credentials`, resolved by
`lookup_agent_memory_credential`; see §4b). In legacy `env` mode they are
optional in context (`IBEX_CONTEXT_MEMORY_CREDENTIALS`, strict JSON list of
`(org_id, agent_id, token)`; ADR-0103) and worker
(`IBEX_WORKER_MEMORY_CREDENTIALS`). They are selected by exact `(org, agent)`. A non-empty map
is exact-key-only: an unmapped pair never falls back to the legacy token, even
when the legacy token is configured, and fails locally with branch detail
`memory_credential_unavailable` before any HTTP call. The legacy token is used
only when the map is empty or absent. The
management API creates agent-bound tokens (`POST /v1/tokens` with `agent_id` and
memory permissions) and returns the plaintext once; memory validates them and
refuses a different agent with `AGENT_NOT_AUTHORIZED` and a different org with
`ORG_MISMATCH`. Archiving or soft-deleting an agent revokes all tokens bound to
that `(org, agent)` in the same transaction; reactivation does not resurrect
them. Worker extraction writes select the same exact per-agent token from
`IBEX_WORKER_MEMORY_CREDENTIALS` (a non-empty map is exact-key-only and ignores
the legacy worker token; the legacy worker token is used only when the map is
empty), so rotate both maps together and include every served key; removing a
pair from a map now fails that pair.

Procedure:

1. Generate a new PAT-shaped value. It must not share a prefix with another
   organization's token.
2. Update `IBEX_MEMORY_API_TOKEN` in the deployment secret/env and update every
   consumer that receives a copy. In the v1-single-node profile, context and
   worker run in `db` credential mode and do not receive this legacy token; stop
   the profile before changing the value, then run `make v1-up` so the bootstrap
   one-shot reconciles the hashed row (any legacy env-mode consumer must be
   recreated with the new value). For other deployments, re-run the bootstrap one-shot with the new
   value and recreate the context and worker containers together with the
   updated configuration through deployment tooling; plain `docker compose
   restart` does not apply env changes.
3. Verify the bootstrap summary reports the memory token row updated (it never
   prints the value), and verify memory read/write through context and worker
   succeeds. The previous token must fail with HTTP 401. A revoked managed row
   is never reactivated by bootstrap, and a fresh PAT-shaped value alone does
   not clear the `revoked_refused` outcome: `bootstrap_upsert_service_token`
   selects the organization's existing managed `service_token` /
   `memory-service` row and returns `revoked_refused` before any update or
   insert (`infra/migrations/postgres/000069_bootstrap_definers.up.sql`:545-574;
   `services/auth/internal/bootstrap/bootstrap.go`:640-690). An authorized
   operator/database recovery process must resolve the revoked managed row
   before bootstrap is retried; see "Recovering a revoked managed
   memory-service row" below. After that process, retry bootstrap with the
   fresh PAT-shaped value.

### Recovering a revoked managed memory-service row

`bootstrap_upsert_service_token` refuses an organization whose
`ibex_core.tokens` row with `type = 'service_token'` and
`name = 'memory-service'` is revoked, whatever value is supplied. Recovery is an
explicit database action, not a token rotation:

1. Take a verified database backup with `make v1-backup` (or the deployment's
   backup tooling) before deleting anything.
2. As the deployment's database owner, confirm there is exactly one managed row
   for the organization and that it is revoked:
   `SELECT id, org_id, is_revoked FROM ibex_core.tokens WHERE org_id = '<org-id>'::uuid AND type = 'service_token' AND name = 'memory-service';`
3. If that is the only row and `is_revoked` is true, delete it by id:
   `DELETE FROM ibex_core.tokens WHERE id = '<row-id>'::uuid AND is_revoked;`
4. Rerun the profile with a fresh `IBEX_MEMORY_API_TOKEN` (`make v1-up`):
   bootstrap inserts a new managed row for the organization.

Never clear `is_revoked` on the row: that reactivates a credential the operator
revoked. Deleting the revoked row discards the old grant and lets bootstrap mint
a new one.

Rollback: for a planned rotation of an uncompromised old value, restore the
previous value on the bootstrap input and consumers, re-run bootstrap to write
the previous hash back, and recreate the context and worker containers together
with the updated configuration (`make v1-up` in the supported v1 profile; plain
Compose restart does not apply env changes). If the row was revoked, rollback
by restoring the previous value is refused, and a fresh PAT-shaped value alone
does not recover it: resolve the revoked managed row through the authorized
recovery process before retrying bootstrap with a fresh PAT-shaped value. If
the rotation was triggered by suspected compromise, never restore the previous
value; issue a fresh PAT-shaped value and complete the coordinated update.

Legacy env-mode scoped credential rotation (per-org/per-agent,
`IBEX_CONTEXT_MEMORY_CREDENTIALS` and `IBEX_WORKER_MEMORY_CREDENTIALS`; not the
v1 default — see §4b for the DB-distributed flow):

1. Mint a fresh PAT-shaped, agent-bound token for the target `(org_id, agent_id)`.
   For a token issued directly through the management API, use `POST /v1/tokens`
   with `agent_id` and `MemoryRead|MemoryWrite`; the plaintext is returned once
   and never logged. For a bootstrap-managed pair (`memory-agent-service`,
   `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`), do **not** use `POST /v1/tokens`: that
   creates a PAT row holding the token prefix, and bootstrap then refuses the
   managed row with `prefix_conflict`. Generate the fresh value with
   `infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID` instead.
2. Add the new `{org_id, agent_id, token}` entry to the deployment env (or
   replace the existing entry for that key) in **every** map that holds the old
   token: `IBEX_CONTEXT_MEMORY_CREDENTIALS` for reads and
   `IBEX_WORKER_MEMORY_CREDENTIALS` for extraction writes. When the old token is
   bootstrap-managed, also replace its `{org_id, agent_id, token}` entry in
   `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` for rotation (or remove it for
   revocation) before step 3. Leaving the old entry makes the next bootstrap
   run return `revoked_refused` and blocks profile start. Do not revoke a token
   that any consumer still selects; both consumers must be updated before step
   3. Then recreate context and worker with `make v1-up` after changing `.env`.
   The legacy `IBEX_CONTEXT_MEMORY_API_TOKEN` / `IBEX_WORKER_MEMORY_API_TOKEN`
   values are not changed unless the bootstrap default token itself is being
   rotated; with a non-empty map they are ignored (startup warns naming only the
   env vars), and they are used only when the map is empty. An exported `IBEX_CONTEXT_MEMORY_CREDENTIALS` or
   `IBEX_WORKER_MEMORY_CREDENTIALS` in the operator shell overrides `.env` in
   Compose: `unset` both (or start from a clean shell) before `make v1-up`.
3. For a token issued directly through the management API, revoke the previous
   agent-bound token only after both consumers are updated (or let agent
   archive/delete revoke all agent tokens). For a bootstrap-managed pair, do
   **not** revoke the managed row after the in-place rotation: rerunning
   bootstrap in step 2 updated that same row's hash and prefix, which already
   invalidated the old bearer, and revoking the row would revoke the new token
   and make the next bootstrap fail with `revoked_refused`. Verify the new
   token resolves only the target org/agent: a token for another agent is
   `AGENT_NOT_AUTHORIZED` and another org is `ORG_MISMATCH`/401. A missing map
   key with a non-empty map reports `memory_credential_unavailable` (context)
   or `MemoryCredentialUnavailable` before the HTTP request (worker), even when
   a legacy token is configured; the legacy token is used only when the map is
   empty. Removing a pair from a map now fails that pair, so include every
   served key.

Rollback for a planned API-issued-token rotation, before step 3 revokes the
previous token, restores the previous map entry and recreates context and
worker. For a bootstrap-managed pair, bootstrap overwrote the row's hash/prefix
in place, so roll back by restoring the previous entry in all three maps and
rerunning bootstrap. After revocation the old token stays revoked, so restoring
its map entry cannot restore access: mint a fresh token and update the map
instead. Never restore a value on suspected compromise.

Verification commands for the scoped-credential proof tests:

```sh
POSTGRES_TEST_DSN='postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable' \
  go test -count=1 -tags=integration -run 'TestServiceCredential' ./services/auth/
cd services/context && .venv/bin/pytest tests/test_memory_credentials_http.py -q
```

### Bootstrap-managed per-agent memory tokens (`memory-agent-service`)

`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` is a strict JSON list
`[{"org_id","agent_id","token"}]` reconciled by bootstrap on every rerun
(`bootstrap_upsert_agent_memory_token`, migration `000103`; originally
`bootstrap_upsert_agent_service_token` in migration `000088`; ADR-0108). Each
entry writes one `type = 'service_token'` / `name = 'memory-agent-service'` row
bound to that `agent_id` in the bootstrapped organization, `user_id` NULL,
permissions 3 (`MemoryRead|MemoryWrite`), and seals the token into
`ibex_core.agent_memory_credentials` under `IBEX_MEMORY_CREDENTIAL_KEY`. Entries
are only for the bootstrapped organization; a first run with a non-empty map is
refused because the organization id does not exist yet. A row for an archived or
soft-deleted agent is non-fatally skipped (`agent_inactive`, and the definer
revokes/deletes its managed rows). A paused or suspended agent is also skipped
non-fatally (`agent_inactive`) without revoking or deleting: it keeps its
managed token and sealed row, and lookup still returns zero rows until
reactivation. An agent that is not in that organization is refused
(`agent_invalid`), and a revoked `memory-agent-service` row is refused
(`revoked_refused`) until an operator explicitly deletes it, except the
auto-minted default agent, which is skipped instead (see "Auto-minted default
agent"). These are the definer outcome names; the CLI maps them to
operator-facing errors that name the entry index or agent (never the token).

Issue: run `infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID` once per
agent. Its stdout is the secret JSON entry; write it directly into
`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`, then rerun `make v1-up` so bootstrap
reconciles the row and seals the credential. In the v1 profile's `db` mode
context and worker resolve the sealed row and need no token maps; the legacy env
mode copies the same values into `IBEX_CONTEXT_MEMORY_CREDENTIALS` and
`IBEX_WORKER_MEMORY_CREDENTIALS` and recreates those containers. Rotation:
generate a fresh entry for the same `(org_id, agent_id)`, replace it in
`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` (and the env-mode consumer maps if used),
and rerun; the definer updates the same row with the new hash/prefix and
bootstrap re-seals, so the old token stops validating immediately. The legacy
`memory-service` row is unchanged.

**Removal is not revocation.** Deleting an entry from
`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` stops future reconciliation and does **not**
revoke the database row (and does not delete its sealed row while the agent
remains active); removing it from a consumer map only stops that caller
selecting it. Default-agent exception: removing the default agent's entry makes
the next bootstrap auto-mint a fresh token and replace the active managed row's
hash/prefix, which invalidates the previous bearer (including any legacy
env-mode consumers still holding it). To disable a managed token, revoke the
token/row explicitly
through the API or archive/delete the agent (which revokes all agent-bound tokens
in the same transaction; the next bootstrap sweep deletes the sealed row). When
revoking a bootstrap-managed token, remove the affected
`{org_id, agent_id, token}` entry from `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`
(and update any env-mode consumer maps) before the next `make v1-up`: leaving
the old entry makes the next bootstrap run return `revoked_refused` and blocks
profile start.

Recovery for a revoked `memory-agent-service` row: take a verified backup, then
inspect ALL managed rows for that `(org_id, agent_id)`:

```sql
SELECT id, is_revoked FROM ibex_core.tokens
WHERE org_id = '<org-id>'::uuid
  AND agent_id = '<agent-id>'::uuid
  AND type = 'service_token'
  AND name = 'memory-agent-service';
```

Delete EVERY revoked duplicate by id before retrying bootstrap: deleting only
one revoked row can leave another revoked duplicate that bootstrap selects and
refuses. Remove the old `{org_id, agent_id, token}` entry from
`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` and retry bootstrap with a fresh token entry
(generate it with `gen-v1-memory-credential.sh`; do not create it through the
API). In `db` mode context and worker resolve the newly sealed row directly; in
legacy env mode, also add that same fresh entry to both
`IBEX_CONTEXT_MEMORY_CREDENTIALS` and `IBEX_WORKER_MEMORY_CREDENTIALS` before
recreating those containers, otherwise the consumers keep selecting the revoked
token from their maps. Never clear `is_revoked`. Deleting every revoked row
recovers the insertion path for that `(org, agent)`.

## 4b. DB-distributed per-agent credentials and sealing key (ADR-0108)

**Model.** In the v1 profile context and worker run with
`IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE=db` and
`IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE=db`. Bootstrap seals each
`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` entry (and, when the sealing key is
configured, auto-mints and seals the default agent if the map has no entry for
it) into `ibex_core.agent_memory_credentials` under
`IBEX_MEMORY_CREDENTIAL_KEY` / `IBEX_MEMORY_CREDENTIAL_KEY_ID` (migration
`000103`). Context resolves the exact `(org, agent)` row as the `ibex_context`
login; worker resolves it as `ibex_worker`; both unwrap and open the sealed PAT
with the same key and fail closed with a generic unavailable outcome on a miss,
key-id mismatch, tamper, or ambiguity. There is no env/legacy fallback in `db`
mode, and a non-empty env credential map or legacy token is refused at startup.
The key is separate from `IBEX_CREDENTIALS_MASTER_KEY` (provider keys,
Auth-only) and is held only by bootstrap, context, and worker.

### Per-agent token rotation (re-seal)

1. Generate a fresh PAT-shaped entry for the target `(org_id, agent_id)` with
   `infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID`. Do **not** use
   `POST /v1/tokens` for a bootstrap-managed pair: its PAT row would collide
   with the managed prefix and bootstrap would refuse it (`prefix_conflict`).
   Never paste the token into tickets, logs, or terminal history.
2. Replace that agent's `{org_id, agent_id, token}` entry in
   `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` in `.env` (the map is the only place the
   plaintext is stored). Do not add it to `IBEX_CONTEXT_MEMORY_CREDENTIALS` or
   `IBEX_WORKER_MEMORY_CREDENTIALS`: those are legacy `env`-mode only and are
   refused in `db` mode.
3. Rerun bootstrap (`make v1-up`, or rerun the bootstrap one-shot). Bootstrap
   updates the managed `memory-agent-service` row's hash/prefix in place and
   re-seals the credential, so the old token stops validating immediately and
   the sealed row now opens only the new token. Do not revoke the managed row
   after this step: revoking it would revoke the new token and make the next
   bootstrap fail with `revoked_refused`.
4. Verify the new token resolves for the target org/agent and the old bearer is
   refused (401); a token for another agent/org stays refused
   (`AGENT_NOT_AUTHORIZED` / `ORG_MISMATCH`).

Rollback for a planned rotation of an uncompromised value: restore the previous
entry in `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` and rerun bootstrap, which re-seals
the previous token. After a revocation the old token stays revoked; mint a
fresh token instead. Never restore a value on suspected compromise.

### Auto-minted default agent

When `IBEX_MEMORY_CREDENTIAL_KEY` is configured, a bootstrap run with no map
entry for the default agent mints a fresh PAT-shaped token in-process, seals it,
and writes the managed row. The plaintext is never displayed: the sealed row is
the only copy and context/worker open it directly. If the operator later adds an
explicit entry for the default agent, the map entry replaces the auto-minted one
on the next run. Removing the default agent's entry is not neutral: the next
bootstrap auto-mints again and replaces the active managed row's hash/prefix,
invalidating the previous bearer including env-mode consumers.

Revoked-row exception: if the default agent's managed `memory-agent-service`
row is revoked, auto-mint receives `revoked_refused` and skips the entry.
Bootstrap still succeeds and the summary counts it as skipped; the default
agent gets no usable sealed credential until the revoked row is recovered. See
"Recovery for a revoked `memory-agent-service` row" above for the backup,
delete-every-revoked-duplicate, and fresh-entry steps.

### Archive/delete revocation and sweep

Archiving or deleting an agent revokes every token bound to that
`(org_id, agent_id)` in the existing lifecycle transaction. The next bootstrap
run runs `bootstrap_reconcile_agent_memory_credentials`, which revokes any
remaining active managed token for a missing, foreign, soft-deleted, or
archived agent and deletes sealed rows not backed by an active managed token for
an active, paused, or suspended agent in an active organization. Paused and
suspended agents keep their managed token and sealed row, and lookups return
zero rows until reactivation. Bootstrap also refuses to write a sealed row for
an inactive agent (`agent_inactive`, non-fatal for a map entry). Removing an entry
for an active agent from `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` does **not** revoke
its row (revoke explicitly or archive/delete the agent; the default agent is the
auto-mint exception above). Recovery of a revoked
managed `memory-agent-service` row still requires deleting every revoked
duplicate for that `(org, agent)` (verified backup first), then rerunning
bootstrap with a fresh entry.

### Sealing key backup, restore, and loss

- **Backup.** Back up `IBEX_MEMORY_CREDENTIAL_KEY` (and record its
  `IBEX_MEMORY_CREDENTIAL_KEY_ID`) separately from the database, in the same
  secret store as the database backup, and restrict access. `bash
  infra/scripts/gen-v1-secrets.sh --force` preserves the key; there is no
  in-repo recovery step. A database backup without the key cannot open its
  sealed rows.
- **Restore.** Restore the database and the key together. `bash
  infra/scripts/gen-v1-secrets.sh --force` must not have discarded the key (it preserves it); if the key was
  rotated after the snapshot, a restore that expects the old key needs the old
  key value present in `.env` and in bootstrap/context/worker, or rerun bootstrap
  under the current key to re-seal.
- **Loss.** A lost key makes every sealed row undecryptable and DB lookup fails
  closed (generic `memory_credential_unavailable` / `MemoryCredentialUnavailable`,
  no fallback). Recovery is a re-seal event: generate a new key/key-id
  (`make v1-secrets` fills an empty key; set `IBEX_MEMORY_CREDENTIAL_KEY_ID` to
  a new id if you use one), keep every desired token entry in
  `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`, rerun bootstrap so every row is re-sealed
  under the new key, then recreate context and worker with the new key. Compare
  the active rows in `ibex_core.agent_memory_credentials` with the map first
  (same query as "Rotate the key") and add a fresh entry for every active agent
  missing one; any agent not represented in the map or auto-minted default will
  have no usable sealed row until re-added.
- **Rotate the key.** Before rotating, compare the active sealed rows with the
  map so no agent is missed:

  ```sql
  SELECT org_id, agent_id, key_id
  FROM ibex_core.agent_memory_credentials
  ORDER BY org_id, agent_id;
  ```

  For every active agent row not named in `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`
  (the default agent is auto-minted and needs no entry), generate a fresh map
  entry with `infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID` and add
  it before rotating. Otherwise non-default active agents keep sealed rows under
  the old key and fail closed after the key change. Then put the new key (and a
  new key id, if used) into the operator env, rerun bootstrap to re-seal all
  managed entries and the auto-minted default agent, then recreate context and
  worker together with the new key. This is destructive: rows sealed under the
  old key are not readable with the new one until re-sealed. Suspected key
  compromise means rotate the key, re-seal, and rotate the per-agent tokens too
  (the old key + DB could have decrypted them).

**Honest boundary.** The sealed plaintext is recoverable by any holder of
`IBEX_MEMORY_CREDENTIAL_KEY`; anyone with the key plus database access, or a
compromised bootstrap/context/worker process, can decrypt every active agent
credential. Served scopes in `db` mode are app-level selection policy, not a
confidentiality boundary. Env mode remains available for narrower
compartmentalisation.

Verification for the DB path (proof branch):

```sh
(cd packages/ibex_credentials && .venv/bin/pytest tests/test_sealed.py tests/test_credential_store.py -q)
(cd services/context && .venv/bin/pytest tests/test_memory_credentials_db_config.py tests/test_memory_credentials_db_runtime.py tests/test_memory_credentials_db_http.py -q)
(cd services/worker && .venv/bin/pytest tests/unit/test_memory_credentials_db.py -q)
go test -count=1 ./packages/crypto/...
```

## 5. Session JWT signing key

Auth signs session/step-up JWTs with RS256 using
`JWT_PRIVATE_KEY_PEM` or `JWT_PRIVATE_KEY_FILE` (inline PEM wins; a set but
unreadable file fails startup) and emits `kid=v1` today
(`services/auth/internal/config/env_config.go`:33-39;
`services/auth/internal/config/pem_file_test.go`;
`services/auth/internal/sessionjwt/jwt.go`:82-98,408-410). Auth has no
session-JWT key-id environment override, and Auth's own token verification
(`Issuer.verifyToken`/`verifyRefreshToken`) uses only its single active public
key (`services/auth/internal/sessionjwt/jwt.go`:315-335).

The API configures verification with `DASHBOARD_JWT_PUBLIC_KEYS_PEM` or
`DASHBOARD_JWT_PUBLIC_KEYS_FILE` (inline wins; an unreadable or empty file
fails startup) and requires the token header `kid` to equal `JWT_KEY_ID`
(default `v1`, alias `IBEX_API_JWT_KEY_ID`)
(`services/api/app/config.py`:163-177,366-376). The API-local RS256 verifier
checks `kid == JWT_KEY_ID` and then tries each public key in a concatenated PEM
until a signature verifies (`services/api/app/session_stub.py`:151-185,326-338;
existing test `services/api/tests/unit/test_session_stub_rs256.py`:71-87). That
multi-PEM acceptance is not a supported previous-key grace mechanism. Outside
development, API session validation delegates to Auth
(`services/api/app/operator_session_auth.py`:77-91), so Auth's single active key
is authoritative. There is no supported previous-key grace window or keyset;
operators must **replace** the API public PEM with the single new public key
and must **not append old keys** as a grace mechanism. The supported
v1-single-node profile configures JWT keys **only** as mounted file secrets
(`JWT_PRIVATE_KEY_FILE=/run/secrets/jwt_private.pem` and
`DASHBOARD_JWT_PUBLIC_KEYS_FILE=/run/secrets/jwt_public.pem`); its `.env` does
not set or interpolate `JWT_PRIVATE_KEY_PEM` or
`DASHBOARD_JWT_PUBLIC_KEYS_PEM`. The inline PEM variables apply only to other
deployments whose container environment actually sets them.

Procedure:

1. Generate a new RSA keypair of **at least 2048 bits** for JWT signing
   (RS256 minimum; `engineering/adr/0010-cryptography-policy.md`:90). In the
   supported v1 profile, stop the profile first with `make v1-down` (volumes
   preserved), then **replace**
   `infra/compose/v1-single-node/secrets/jwt_private.pem` and
   `jwt_public.pem` with the single new keypair; do not append old public keys.
   For other deployments, update the configured key file, or—only where the
   container environment actually sets `JWT_PRIVATE_KEY_PEM` and
   `DASHBOARD_JWT_PUBLIC_KEYS_PEM`—update those env/deployment config values.
   Keep `JWT_KEY_ID` matching the `kid` Auth emits (`v1` today).
2. Recreate the Auth and API containers together so the new keys are loaded. In
   the supported v1 profile, run `make v1-up` after the `make v1-down` and file
   replacement above; that creates fresh containers, and `make v1-up` alone
   does not recreate containers on file-content changes. Do not set inline JWT
   PEM variables in the v1 profile `.env`; Auth and API load only the mounted
   files. For other deployments whose container environment sets inline PEM
   variables, update env/deployment config and recreate Auth and API through
   their own tooling (plain `docker compose restart` does not apply env
   changes). Other deployments using file mounts must explicitly
   force-recreate Auth and API after replacing the files. Existing access and
   refresh tokens signed with the previous key fail verification at Auth
   outside development; there is no supported grace window. Plan for operator
   sessions to require re-authentication.
3. Verify a new login issues tokens that refresh and authorize `/me`, and an
   old token is rejected. Confirm logs contain no key material.

Rollback: for a planned rotation of an uncompromised old key, restore the
previous private/public keypair on Auth and API; replace the API PEM rather
than appending old keys. For the supported v1 profile, stop with `make v1-down`
(volumes preserved), restore
`infra/compose/v1-single-node/secrets/jwt_private.pem` and `jwt_public.pem`,
then run `make v1-up` to create fresh containers; `make v1-up` alone does not
recreate containers on file-content changes, and inline JWT PEM variables in
the v1 profile `.env` are not supported. For other deployments whose container
environment sets inline PEM variables, restore env/deployment config and
recreate Auth and API through their own tooling (plain Compose restart does not
apply env changes); other deployments using file mounts must restore the files
and explicitly force-recreate Auth and API. Tokens issued under the new key
fail after rollback; tokens signed under the restored key can validate again if
not expired or revoked. If the rotation was triggered by suspected compromise,
never restore the previous key; issue a fresh keypair and complete the
coordinated update. Never append old keys as a grace workaround; there is no
supported previous-key grace contract.

## Evidence to keep

- Which credential was rotated, the holders updated, and the coordinated
  recreation window (never the secret values).
- Verification results: successful flow and rejection of the previous value.
- Any rejected requests during the recreation window and their duration.
- For the JWT signing key, confirmation that affected operator sessions were
  asked to re-authenticate.
