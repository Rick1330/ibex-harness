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
Rotation is a coordinated restart that updates every holder together; there is
no overlap window and no previous-value grace period. The old value is invalid
immediately after the new value takes effect. A partial rollout rejects
requests until every holder is on the same value.

**Out of scope.** The policy-snapshot signing keyset is distinct
(`IBEX_AUTH_POLICY_SIGNING_KEY_PEM` / `_FILE`,
`IBEX_AUTH_POLICY_SIGNING_KEY_ID`, `IBEX_AUTH_POLICY_EPOCH`,
`IBEX_PROXY_POLICY_PUBLIC_KEYS_FILE`, `IBEX_PROXY_POLICY_MIN_EPOCH`) and is not
covered here. Per-org credential lookup, S04 per-org identity, and S05 per-org
lookup are deferred and out of scope.

## Preflight

1. List every holder of the credential in the deployment before changing
   anything. The sections below name the shipped holders; a deployment can add
   consumers, so check the rendered environment and secret mounts too.
2. Pick a maintenance window or accept a short coordinated failure window.
   Rotation does not require a full cluster restart, but it does require
   restarting every holder of the affected credential.
3. Update secrets through the deployment secret store or a mode-`0600` env file;
   never put secret values in shell arguments, logs, tickets, or terminal
   history, and never print `.env` or PEM files.
4. Do not use `infra/scripts/gen-v1-secrets.sh --force` as a targeted
   single-credential rotation. It rewrites the profile `.env` and regenerates
   all generated secrets and both RSA keypairs (JWT and policy-signing), while
   preserving only the values it explicitly protects (the credentials master
   key and pgBackRest cipher passphrase). Rotate only the value you intend to
   change.

## 1. Auth lifecycle and issue tokens

`IBEX_AUTH_LIFECYCLE_TOKEN` authenticates `ValidateOperatorSession`,
`RevokeOperatorSession`, and `ConsumeStepUp`; `IBEX_AUTH_ISSUE_TOKEN`
authenticates `IssueOperatorSession` only. They are distinct credentials and
Auth refuses startup when they are equal or missing outside development
(`services/auth/internal/config/config.go`:95-104;
`services/auth/internal/grpc/authz.go`:39-61). Holders: Auth
(`services/auth/internal/config/env_config.go`:40-41) and API
(`services/api/app/config.py`:59-69; callers in
`services/api/app/auth/session_refresh.py`, `services/api/app/routers/session.py`,
and `services/api/app/step_up.py`).

Procedure:

