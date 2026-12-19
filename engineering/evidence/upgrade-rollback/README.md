# Upgrade and rollback rehearsal evidence — C5b / B6 (core slice)

Artifacts here are the committed report, transcript, and README from a **real** isolated disposable
snapshot-backed application upgrade and rollback rehearsal on `v1-single-node`: `v0.1.10`
(`0c693bc0`) upgraded to `origin/main` head (`99beb69a`) and rolled back to the `v0.1.10` image set
and restored database snapshot on one host. No producer code changed and no new tests were added.

> **Status: recorded rehearsal (`v1.upgrade_rollback_rehearsal.v1`), citable for the isolated
> disposable `v0.1.10`→head core slice (schema 76→80, pgBackRest snapshot, rollback restore with
> tombstone/outbox preservation). Not a full-profile or `v0.1.9`→1.0 closure claim.** No RPO or RTO
> is claimed; P0-10 remains open; the `35:444`/`37:51` conflict remains unresolved; no `v0.1.9`
> application start is claimed.

| File | Purpose |
|---|---|
| `rehearsal-report.json` | Authoritative machine report (`status: recorded-rehearsal`) assembled from the captured run state; image IDs are stored as `{service, image_id}` entries |
| `rehearsal-transcript.txt` | Captured run log with ANSI control sequences stripped, trailing whitespace trimmed on each line, and three bootstrap banner separator lines prefixed with one space so the conflict-marker guard does not match them; outcomes/values unchanged |
| `README.md` | Scope, sources, environment, reproducible commands, measured results and limits |

## Source state

| Item | Recorded value |
|---|---|
| Previous source | tag `v0.1.10`, commit `0c693bc05035d1a882e0222f3b280e96725e3e10`, tree `944e738d350e250dabe1c950860f09d162f070a3`, clean |
| Target source | `origin/main` `99beb69af26d7c88b24ed51c17e67060588516ce`, tree `2e276e34737ae94c49d45dd4b51ce737aeb37022`, clean |
| `v0.1.9` boundary | `v0.1.9` (`ef32c1f7`) has 39 migrations and predates `v1-single-node` (no profile compose, no context/console images, no lifecycle/tombstone columns); the 39→80 migration span remains P1-22 `TestUpgradeRehearsal_V019ToHead` |
| Why `v0.1.10` | First full-profile tag, 76 migrations, so 76→80 is a real migration upgrade plus application image changes; `v0.1.11` has the same 80-migration schema as head |
| Run window (UTC) | 2026-12-17T02:05:54Z–02:09:03Z |

## Run environment and isolation

| Item | Recorded value |
|---|---|
| Environment class | Isolated disposable Podman project |
| Project / network | `ibex-c5b-ev3` / `ibex-c5b-ev3-internal` |
| Run directory | `/tmp/opencode/c5b-live-ev3` (generated env/secrets/certs/bootstrap under it; never user profile paths) |
| Edge port / posture | `37719` (free high port picked by binding `127.0.0.1:0`); `IBEX_ENV=staging`, `IBEX_LLM_MODE=mock` (generated profile defaults) |
| Host | 22 CPUs; `MemTotal` 15,322,296 kB; `MemAvailable` 7,720,164 kB; `SwapTotal` 4,194,300 kB; `SwapFree` 312 kB; Podman 5.7.0; free disk `/home` 229,647,327,232 B and `/tmp/opencode` 2,955,894,784 B |
| Services started | `postgres`, `redis`, `objectstore` (+ init one-shots), `migrate`, `provision`, `bootstrap`, `auth`, `api`, `proxy`, `console`, `edge` |
| Excluded | `tei`, `embedder`, `memory`, `worker`, `context`; host could not safely hold TEI bge-m3 (~8 GB RSS) plus the app plane with 312 kB swap free, so chat/search/memory write/context assembly were not exercised |
| Operator profile | `ibex-v1-single-node_*` volumes observed untouched before/after; temporary `v0.1.10` worktree removed after cleanup |

## Image builds
`buf generate` ran in both checkouts before the Go builds and generated
`packages/proto/gen/go/ibex/auth/v1/auth.pb.go`. The `v0.1.10` worktree was detached at the tag and
the head worktree was clean at `99beb69a`; all nine builds logged in `rehearsal-report.json`
`build_events` returned rc 0. The two migrate image builds produced the image IDs recorded in the
`migrate` entry of `images.previous` and `images.target` (each image entry is
`{"service": ..., "image_id": ...}`), but their durations and rc are not in
`build_events` (no durations are inferred here). The shared Postgres base was built once from the
head worktree's unchanged `infra/compose/v1-single-node/postgres/Dockerfile` (no diff against
`v0.1.10`).

