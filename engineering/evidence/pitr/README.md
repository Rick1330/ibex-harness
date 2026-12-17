# PITR evidence — C5a / Stage 2 (P0-10 remains open)

Artifacts in this directory are the committed report and verbatim transcript from a **real**
point-in-time restore against the `v1-single-node` data plane (pgBackRest + S3 repository +
continuous WAL archiving), run on an isolated disposable synthetic stack. They were not produced by
`ALLOW_NO_DB=1` and not by the `pg_dump` fallback.

> **Status: citable for the same-host targeted scratch restore, the recovery target, and post-restore
> tenant isolation on the isolated disposable synthetic stack; carries no RPO or RTO claim.** The
> restore replayed to `2026-12-16T23:58:13.123853Z` against target `2026-12-16T23:58:15Z`, and the
> post-restore probe measured isolation between the two synthesized tenants as
> `tenant_isolation_post_restore: true`. The report carries `rpo_upper_bound_sec: null`,
> `rpo_pass: false`, `rto_measured_sec: null`, `rto_pass: false`, `rto_evidence_pass: false` and
> `postgres_rpo_residual: "targeted_restore_proves_target_not_rpo"`. **P0-10 stays open:** it still
> needs an untargeted restore, post-restore full-store isolation, a per-release drill, and the owner
> ruling on the **`35:444`/`37:51` conflict**, which remains unresolved.

| File | Purpose |
|---|---|
| `pitr-report.json` | The report `pgbackrest-restore.sh` wrote for this run, plus a post-run `evidence_note` |
| `pitr-run-transcript.txt` | Verbatim stdout/stderr of the restore run, including the printed next step and the report as written |

## The run

| Item | Recorded value |
|---|---|
| Command summary | Isolated synthetic stack: `pgbackrest-restore.sh` targeted scratch restore (`PGBACKREST_RESTORE_TARGET=2026-12-16T23:58:15Z`, `PGBACKREST_RESTORE_SCRATCH_VOLUME=ibex-c5a-ev1-scratch`, report path set); source primary left running |
| Ran at (UTC) | `2026-12-16T23:58:23Z` (`drill_started_at`; transcript starts `23:58:23Z`) |
| Source code commit | `cc91d959ea4fac3ef2a02ac6b3b77b2e89714bf9` |
| Source tree | `ccbdc6f821a9ef2bbf77d1c48293e72a68b5e1e5` |
| Base | `origin/main` `5bd88bc04f66ace8ce523a1c8262abe423ac23b4`; branch adds `f6b8ccf4` and `cc91d959` |
| Environment class | `local-podman-scratch` (local podman, rootless; not hosted, not HA) |
| Compose project / network | Disposable `ibex-c5a-ev1` / `ibex-c5a-ev1-internal` |
| Volumes | Fresh named volumes `ibex-c5a-ev1_objectstore-data`, `ibex-c5a-ev1_postgres-data`, and scratch `ibex-c5a-ev1-scratch` |
| Fixture | Clean synthetic fixture: 2 organizations (`c5a-a-*`, `c5a-b-*`), 2 agents, 4 baseline memories. **Not** the user profile data or volumes |
| Backup / markers | Full pgBackRest backup `20261216-235806F`; pre-target marker committed before target; target `2026-12-16T23:58:15Z`; post-target marker committed after target; `pg_switch_wal()` archived `000000010000000000000004` |
| Cleanup | Performed after capture and verified: no `ibex-c5a-ev1` containers, volumes or network, and no temp dir remained |

The earlier 2026-11-16 targeted rehearsal in this directory predates the scratch isolation probe;
this C5a run is the committed evidence.

## What the report proves

