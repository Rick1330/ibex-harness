# Runbook: Credential rotation (P1/P2)

**Scope.** Shared service credentials and the session-JWT signing key in the
supported v1 profile:

- `IBEX_AUTH_LIFECYCLE_TOKEN` and `IBEX_AUTH_ISSUE_TOKEN`
- `IBEX_CONTEXT_GRPC_SERVICE_TOKEN`
- `IBEX_WORKER_ENQUEUE_API_TOKEN` and `IBEX_WORKER_ENQUEUE_CLAIM_KEY`
- `IBEX_MEMORY_API_TOKEN`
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
preserved `IBEX_CREDENTIALS_MASTER_KEY`, `PGBACKREST_REPO1_CIPHER_PASS`, and
`IBEX_V1_BOOTSTRAP_DIR` private bootstrap directory; it still does not rotate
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
policy-keyset rotation remains out of scope here. Per-org credential lookup,
S04 per-org identity, and S05 per-org lookup are deferred and out of scope.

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
   key, the repository passphrase, and `IBEX_V1_BOOTSTRAP_DIR` / the private
   bootstrap directory; `infra/scripts/gen-v1-secrets.sh`:330-353). It does not
   rotate the TLS CA or leaves. Rotate only the value you intend to change.

## 1. Auth lifecycle and issue tokens

`IBEX_AUTH_LIFECYCLE_TOKEN` authenticates `ValidateOperatorSession`,
`RevokeOperatorSession`, and `ConsumeStepUp`; `IBEX_AUTH_ISSUE_TOKEN`
authenticates `IssueOperatorSession` only. They are distinct credentials:
outside development, Auth requires both tokens when operator sessions are
enabled, which `requiresAuthServiceToken` defines as `TOTPEnabled ||
JWTPrivateKeyPEM != ""`, and refuses startup when either is missing or when
they are equal (`services/auth/internal/config/config.go`:93-104,212-217;
`services/auth/internal/grpc/authz.go`:39-61). Holders: Auth
(`services/auth/internal/config/env_config.go`:40-41) and API
(`services/api/app/config.py`:59-69; callers in
`services/api/app/auth/session_refresh.py`, `services/api/app/routers/session.py`,
and `services/api/app/step_up.py`).

Procedure:

1. Generate two new distinct values, one for each credential.
2. Update both values in Auth and API configuration together.
3. Recreate the Auth and API containers together with the updated configuration.
   In the supported v1 profile, run `make v1-up` after changing the profile
   `.env`; plain `docker compose restart` does not apply env changes. Other
   deployments must recreate the affected containers through their deployment
   tooling.
4. Verify operator session login, refresh, `/me`, logout, and step-up flows;
   confirm an old value is rejected (`UNAUTHENTICATED` on the Auth gRPC path or
   the API's session error) and that neither value appears in logs.

Rollback: for a planned rotation of an uncompromised old value, restore the
previous pair on both Auth and API, then recreate both containers together with
the updated configuration (`make v1-up` in the supported v1 profile; plain
Compose restart does not apply env changes). A partial rollback leaves one side
on a value the other rejects. If the rotation was triggered by suspected
compromise, never restore the previous pair; issue a fresh pair and complete the
coordinated update.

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

## 4. Memory service token

`IBEX_MEMORY_API_TOKEN` is a PAT-shaped (`ibex_pat_<uuid>_<secret>`) service
credential with `MemoryRead|MemoryWrite`. Auth bootstrap stores only its
Argon2id hash in the organization's managed `service_token` row; updating the
row replaces the hash and prefix, so the previous value is invalid immediately
(`services/auth/internal/bootstrap/bootstrap.go`:640-690; definer
`bootstrap_upsert_service_token` in
`infra/migrations/postgres/000069_bootstrap_definers.up.sql`:458-600). Memory
validates the bearer through AuthService `ValidateToken`
(`services/memory/app/deps.py`:70-89). Holders: the Auth bootstrap one-shot
(`/usr/local/bin/ibex-bootstrap`, Compose service `bootstrap`), context
(`IBEX_CONTEXT_MEMORY_API_TOKEN`), and worker (`IBEX_WORKER_MEMORY_API_TOKEN`);
the v1-single-node profile wires context and worker from the same
`IBEX_MEMORY_API_TOKEN` value (`infra/compose/v1-single-node/compose.yml`:309,609,649).

Procedure:

1. Generate a new PAT-shaped value. It must not share a prefix with another
   organization's token.
2. Update `IBEX_MEMORY_API_TOKEN` in the deployment secret/env and update every
   consumer that receives a copy. In the v1-single-node profile, stop the
   profile before changing the value, then run `make v1-up`: the bootstrap
   one-shot reconciles the hashed row and recreates context and worker with the
   new value. For other deployments, re-run the bootstrap one-shot with the new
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
   before bootstrap is retried; this runbook does not define that recovery
   procedure. After that process, retry bootstrap with the fresh PAT-shaped
   value.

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