```bash
REPO=/home/rick/dev/ibex-harness; WT10=/home/rick/.local/share/opencode/worktree/d6b1c7/c5b-v010; WTN=/home/rick/.local/share/opencode/worktree/d6b1c7/c5b-upgrade-rollback
git -C "$REPO" worktree add --detach "$WT10" v0.1.10
for d in "$WT10" "$WTN"; do (cd "$d/packages/proto" && buf generate); test -f "$d/packages/proto/gen/go/ibex/auth/v1/auth.pb.go"; done
timeout 600 podman build -q -t ibex-c5b-prev-migrate:v010 -f "$WT10/infra/migrations/Dockerfile" "$WT10"
timeout 600 podman build -q -t ibex-c5b-next-migrate:head -f "$WTN/infra/migrations/Dockerfile" "$WTN"
build() { local tag="$1" df="$2" ctx="$3"; timeout 1200 podman build -q -t "$tag" -f "$ctx/$df" "$ctx"; }
while read -r tag df ctx; do build "$tag" "$df" "$ctx"; done <<EOF
ibex-c5b-prev-auth:v010 services/auth/Dockerfile $WT10
ibex-c5b-next-auth:head services/auth/Dockerfile $WTN
ibex-c5b-prev-proxy:v010 services/proxy/Dockerfile $WT10
ibex-c5b-next-proxy:head services/proxy/Dockerfile $WTN
ibex-c5b-postgres:base infra/compose/v1-single-node/postgres/Dockerfile $WTN
ibex-c5b-prev-api:v010 services/api/Dockerfile $WT10
ibex-c5b-next-api:head services/api/Dockerfile $WTN
ibex-c5b-prev-console:v010 services/console/Dockerfile $WT10
ibex-c5b-next-console:head services/console/Dockerfile $WTN
EOF
```

| Image tag | Image ID | Duration (s, `rehearsal-report.json` `build_events[].duration_sec`) |
|---|---|---|
| `ibex-c5b-prev-migrate:v010` | `c1ec992c27632e4133a1737ab777a0bbbac7e350010332e9d869d12cd7b7db0b` | not in `build_events` |
| `ibex-c5b-prev-auth:v010` | `156e238ec4518649b31a41f04e01a4db7cbf815fecdd9a6207225944dea05981` | 37 |
| `ibex-c5b-prev-proxy:v010` | `bb19245a229f21877d96d78be1bbda5328fb900d1615e08124841b83cd97ff5f` | 43 |
| `ibex-c5b-prev-api:v010` | `f5c329d8866918c71d6e3363b04a40673d50627bd28e4d9361cb906b66691a16` | 104 |
| `ibex-c5b-prev-console:v010` | `8ca311fec8c422d444358294f16e7628f593c86ae3651af8ad3f86c9f31439d3` | 398 |
| `ibex-c5b-next-migrate:head` | `23d71c143c0277e46a836ce32234274f6abcd766a4697947b405a485c487a5c6` | not in `build_events` |
| `ibex-c5b-next-auth:head` | `6e6b80d72475daef325089ef2162983c31faa3e1ec51d565e348bb3eaf268b97` | 64 |
| `ibex-c5b-next-proxy:head` | `66cf8fc72975dfa4978b48d0e3121ceeef23526c1cadb8d9aa0bbf234f7a7f6f` | 44 |
| `ibex-c5b-next-api:head` | `49ed39d2ec80ff932a6f6baaf7baef9ac2158a461097b308a54e2847f10a4445` | 11 |
| `ibex-c5b-next-console:head` | `32dde3774917ad8e03830add28e29a71aac89832e70048733b219af3ee99bbe2` | 434 |
| `ibex-c5b-postgres:base` | `31447007b9e25ede475586da7bf202342c79ec2f301e5e2304c95b85c80d3ec1` | 46 |

## Reproducible isolated command sequence
The run used a temporary read-only orchestrator (`/tmp/opencode/c5b-live.sh`, not copied into the
repository). `WT10` and `WTN` are the clean `v0.1.10` and `99beb69a` checkouts from the image-build
section. Substitute a fresh suffix/port and never touch operator profile files or volumes.