| Claim | Field | Value |
|---|---|---|
| This was a targeted PITR rehearsal | `drill_kind` | `pitr` |
| Restricted environment, not a smoke | `environment_class`, `allow_no_db`, `blocked_by` | `local-podman-scratch`, `false`, `null` |
| Mechanism was pgBackRest + WAL | `postgres.mechanism` | `pgbackrest_wal` |
| Restored into a scratch volume, not the live cluster | `postgres.restore_target` | `scratch` |
| Backup and restore completed | `postgres.backup_ok`, `postgres.restore_ok` | `true`, `true` |
| WAL archive was working when sampled | `postgres.wal_archive_ok` | `true` |
| Archive diagnostics, measured | `postgres.wal_archive_upload_age_sec`, `wal_archive_timeout_sec`, `wal_archive_wal_segment_size` | `6`, `60`, `16777216` |
| Archive diagnostics, unmeasured | `postgres.wal_archive_backlog`, `wal_archive_quiesced_at` | `null`, `null` |
| Requested recovery target | `postgres.target_timestamp` | `2026-12-16T23:58:15Z` |
| Target reached and replay point | `postgres.recovery_target_reached`, `postgres.recovery_replay_timestamp` | `true`, `2026-12-16T23:58:13.123853Z` |
| Restored cluster held data | `postgres.cluster_data_bytes` | `11541527` bytes |
| Restored rows | `postgres.restored_row_counts` | `organizations: 2`, `memories: 5` |
| Post-restore tenant isolation, measured | `tenant_isolation_post_restore` | `true` |
| No unmeasured-isolation residual | top-level `residual` | absent (`"residual" not in report`) |
| Citable as evidence for what it proves | `evidence_eligible` | `true` |
| No RPO claim | `postgres.rpo_upper_bound_sec`, `postgres.rpo_pass`, `postgres_rpo_residual` | `null`, `false`, `targeted_restore_proves_target_not_rpo` |
| No RTO claim | `postgres.rto_measured_sec`, `postgres.rto_pass`, `postgres.rto_evidence_pass` | `null`, `false`, `false` |

## Target discrimination

The fixture seeded four baseline memories (two per synthetic tenant). After the full backup, a
`c5a pre-target marker` was committed before the target, and a `c5a post-target marker` was committed
after the target, followed by `SELECT pg_switch_wal()`.

- Restored total: **5 memories** = 4 baseline + the pre-target marker.
- The post-target marker was **absent** from the restored cluster.
- Restored organizations: **2 active organizations**.
- This row-level check was performed by starting the restored scratch volume in a separate
  `archive_mode=off` inspect container after the restore run: 5 memories (`4 baseline + c5a pre-target
  marker`), `c5a post-target marker` absent, 2 active organizations.

That is the discrimination a latest-backup replay cannot provide: the pre-target row came back and
the post-target row did not. The transcript records the restored count and isolation line:

```text
[restore] restored cluster bytes=11541527 orgs=2 memories=5
[restore] tenant isolation A_own=1 A_cross=0 B_own=1 B_cross=0 ok=true
```

## Isolation method and tri-state behavior

The scratch branch measures post-restore isolation read-only on the verification cluster:

1. As the recovered owner, read up to two active organization IDs with
   `SELECT id::text FROM ibex_core.organizations WHERE deleted_at IS NULL ORDER BY created_at, id LIMIT 2`.
2. Run one `psql` transaction inside the verify container as the recovered owner, using
   `SET LOCAL ROLE ibex_app` and `SELECT set_config('app.current_org_id', '<id>', true)` for each
   organization in turn. Four labeled counts are read: `a_own`, `a_cross`, `b_own`, `b_cross`.
3. Pass only when the counts are exactly **`a_own=1`, `a_cross=0`, `b_own=1`, `b_cross=0`**
   (`tenant_isolation_post_restore: true`, no residual).
4. Fewer than two active organizations, a malformed/non-UUID ID (or duplicate) leaves the result
   unmeasured: `tenant_isolation_post_restore: null` with
   `residual: "tenant_isolation_not_measured_pitr"`.
5. If two valid IDs were read but the four RLS counts are incomplete, or any count is not the
   expected 1/0/1/0, the probe records `false`. The report writer refuses `false` unconditionally
   (`tenant isolation check failed`), so a measured failure is never committed as evidence.