1. Generate two new distinct values, one for each credential.
2. Update both values in Auth and API configuration together.
3. Restart Auth and API together.
4. Verify operator session login, refresh, `/me`, logout, and step-up flows;
   confirm an old value is rejected (`UNAUTHENTICATED` on the Auth gRPC path or
   the API's session error) and that neither value appears in logs.

Rollback: restore the previous pair on both Auth and API and restart both
together. A partial rollback leaves one side on a value the other rejects.

## 2. Context gRPC service token

`IBEX_CONTEXT_GRPC_SERVICE_TOKEN` is the shared caller credential for the
proxy → context assembly gRPC hop. It is required when context is enabled and
the target is set, must be 32–512 characters of `[A-Za-z0-9_-]`, and must differ
from `IBEX_CONTEXT_MEMORY_API_TOKEN` (`services/context/app/grpc_auth.py`:11-85;
`services/context/app/server.py`:315-335;
`services/proxy/internal/config/config_validate.go`:328-334). Holders: proxy
(`services/proxy/internal/config/env_config.go`:32) and context server
(`services/context/app/config.py`:104). The hop is loopback-only plaintext
(`127.0.0.1` or `::1`) with no TLS or bypass flag (ADR-0096).

Procedure:

1. Generate a new value matching the allowed shape, distinct from the memory
   token.
2. Update `IBEX_CONTEXT_GRPC_SERVICE_TOKEN` on both proxy and context.
3. Restart proxy and context together. A mismatch is `UNAUTHENTICATED`; the
   proxy degrades to directive-only and its startup probe can fail, so do not
   leave one side on the old value.
4. Verify a chat request with context enabled succeeds and context assembly
   advances; check the proxy startup log does not report a caller-auth probe
   failure.

Rollback: restore the previous token on both proxy and context and restart
both together. Because the hop is plaintext, confirm it remains loopback-only
before and after rotation.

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
3. Restart proxy and worker together. Claims already in flight were signed
   with the old key and can be rejected until the producer switches; the claim
   TTL is 60 seconds, and there is no overlap acceptance.
4. Verify proxy and worker readiness, then verify a new enqueue succeeds. A
   stale claim is rejected with `claim_invalid`, and a wrong bearer is rejected
   with HTTP 401.

Rollback: restore the previous bearer and claim key on both proxy and worker
and restart both together; there is no old-key fallback.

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
   value and restart context and worker together.
3. Verify the bootstrap summary reports the memory token row updated (it never
   prints the value), and verify memory read/write through context and worker
   succeeds. The previous token must fail with HTTP 401. A revoked managed row
   is never reactivated by bootstrap; if bootstrap reports that refusal, issue
   a new row/token as its error directs.

Rollback: restore the previous value on the bootstrap input and consumers,
re-run bootstrap to write the previous hash back, and restart context and
worker together. If the row was revoked, rollback by restoring the old token is
refused; issue a new token instead.

## 5. Session JWT signing key

Auth signs session/step-up JWTs with RS256 using
`JWT_PRIVATE_KEY_PEM` or `JWT_PRIVATE_KEY_FILE` (inline PEM wins; a set but
unreadable file fails startup) and emits `kid=v1` today
(`services/auth/internal/config/env_config.go`:33-39;
`services/auth/internal/config/pem_file_test.go`;
`services/auth/internal/sessionjwt/jwt.go`:82-98,408-410). Auth has no
session-JWT key-id environment override. The API verifies with
`DASHBOARD_JWT_PUBLIC_KEYS_PEM` or `DASHBOARD_JWT_PUBLIC_KEYS_FILE` (inline wins;
an unreadable or empty file fails startup) and requires the token header `kid`
to equal `JWT_KEY_ID` (default `v1`, alias `IBEX_API_JWT_KEY_ID`)
(`services/api/app/config.py`:163-177,366-376;
`services/api/app/session_stub.py`:325-338). A concatenated public-key PEM may
contain multiple keys, but only the configured `kid` is accepted and there is no
previous-key grace window.

Procedure:

1. Generate a new RSA keypair. Put the private key in Auth's configured
   `JWT_PRIVATE_KEY_PEM`/`JWT_PRIVATE_KEY_FILE` and the public key in the API's
   configured `DASHBOARD_JWT_PUBLIC_KEYS_PEM`/`DASHBOARD_JWT_PUBLIC_KEYS_FILE`.
   Keep `JWT_KEY_ID` matching the `kid` Auth emits (`v1` today).
2. Restart Auth and API together. Existing access and refresh tokens signed
   with the previous key fail verification; there is no grace window. Plan for
   operator sessions to require re-authentication.
3. Verify a new login issues tokens that refresh and authorize `/me`, and an
   old token is rejected. Confirm logs contain no key material.

Rollback: restore the previous private/public keypair on Auth and API and
restart both together. Tokens issued under the new key fail after rollback;
tokens signed under the restored key can validate again if not expired or
revoked. Never keep both keypairs active as a grace workaround; the shipped
verifier does not support that contract.

## Evidence to keep

- Which credential was rotated, the holders updated, and the coordinated
  restart window (never the secret values).
- Verification results: successful flow and rejection of the previous value.
- Any rejected requests during the restart window and their duration.
- For the JWT signing key, confirmation that affected operator sessions were
  asked to re-authenticate.