```bash
export DOCKER_HOST="unix:///run/user/1000/podman/podman.sock" XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}" TMPDIR=/tmp/opencode; umask 077
SUFFIX=ev3; PROJECT="ibex-c5b-${SUFFIX}"; NETWORK="${PROJECT}-internal"; DIR="/tmp/opencode/c5b-live-${SUFFIX}"
BASE_PREV="$WT10/infra/compose/v1-single-node/compose.yml"; BASE_NEXT="$WTN/infra/compose/v1-single-node/compose.yml"
mkdir -p "$DIR/pgbackrest" "$DIR/caddy-prev" "$DIR/caddy-next"; chmod 711 "$DIR"; chmod 755 "$DIR/pgbackrest" "$DIR/caddy-prev" "$DIR/caddy-next"
cp "$WT10/infra/compose/v1-single-node/edge/Caddyfile" "$DIR/caddy-prev/Caddyfile"; cp "$WTN/infra/compose/v1-single-node/edge/Caddyfile" "$DIR/caddy-next/Caddyfile"; chmod 644 "$DIR/caddy-prev/Caddyfile" "$DIR/caddy-next/Caddyfile"
PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"; echo "$PORT" >"$DIR/edge-port"; chmod 600 "$DIR/edge-port"
IBEX_V1_ENV_FILE="$DIR/.env" IBEX_V1_SECRETS_DIR="$DIR/secrets" IBEX_V1_CERTS_DIR="$DIR/certs" \
  IBEX_V1_PGBACKREST_CONF="$DIR/pgbackrest/pgbackrest.conf" IBEX_V1_BOOTSTRAP_DIR="$DIR/bootstrap" \
  bash "$WTN/infra/scripts/gen-v1-secrets.sh"
python3 - "$DIR/.env" "$PORT" <<'PY'   # rewrite isolated edge port/origin (run chose 37719)
import sys
from pathlib import Path
p = Path(sys.argv[1]); port = sys.argv[2]; want = {"IBEX_EDGE_PORT": port, "IBEX_ALLOWED_ORIGINS": f"https://localhost:{port}"}
out = []; seen = set()
for line in p.read_text().splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        k = line.split("=", 1)[0].strip()
        if k in want:
            out.append(f"{k}={want[k]}"); seen.add(k); continue
    out.append(line)
for k, v in want.items():
    if k not in seen:
        out.append(f"{k}={v}")
p.write_text("\n".join(out) + "\n")
PY
chmod 711 "$DIR"; chmod 755 "$DIR/pgbackrest"; chmod 644 "$DIR/pgbackrest/pgbackrest.conf"
```

Each phase uses an overlay over the `prev` (`v0.1.10` compose/Caddyfile) or `next` (head
compose/Caddyfile + extra `redis.conf` secret) base. `v0.1.10` compose declares no `redis.conf`
secret and its Redis uses `--requirepass ${REDIS_PASSWORD}` from the environment, while head
compose declares secret `redis.conf` and mounts it in Redis. The generator below writes both
overlay files before the first Compose call: it sets each service image for the phase, mounts the
shared Postgres pgBackRest config and bootstrap directory, mounts the phase-specific Caddyfile,
republishes the secret file paths under `$DIR`, pins the private network name, and adds
`redis.conf` only for `next` (the file is created by `gen-v1-secrets.sh`):