The probe is read-only (no writes to restored data), runs as the recovered owner with a role switch
inside one transaction, and uses local socket auth: no password is placed on a command line.

## What this does not claim

- **No RPO.** A targeted restore stops where the operator asked and proves the target, not archive
  lag. No quiesce instant was measured (`wal_archive_quiesced_at: null`), so no RPO bound is
  derivable; `rpo_upper_bound_sec` is `null`, `rpo_pass` is `false`, and
  `postgres_rpo_residual` is `targeted_restore_proves_target_not_rpo`.
- **No RTO.** `rto_measured_sec` is `null`; `rto_pass` and `rto_evidence_pass` are `false`. The
  fixture (2 orgs / 5 memories) is far below the RTO evidence floor (`min_rows_for_rto_evidence: 1000`).
- **No hosted or HA claim.** `environment_class` is `local-podman-scratch`; the status ledger's
  boundary on hosted HA and measured p99 SLOs is unchanged.
- **Not a full-store isolation matrix.** The probe covers the two synthesized tenants on
  `ibex_core.organizations` under RLS only. It is not a full-store matrix; **C5e** remains.
- **No closure of P0-10.** This C5a evidence does not close P0-10: an untargeted restore, post-restore
  full-store isolation, a per-release drill, and the owner ruling on the `35:444`/`37:51` conflict
  remain open. The conflict stays unresolved.
- **No claim about user profile data or volumes.** The run used only fresh disposable volumes and
  synthetic rows.

## Reproducible commands for the isolated stack

Run from the repository/worktree root with a disposable `$DIR` and podman. Everything below uses a
fresh compose project `ibex-c5a-ev1`, fresh named volumes, a generated 0600 env file, and a temporary
pgBackRest config whose stanza is `ibex-c5a-ev1`. It never references the user's profile `.env`,
images must already exist locally (the local images `localhost/ibex-v1-postgres:local`,
`docker.io/library/ibex-v1-single-node-migrate:latest`,
`docker.io/library/ibex-v1-single-node-provision:latest` and the pinned MinIO/Alpine images), and
secrets are generated/read without being printed. Adjust `DOCKER_HOST`/`XDG_RUNTIME_DIR` for your
rootless podman socket if needed.