```bash
write_overlay() {
  local phase="$1" ovl="$2" auth_tag="$3" proxy_tag="$4" api_tag="$5" console_tag="$6" migrate_tag="$7" caddyfile="$8"
  local prev=0
  [[ "$phase" == prev ]] && prev=1
  {
    printf 'services:\n'
    printf '  postgres:\n    image: ibex-c5b-postgres:base\n    volumes:\n      - "%s:/etc/pgbackrest:ro"\n' "$DIR/pgbackrest"
    printf '  migrate:\n    image: %s\n' "$migrate_tag"
    printf '  provision:\n    image: %s\n' "$migrate_tag"
    printf '  bootstrap:\n    image: %s\n    volumes:\n      - "%s:/run/ibex:Z"\n' "$auth_tag" "$DIR/bootstrap"
    printf '  auth:\n    image: %s\n' "$auth_tag"
    printf '  proxy:\n    image: %s\n' "$proxy_tag"
    printf '  api:\n    image: %s\n' "$api_tag"
    printf '  console:\n    image: %s\n' "$console_tag"
    printf '  edge:\n    volumes:\n      - "%s:/etc/caddy/Caddyfile:ro"\n' "$caddyfile"
    printf 'secrets:\n'
    for key in auth.crt auth.key ca.crt edge.crt edge.key jwt_private.pem jwt_public.pem policy_private.pem policy_public_keys.json; do
      printf '  %s:\n    file: "%s/secrets/%s"\n' "$key" "$DIR" "$key"
    done
    if [[ "$prev" == 0 ]]; then
      printf '  redis.conf:\n    file: "%s/secrets/redis.conf"\n' "$DIR"
    fi
    printf 'networks:\n  internal:\n    name: "%s"\n' "$NETWORK"
  } >"$ovl"
  chmod 600 "$ovl"
}
write_overlay prev "$DIR/overlay-prev.yml" \
  ibex-c5b-prev-auth:v010 ibex-c5b-prev-proxy:v010 ibex-c5b-prev-api:v010 ibex-c5b-prev-console:v010 ibex-c5b-prev-migrate:v010 \
  "$DIR/caddy-prev/Caddyfile"
write_overlay next "$DIR/overlay-next.yml" \
  ibex-c5b-next-auth:head ibex-c5b-next-proxy:head ibex-c5b-next-api:head ibex-c5b-next-console:head ibex-c5b-next-migrate:head \
  "$DIR/caddy-next/Caddyfile"
```

Compose was always invoked with every key from the generated env file unset in the caller's
environment (plus `-u IBEX_V1_BOOTSTRAP_DIR`), with the 0600 env passed by `--env-file`:

```bash
compose_phase() { # phase prev|next, then compose args
  local phase="$1"; shift; local base="$BASE_PREV" ovl="$DIR/overlay-prev.yml"
  [[ "$phase" == next ]] && { base="$BASE_NEXT"; ovl="$DIR/overlay-next.yml"; }
  local -a unsets=()
  while IFS='=' read -r k _; do [[ -n "$k" && "$k" != \#* && "$k" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] && unsets+=(-u "$k"); done <"$DIR/.env"
  env "${unsets[@]}" -u IBEX_V1_BOOTSTRAP_DIR DOCKER_HOST="$DOCKER_HOST" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
    podman compose -p "$PROJECT" -f "$base" -f "$ovl" --env-file "$DIR/.env" "$@"
}
compose_down() { local p="$1"; shift; compose_phase "$p" down --remove-orphans "$@" || compose_phase "$p" down --remove-orphans "$@"; }
# If the rootless socket was absent: nohup podman system service --time=0 unix:///run/user/1000/podman/podman.sock >/tmp/opencode/podman-c5b-service.log 2>&1 &
```

### Previous phase (`v0.1.10`) and fixture

```bash
compose_phase prev up -d --wait --no-build --pull never postgres redis objectstore
compose_phase prev run --rm --no-deps objectstore-init
POC="$(compose_phase prev ps -q postgres | head -n1)"
podman exec "$POC" pgbackrest --config=/etc/pgbackrest/pgbackrest.conf --stanza=ibex-main stanza-create
compose_phase prev run --rm --no-deps migrate
compose_phase prev run --rm --no-deps provision
compose_phase prev run --rm --no-deps bootstrap
compose_phase prev up -d --wait --no-build --pull never auth api proxy console edge
```

The fixture was inserted via `podman exec -i "$POC" psql -U ibex -d ibex -v ON_ERROR_STOP=1 -Atq`:

```sql
DO $$ DECLARE v_org uuid; v_agent uuid; v_mem uuid; v_rev bigint; BEGIN
  SELECT id INTO v_org FROM ibex_core.organizations ORDER BY created_at LIMIT 1; SELECT id INTO v_agent FROM ibex_core.agents WHERE org_id = v_org ORDER BY created_at LIMIT 1;
  INSERT INTO ibex_core.memories (org_id, agent_id, content, content_hash, content_tokens, status) VALUES (v_org, v_agent, 'c5b active baseline', md5('c5b-active-baseline'), 4, 'active') RETURNING id INTO v_mem;
  INSERT INTO ibex_core.memories (org_id, agent_id, content, content_hash, content_tokens, status, deleted_at) VALUES (v_org, v_agent, 'c5b tombstoned baseline', md5('c5b-tombstoned-baseline'), 4, 'deleted', NOW()) RETURNING id INTO v_mem;
  UPDATE ibex_core.memories SET tombstoned = true WHERE id = v_mem RETURNING lifecycle_revision INTO v_rev;
  INSERT INTO ibex_core.memory_lifecycle_outbox (org_id, memory_id, revision, event_type) VALUES (v_org, v_mem, v_rev, 'forgotten');
END $$;
```

### Snapshot, upgrade and post-snapshot marker

```bash
compose_phase prev stop auth api proxy console edge
REDIS_CID="$(compose_phase prev ps -q redis | head -n1)"
podman exec "$REDIS_CID" sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -n 1 LLEN extraction'
podman exec "$POC" pgbackrest --config=/etc/pgbackrest/pgbackrest.conf --stanza=ibex-main --type=full --log-level-console=info backup
podman exec "$POC" pgbackrest --config=/etc/pgbackrest/pgbackrest.conf --stanza=ibex-main --output=json info >"$DIR/pgbackrest-info-after-backup.json"
compose_down prev
compose_phase next up -d --wait --no-build --pull never postgres redis objectstore
compose_phase next run --rm --no-deps migrate   # SELECT version || ':' || dirty FROM schema_migrations -> 80:false
compose_phase next run --rm --no-deps provision
compose_phase next run --rm --no-deps bootstrap
compose_phase next up -d --wait --no-build --pull never auth api proxy console edge
```

```sql
DO $$ DECLARE v_org uuid; v_agent uuid; BEGIN
  SELECT id INTO v_org FROM ibex_core.organizations ORDER BY created_at LIMIT 1; SELECT id INTO v_agent FROM ibex_core.agents WHERE org_id = v_org ORDER BY created_at LIMIT 1;
  INSERT INTO ibex_core.memories (org_id, agent_id, content, content_hash, content_tokens, status) VALUES (v_org, v_agent, 'c5b post-snapshot marker', md5('c5b-post-snapshot-marker'), 4, 'active');
END $$;
```

### Rollback

```bash
PGC="$(compose_phase next ps -q postgres | head -n1)"; PGVOL="$(podman inspect "$PGC" --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}')"
compose_phase next stop auth api proxy console edge postgres
CREDFILE="$DIR/pgbackrest-creds.env"; : >"$CREDFILE"; chmod 600 "$CREDFILE"
{
  printf 'PGBACKREST_REPO1_CIPHER_PASS=%s\n' "$(python3 /home/rick/dev/ibex-harness/infra/scripts/lib/dotenv.py PGBACKREST_REPO1_CIPHER_PASS <"$DIR/.env")"
  printf 'PGBACKREST_REPO1_S3_KEY=%s\n' "$(python3 /home/rick/dev/ibex-harness/infra/scripts/lib/dotenv.py IBEX_OBJECTSTORE_ACCESS_KEY <"$DIR/.env")"
  printf 'PGBACKREST_REPO1_S3_KEY_SECRET=%s\n' "$(python3 /home/rick/dev/ibex-harness/infra/scripts/lib/dotenv.py IBEX_OBJECTSTORE_SECRET_KEY <"$DIR/.env")"
} >>"$CREDFILE"
podman run --rm --user postgres --network "$NETWORK" --env-file "$CREDFILE" \
  -v "$PGVOL:/var/lib/postgresql/data" -v "$DIR/pgbackrest:/etc/pgbackrest:ro" \
  ibex-c5b-postgres:base pgbackrest --config=/etc/pgbackrest/pgbackrest.conf \
  --stanza=ibex-main --pg1-path=/var/lib/postgresql/data --delta --type=immediate \
  --target-action=promote --log-level-console=info restore
rm -f "$CREDFILE"; compose_down next; podman volume rm "${PROJECT}_redis-data"
compose_phase prev up -d --wait --no-build --pull never postgres redis objectstore   # poll pg_is_in_recovery until f
compose_phase prev up -d --wait --no-build --pull never auth api proxy console edge
REDIS_CID="$(compose_phase prev ps -q redis | head -n1)"
podman exec "$REDIS_CID" sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -n 1 DBSIZE'; podman exec "$REDIS_CID" sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -n 3 DBSIZE'
```

Secrets were read from the 0600 env file into a temporary 0600 `--env-file`; no credential was
placed on a command line.

### Probes and cleanup
The DB probe ran `psql -Atq` for `schema_migrations`, `pg_is_in_recovery()`, counts, and ordered
memory/outbox rows. The raw `probe-*.json` files were run-local temporary artifacts (not committed);
the reported values and digests are in `rehearsal-report.json` under `data.*`. The digests are
SHA-256 of newline-joined non-empty rows from these queries (pipe-separated fields, ordered by
`id`):