```bash
export STACK=ibex-c5a-ev1
export STANZA=ibex-c5a-ev1
export SCRATCH_VOL=ibex-c5a-ev1-scratch
export DIR=/tmp/opencode/c5a-repro
# export DOCKER_HOST="unix:///run/user/1000/podman/podman.sock"

umask 077
rm -rf "$DIR"
mkdir -p "$DIR/pgbackrest"
chmod 711 "$DIR"
chmod 755 "$DIR/pgbackrest"
{
  printf 'POSTGRES_USER=ibex\n'
  printf 'POSTGRES_DB=ibex\n'
  for key in POSTGRES_PASSWORD IBEX_OBJECTSTORE_ACCESS_KEY IBEX_OBJECTSTORE_SECRET_KEY \
             PGBACKREST_REPO1_CIPHER_PASS IBEX_RUNTIME_DB_PASSWORD IBEX_AUTH_DB_PASSWORD \
             IBEX_WORKER_DB_PASSWORD IBEX_BOOTSTRAP_DB_PASSWORD; do
    printf '%s=%s\n' "$key" "$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  done
} >"$DIR/env"
chmod 600 "$DIR/env"
# Expose the generated env as the project's default `.env` beside compose.yml.
# pgbackrest-restore.sh runs Compose discovery without --env-file
# (`compose -f "$COMPOSE_FILE" ps -q objectstore`, config resolution), and
# Compose auto-loads `.env` beside the compose file; the live run used this
# symlink to the 0600 env so the restore gets the same inputs in a clean shell.
ln -sf env "$DIR/.env"

cat >"$DIR/pgbackrest/pgbackrest.conf" <<'EOF'
[global]
repo1-type=s3
repo1-path=/pgbackrest
repo1-s3-bucket=ibex-pgbackrest
repo1-s3-endpoint=http://objectstore:9000
repo1-s3-region=us-east-1
repo1-s3-uri-style=path
repo1-cipher-type=aes-256-cbc
repo1-retention-full=2
compress-type=lz4
process-max=2
start-fast=y
archive-async=n

[ibex-c5a-ev1]
pg1-path=/var/lib/postgresql/data
pg1-port=5432
pg1-user=ibex
EOF
chmod 644 "$DIR/pgbackrest/pgbackrest.conf"

cat >"$DIR/compose.yml" <<'EOF'
name: ibex-c5a-ev1
services:
  objectstore-volume-init:
    image: docker.io/library/alpine:3.21
    pull_policy: never
    restart: "no"
    user: "0:0"
    command: ["sh", "-c", "mkdir -p /data && chown -R 65532:65532 /data"]
    volumes:
      - objectstore-data:/data
    networks: [internal]
  objectstore:
    image: cgr.dev/chainguard/minio@sha256:bd014394a80898e68c149f2311fdf8d5a2c2f3bb2c33b9327ae6d02b4b065ae1
    pull_policy: never
    restart: "no"
    command: ["server", "/data", "--console-address", ":9001"]
    environment:
      MINIO_ROOT_USER: ${IBEX_OBJECTSTORE_ACCESS_KEY:?}
      MINIO_ROOT_PASSWORD: ${IBEX_OBJECTSTORE_SECRET_KEY:?}
    volumes:
      - objectstore-data:/data
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 3s
      timeout: 3s
      retries: 20
      start_period: 3s
    depends_on:
      objectstore-volume-init:
        condition: service_completed_successfully
    networks: [internal]
  objectstore-init:
    image: cgr.dev/chainguard/minio@sha256:bd014394a80898e68c149f2311fdf8d5a2c2f3bb2c33b9327ae6d02b4b065ae1
    pull_policy: never
    restart: "no"
    entrypoint: ["/bin/sh", "-ec"]
    environment:
      MC_HOST_store: http://${IBEX_OBJECTSTORE_ACCESS_KEY:?}:${IBEX_OBJECTSTORE_SECRET_KEY:?}@objectstore:9000
    command:
      - |
        mc mb --ignore-existing store/ibex-pgbackrest
        mc stat store/ibex-pgbackrest
    depends_on:
      objectstore:
        condition: service_healthy
    networks: [internal]
  postgres-volume-init:
    image: docker.io/library/alpine:3.21
    pull_policy: never
    restart: "no"
    user: "0:0"
    command: ["sh", "-c", "mkdir -p /data && chown -R 999:999 /data"]
    volumes:
      - postgres-data:/data
    networks: [internal]
  postgres:
    image: localhost/ibex-v1-postgres:local
    pull_policy: never
    restart: "no"
    depends_on:
      postgres-volume-init:
        condition: service_completed_successfully
    command:
      - "postgres"
      - "-c"
      - "wal_level=replica"
      - "-c"
      - "archive_mode=on"
      - "-c"
      - "archive_timeout=60"
      - "-c"
      - "archive_command=pgbackrest --config=/etc/pgbackrest/pgbackrest.conf --stanza=ibex-c5a-ev1 archive-push %p"
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-ibex}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?}
      POSTGRES_DB: ${POSTGRES_DB:-ibex}
      PGBACKREST_REPO1_S3_KEY: ${IBEX_OBJECTSTORE_ACCESS_KEY:?}
      PGBACKREST_REPO1_S3_KEY_SECRET: ${IBEX_OBJECTSTORE_SECRET_KEY:?}
      PGBACKREST_REPO1_CIPHER_PASS: ${PGBACKREST_REPO1_CIPHER_PASS:?}
    volumes:
      - postgres-data:/var/lib/postgresql/data
      - ./pgbackrest:/etc/pgbackrest:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U \"$$POSTGRES_USER\" -d \"$$POSTGRES_DB\""]
      interval: 3s
      timeout: 3s
      retries: 20
      start_period: 3s
    networks: [internal]
  migrate:
    image: docker.io/library/ibex-v1-single-node-migrate:latest
    pull_policy: never
    restart: "no"
    environment:
      POSTGRES_MIGRATE_DSN: postgres://ibex:${POSTGRES_PASSWORD:?}@postgres:5432/ibex?sslmode=disable
    command: ["up"]
    networks: [internal]
  provision:
    image: docker.io/library/ibex-v1-single-node-provision:latest
    pull_policy: never
    restart: "no"
    environment:
      POSTGRES_MIGRATE_DSN: postgres://ibex:${POSTGRES_PASSWORD:?}@postgres:5432/ibex?sslmode=disable
      IBEX_RUNTIME_DB_PASSWORD: ${IBEX_RUNTIME_DB_PASSWORD:?}
      IBEX_AUTH_DB_PASSWORD: ${IBEX_AUTH_DB_PASSWORD:?}
      IBEX_WORKER_DB_PASSWORD: ${IBEX_WORKER_DB_PASSWORD:?}
      IBEX_BOOTSTRAP_DB_PASSWORD: ${IBEX_BOOTSTRAP_DB_PASSWORD:?}
    command: ["provision"]
    networks: [internal]
volumes:
  objectstore-data:
  postgres-data:
networks:
  internal:
    name: ibex-c5a-ev1-internal
EOF

compose() {
  podman compose -f "$DIR/compose.yml" --env-file "$DIR/env" "$@"
}

podman volume rm -f "$SCRATCH_VOL" >/dev/null 2>&1 || true
compose up -d --wait objectstore postgres
compose run --rm --no-deps objectstore-init
PG_CID="$(compose ps -q postgres | head -n1)"
podman exec "$PG_CID" pgbackrest --config=/etc/pgbackrest/pgbackrest.conf \
  --stanza="$STANZA" stanza-create
compose run --rm --no-deps migrate
compose run --rm --no-deps provision
```

Seed the synthetic fixture (live run generated fresh UUIDs with slugs `c5a-a-<8hex>` /
`c5a-b-<8hex>`; fixed UUIDs below are equivalent and keep the sequence deterministic):

```bash
cat >"$DIR/seed.sql" <<'SQL'
BEGIN;
SET LOCAL app.is_service_account = 'true';
INSERT INTO ibex_core.organizations (id, name, slug, status) VALUES
  ('11111111-1111-4111-8111-111111111111'::uuid, 'C5a Tenant A', 'c5a-a-11111111', 'active'),
  ('22222222-2222-4222-8222-222222222222'::uuid, 'C5a Tenant B', 'c5a-b-22222222', 'active');
INSERT INTO ibex_core.agents (id, org_id, name, slug) VALUES
  ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'::uuid, '11111111-1111-4111-8111-111111111111'::uuid, 'C5a Agent A', 'c5a-agent'),
  ('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'::uuid, '22222222-2222-4222-8222-222222222222'::uuid, 'C5a Agent B', 'c5a-agent');
INSERT INTO ibex_core.memories (org_id, agent_id, content, content_hash, content_tokens, status)
VALUES
  ('11111111-1111-4111-8111-111111111111'::uuid, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'::uuid, 'c5a fixture A1', md5('c5a-a1'), 4, 'active'),
  ('11111111-1111-4111-8111-111111111111'::uuid, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'::uuid, 'c5a fixture A2', md5('c5a-a2'), 4, 'active'),
  ('22222222-2222-4222-8222-222222222222'::uuid, 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'::uuid, 'c5a fixture B1', md5('c5a-b1'), 4, 'active'),
  ('22222222-2222-4222-8222-222222222222'::uuid, 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'::uuid, 'c5a fixture B2', md5('c5a-b2'), 4, 'active');
COMMIT;
SQL
podman exec -i "$PG_CID" psql -U ibex -d ibex -v ON_ERROR_STOP=1 <"$DIR/seed.sql"
```

Take the full backup, write the markers around the target, and archive the WAL:

```bash
podman exec "$PG_CID" pgbackrest --config=/etc/pgbackrest/pgbackrest.conf \
  --stanza="$STANZA" --type=full backup
sleep 2
podman exec -i "$PG_CID" psql -U ibex -d ibex -v ON_ERROR_STOP=1 <<'SQL'
BEGIN;
SET LOCAL app.is_service_account = 'true';
INSERT INTO ibex_core.memories (org_id, agent_id, content, content_hash, content_tokens, status)
SELECT org_id, id, 'c5a pre-target marker', md5('c5a-pre-target'), 4, 'active'
FROM ibex_core.agents WHERE org_id = (SELECT id FROM ibex_core.organizations WHERE slug LIKE 'c5a-a-%' LIMIT 1);
COMMIT;
SQL
sleep 2
date -u +%Y-%m-%dT%H:%M:%SZ >"$DIR/target"
sleep 2
podman exec -i "$PG_CID" psql -U ibex -d ibex -v ON_ERROR_STOP=1 <<'SQL'
BEGIN;
SET LOCAL app.is_service_account = 'true';
INSERT INTO ibex_core.memories (org_id, agent_id, content, content_hash, content_tokens, status)
SELECT org_id, id, 'c5a post-target marker', md5('c5a-post-target'), 4, 'active'
FROM ibex_core.agents WHERE org_id = (SELECT id FROM ibex_core.organizations WHERE slug LIKE 'c5a-a-%' LIMIT 1);
COMMIT;
SQL
SWITCHED="$(podman exec "$PG_CID" psql -U ibex -d ibex -Atc \
  'SELECT pg_walfile_name(pg_switch_wal())')"
: "${SWITCHED:?pg_switch_wal returned no WAL segment}"
# Wait until the switched segment is confirmed archived (the live run archived 000000010000000000000004).
archived_ok=false
for _ in $(seq 1 30); do
  archived="$(podman exec "$PG_CID" psql -U ibex -d ibex -Atc \
    "SELECT COALESCE(last_failed_wal,'') || '|' || COALESCE(last_archived_wal,'') FROM pg_stat_archiver")"
  failed="${archived%%|*}"; last="${archived##*|}"
  if [[ "$last" == "$SWITCHED" && "$failed" != "$last" ]]; then
    archived_ok=true
    break
  fi
  sleep 1
done
if [[ "$archived_ok" != true ]]; then
  printf 'WAL segment %s was not archived within 30s (last_archived_wal=%s last_failed_wal=%s)\n' \
    "$SWITCHED" "${last:-}" "${failed:-}" >&2
  exit 1
fi
```

Create and chown the scratch volume (`999:999` for the postgres image uid), then run the restore
script. Export credentials from the 0600 env file with the repository's dotenv reader; nothing below
prints a secret or puts one on a command line. `$DIR/.env` is already a symlink to the 0600
`$DIR/env` beside `$DIR/compose.yml`, so the script's internal `compose -f "$COMPOSE_FILE"` discovery
calls without `--env-file` auto-load the generated Compose inputs in a clean shell.