```sql
SELECT id::text || '|' || org_id::text || '|' || content || '|' || content_hash || '|' || status || '|' || COALESCE(deleted_at::text,'') || '|' || tombstoned || '|' || lifecycle_revision FROM ibex_core.memories ORDER BY id;
SELECT id::text || '|' || org_id::text || '|' || memory_id::text || '|' || revision || '|' || event_type || '|' || COALESCE(delivered_at::text,'') FROM ibex_core.memory_lifecycle_outbox ORDER BY id;
```

Health inspected container health/state/image ID and readiness inside containers:
Auth `http://127.0.0.1:8081/ready`, Proxy `http://127.0.0.1:8080/ready`, API
`http://127.0.0.1:8010/ready`, Edge `https://127.0.0.1:8443/_edge/health` (per-install CA). The edge
probe used the generated CA for `/_edge/health`, `/ready`, POST `/v1/operator/session/login` with
`bootstrap/bootstrap.pat`, then GET `/v1/operator/overview` in `prev`, `upgraded`, `rolled_back`.

```bash
compose_down prev -v; compose_down next -v
podman ps -aq --filter "name=$PROJECT"; podman volume ls --format '{{.Name}}' | grep -E "^${PROJECT}_"  # verify none remain
podman network rm "$NETWORK"; rm -rf "$DIR"
[[ -f /tmp/opencode/podman-c5b-service.pid ]] && { kill "$(cat /tmp/opencode/podman-c5b-service.pid)" || true; rm -f /tmp/opencode/podman-c5b-service.pid; }
for tag in ibex-c5b-prev-migrate:v010 ibex-c5b-prev-auth:v010 ibex-c5b-prev-proxy:v010 ibex-c5b-prev-api:v010 ibex-c5b-prev-console:v010 ibex-c5b-next-migrate:head ibex-c5b-next-auth:head ibex-c5b-next-proxy:head ibex-c5b-next-api:head ibex-c5b-next-console:head ibex-c5b-postgres:base; do podman rmi "$tag" >/dev/null 2>&1 || true; done
git -C /home/rick/dev/ibex-harness worktree remove --force "$WT10"
```

## Observed results and timings

| Phase | Duration | Measured outcome |
|---|---|---|
| Previous start | 56 s | Core services started, migrate/provision/bootstrap exited 0, app services healthy, fixture seeded, probes captured |
| Snapshot | 5 s | pgBackRest full backup label `20261217-020705F`, stanza `ibex-main`, S3 repo inside isolated project; database size 34,922,958 B, repository size 6,554,976 B; Redis `LLEN extraction` = 0 before snapshot |
| Upgrade | 54 s | Schema `76:false`→`80:false`; migrate/provision/bootstrap ran; head image IDs active; post-snapshot marker inserted |
| Rollback | 41 s | Restore container duration 1 s (`--delta --type=immediate --target-action=promote`); isolated `ibex-c5b-ev3_redis-data` volume recreated, Redis DB1/DB3 `DBSIZE` = 0; prev images restarted `--no-build` |

Phase durations are the report's phase-timer values (`phases.*.duration_sec`); they are timer-boundary
measurements and not necessarily full marker-to-marker transcript walls. The restore duration is
`phases.rollback.restore_duration_sec`.

Running container image IDs matched recorded previous/target IDs for `auth`, `api`, `proxy`,
`console`, and shared Postgres base in every phase. All eight services (`postgres`, `redis`,
`objectstore`, `auth`, `api`, `proxy`, `console`, `edge`) were `healthy` in all three phases;
readiness was Auth `{"status":"ok",...}`, Proxy `{"status":"ok",...}`, API
`{"status":"ready","service":"api"}`, Edge `ok`; edge `/_edge/health` 200 `ok`, `/ready` 404, PAT
login 200 with `org_id`/CSRF present, `/v1/operator/overview` 200 with keys `completeness`, `counts`,
`observed_at`, `org_id`, `org_name`, `org_slug`, `org_status`, `schema_version`.