```bash
podman volume rm -f "$SCRATCH_VOL" >/dev/null 2>&1 || true
podman volume create "$SCRATCH_VOL" >/dev/null
podman run --rm --pull=never --user 0:0 -v "$SCRATCH_VOL:/data" docker.io/library/alpine:3.21 \
  sh -c 'chown -R 999:999 /data' >/dev/null

ibex_env_value() { python3 infra/scripts/lib/dotenv.py "$1" <"$DIR/env"; }
PGBACKREST_REPO1_CIPHER_PASS="$(ibex_env_value PGBACKREST_REPO1_CIPHER_PASS)"
: "${PGBACKREST_REPO1_CIPHER_PASS:?empty}"
PGBACKREST_REPO1_S3_KEY="$(ibex_env_value IBEX_OBJECTSTORE_ACCESS_KEY)"
: "${PGBACKREST_REPO1_S3_KEY:?empty}"
PGBACKREST_REPO1_S3_KEY_SECRET="$(ibex_env_value IBEX_OBJECTSTORE_SECRET_KEY)"
: "${PGBACKREST_REPO1_S3_KEY_SECRET:?empty}"
export PGBACKREST_REPO1_CIPHER_PASS PGBACKREST_REPO1_S3_KEY PGBACKREST_REPO1_S3_KEY_SECRET

export IBEX_CONTAINER_CLI=podman
export COMPOSE_FILE="$DIR/compose.yml"
export PGBACKREST_CONF="$DIR/pgbackrest/pgbackrest.conf"
export PGBACKREST_STANZA="$STANZA"
export PGBACKREST_IMAGE=localhost/ibex-v1-postgres:local
export PGBACKREST_RESTORE_USER=postgres
export PGBACKREST_RESTORE_TARGET="$(cat "$DIR/target")"
export PGBACKREST_RESTORE_SCRATCH_VOLUME="$SCRATCH_VOL"
export PGBACKREST_RESTORE_REPORT="$DIR/pitr-report.json"
# Empty lets the producer derive local-podman-scratch from podman + scratch.
export IBEX_DRILL_ENVIRONMENT_CLASS=""

bash infra/scripts/platform/pgbackrest-restore.sh >"$DIR/transcript.txt" 2>&1
```

To repeat the row-level target discrimination on the restored volume, start it separately with
archiving disabled (as the transcript's printed next step shows) and inspect:

```bash
podman run -d --name ibex-c5a-inspect --network ibex-c5a-ev1-internal --user postgres \
  -e PGBACKREST_REPO1_CIPHER_PASS -e PGBACKREST_REPO1_S3_KEY -e PGBACKREST_REPO1_S3_KEY_SECRET \
  -v "$SCRATCH_VOL:/var/lib/postgresql/data" \
  -v "$DIR/pgbackrest/pgbackrest.conf:/etc/pgbackrest/pgbackrest.conf:ro" \
  localhost/ibex-v1-postgres:local postgres -c archive_mode=off
# wait until ready, then:
podman exec ibex-c5a-inspect psql -U ibex -d ibex -Atc \
  "SELECT content FROM ibex_core.memories ORDER BY content"
podman exec ibex-c5a-inspect psql -U ibex -d ibex -Atc \
  "SELECT COUNT(*) FROM ibex_core.organizations WHERE deleted_at IS NULL"
podman rm -f ibex-c5a-inspect
```

Cleanup (the restore script's `EXIT` trap removes its verification container; remove the scratch
volume, stack containers, source/objectstore volumes, network and temp dir):

```bash
podman ps -aq --filter 'name=ibex-c5a-ev1' | xargs -r podman rm -f
podman volume rm -f "$SCRATCH_VOL"
compose down -v --remove-orphans
podman volume rm -f ibex-c5a-ev1_objectstore-data ibex-c5a-ev1_postgres-data
podman network rm ibex-c5a-ev1-internal
rm -rf "$DIR"
# Verification that no leftovers remain:
podman ps -a --filter 'name=ibex-c5a-ev1' --format '{{.Names}}'
podman volume ls --filter 'name=ibex-c5a-ev1' --format '{{.Name}}'
podman network ls --filter 'name=ibex-c5a-ev1' --format '{{.Name}}'
```

For the live evidence run, cleanup was performed after capture and all three checks returned no
`ibex-c5a-ev1` containers, volumes or network, and the temp dir was removed.

## Post-run note

`pitr-run-transcript.txt` is the verbatim stdout/stderr captured from the live run. `pitr-report.json`
was written by the producer (`pgbackrest-restore.sh` → `pitr_report.sh` → `restore_drill_report.py`);
after capture, only a top-level `evidence_note` string was appended to record the source commit/tree,
the same-host targeted scratch restore, the measured two-org RLS isolation, the absence of an RPO/RTO
claim, the isolated disposable stack/cleanup, and the open P0-10 / unresolved `35:444`/`37:51`
conflict. Every measured field is producer-written and unchanged.