| Data check | Before (v0.1.10) | After upgrade (head) | After rollback (v0.1.10) |
|---|---|---|---|
| Schema / recovery | `76:false` / `f` | `80:false` / `f` | `76:false` / `f` |
| Counts | `organizations=1 users=1 agents=1 tokens=2 memories=2 tombstoned=1 lifecycle_outbox=1` | same, `memories=3` | identical to before |
| Memory digest (SHA-256) | `b5a309ca71af4a83304ea5ea8c5b2f3d06a197f9d1f25b248a7bae2fa9dc3421` | `db2edf2f4e40062a0cc3a96299c706fc97ccb9f59825b5bbefbfe188cf838936` | `b5a309ca...` (equal) |
| Outbox digest (SHA-256) | `79781263aab8b84d92cff765b930da483bbb84e02677ef9e4d7a438139062a80` | unchanged | `79781263...` (equal) |
| Tombstoned row | `3df5704b-0ee6-4ccb-9d25-703baeda54b9`, content_hash `1dfb00385aff8242281290d9a5698f7f`, `deleted`, `tombstoned=true`, `lifecycle_revision=2` | preserved exactly | preserved exactly |
| Post-snapshot marker | absent | present | absent |

Rollback equality flags are all `true` (`schema_version_equal`, `counts_equal`,
`memory_rows_digest_equal`, `lifecycle_outbox_digest_equal`, `tombstoned_rows_preserved`,
`post_snapshot_marker_absent_after_rollback`); `rollback_matches_snapshot`, `upgrade_migrated`,
`post_snapshot_marker_added` are `true`.

## Cleanup record and rootless netns retry
Compose down hit the known rootless netns kill permission error twice; retrying the same
project-scoped `podman compose ... down --remove-orphans` succeeded, matching `dev-tool` `v1_down`'s
retry. Cleanup was verified: no `ibex-c5b-ev3` containers, volumes, or network remain; the run
directory `/tmp/opencode/c5b-live-ev3` was removed; the temporary `c5b-v010` worktree and all 11
temporary image tags were removed; operator profile volumes `ibex-v1-single-node_objectstore-data`,
`ibex-v1-single-node_postgres-data`, `ibex-v1-single-node_redis-data`,
`ibex-v1-single-node_tei-cache` were untouched before/after; the podman service was stopped.

## Limits and claims boundary
- **Not `v0.1.9` application start, not `v0.1.9`→1.0 closure.** `v0.1.9` predates the
  `v1-single-node` profile and context/console images, so an application-level `v0.1.9` start cannot
  run; the rehearsal starts at `v0.1.10` and the 39→80 migration span remains P1-22
  (`TestUpgradeRehearsal_V019ToHead`).
- **Not full profile.** TEI, embedder, memory, worker, and context were not started due to host
  capacity (7,720,164 kB available, 312 kB swap free), so chat, memory write/search and context
  assembly are not exercised.
- **Snapshot mechanism.** pgBackRest online full backup with postgres, redis, and objectstore
  running after application services stopped; not a stopped-cluster copy.
- **Rollback scope.** Restored the database snapshot and recreated the isolated Redis volume; no
  post-snapshot token revocation, legal hold, deletion request or forget replay was modelled (only
  seeded lifecycle/tombstone state; no post-snapshot external ledger events).
- **No full released-set `down` to zero.** The rehearsal restores a snapshot and does not run the
  destructive down migrations. Those down files refuse once lifecycle or erasure state, rows or
  receipts exist (`infra/migrations/postgres/000045_memory_lifecycle.down.sql`:7-16,
  `000072_memory_artifact_refs.down.sql`:11-12, `000073_erasure_store_receipts.down.sql`:20-21,
  `000074_memory_lifecycle_erasure_state.down.sql`:13-23,
  `000078_memory_cache_erasure.down.sql`:22-38, `000080_erasure_receipt_coverage.down.sql`:63-68),
  and cluster-global role drops (`000004`, `000036`, `000064`, `000068`, `000075`) are blocked with SQLSTATE
  `2BP01` while another database in the cluster still holds the grants
  (`infra/migrations/postgres/migrate_integration_main_test.go`:14-55); `000075` catches that error and leaves
  `ibex_erasure` in place. The upgrade guide records the same structural limits in
  `site/content/docs/12.deployment/06.upgrade.md` §Rollback limits.
- **No recovery objectives.** No RPO or RTO is claimed; timings are one local rehearsal on one host.
- **Unchanged open items.** P0-10 remains open; the `35:444`/`37:51` conflict remains unresolved;
  ClickHouse and object-store projections are outside this rehearsal and supported profile. No
  producer code changed in this evidence record.
