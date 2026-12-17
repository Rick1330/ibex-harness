# Runbook: MinIO / S3 object store down (P2)

**Scope.** The object store backs the pgBackRest repository used by
`make v1-backup` (bucket `ibex-pgbackrest`). In the dev stack and an
operator-configured deployment the worker capture archive target is
`ibex-sessions` (`S3_BUCKET_SESSIONS`, defaulted in
`services/worker/app/objectstore_client.py`:29,124-135), configured with
`S3_ENDPOINT` and envelope-encrypted with `S3_MASTER_KEY_B64` for archived
blobs. `infra/scripts/stack-init.sh`:68 also provisions the declared
`ibex-exports` bucket from `infra/compose/dev/.env.example`:40, but no current
runtime service reads `S3_BUCKET_EXPORTS` or writes export archives to it.
In-profile pgBackRest uses `http://objectstore:9000`
(`engineering/DEPLOYMENT.md`:305-317).

**Profile reality.** MinIO runs in `infra/compose/dev/docker-compose.yml`:67-101
and the host dev overlay (`infra/compose/overlays/host/dev.yml`:46-65). The
supported `v1-single-node` profile also defines a MinIO service, `objectstore`
(`infra/compose/v1-single-node/compose.yml`:140-170), with
`objectstore-volume-init` (`:177-185`), `objectstore-init` (`:209-230`) and
volume `objectstore-data` (`:154`, declared `:776`). In `v1-single-node` it is
the pgBackRest backup repository only: `objectstore-init` creates only
`ibex-pgbackrest` (`:224-225`), and `ibex-sessions` is not created because no
service in that profile sets worker `S3_*` variables (`:206-208`;
`engineering/DEPLOYMENT.md`:305-317). Worker capture/archive is not wired into
v1, so `S3_ENDPOINT` is unset there unless an operator configures that path and
creates the bucket separately. ADR-0097 §10 treats ClickHouse and MinIO/S3
projections as optional/default off
(`engineering/adr/0097-v1-supported-profile.md`:215); in-profile `objectstore` is
the backup repository, not that optional projection.

## Symptoms

- Capture/redaction archives are missing for new sessions.
- Org deletion cannot purge object-store copies and stays incomplete.
- `make v1-backup` / pgBackRest fails against its S3 repository.
- Worker capture tasks log `S3_ENDPOINT unset` / `MASTER_KEY` / transport errors.

## Detection

1. Liveness of the dev MinIO: `curl -fsS http://127.0.0.1:9100/minio/health/live`
   (the container healthcheck uses `mc ready local`, which probes
   `/minio/health/cluster` instead,
   `infra/compose/dev/docker-compose.yml`:92-101).
2. Bucket existence: in dev the worker capture archive target is `ibex-sessions`
   (`services/worker/app/objectstore_client.py`:29,124-135;
   `services/worker/app/config.py`:324-327;
   `infra/compose/dev/.env.example`:39-40). `infra/scripts/stack-init.sh`:68
   also provisions the declared `ibex-exports` bucket, but no current runtime
   service reads `S3_BUCKET_EXPORTS` or writes export archives to it, so a
   missing `ibex-exports` bucket is not an active upload failure in current code.
   In `v1-single-node` only `ibex-pgbackrest` is provisioned
   (`infra/compose/v1-single-node/compose.yml`:209-225). A reachable endpoint
   with a missing `ibex-sessions` bucket (or `ibex-pgbackrest` in v1) fails the
   respective upload or backup.
3. pgBackRest: `pgbackrest --config=<conf> --stanza=ibex-main info` (the backup
   script runs this after every backup,
   `infra/scripts/platform/pgbackrest-backup.sh`:153-154). A failed `repo1-s3`
   connect means the backup is not running.
4. Worker capture behaviour. **Redaction captures** handled by `_persist_redacted`
   swallow a missing `S3_ENDPOINT` or master key: the `RuntimeError` is caught and
   the upload skipped
   (`services/worker/app/tasks/capture_redaction.py`:250-263,307-312).
   **Full-archive captures** handled by `_archive_payload` do **not** catch it, so
   the same error propagates and fails the task (`:335-356`). Absence of a
   redaction archive is not proof the store is healthy.

## First response

1. Confirm the endpoint is reachable and the bucket exists; restart the store
   only after that check.
2. If the failure is credential-related (access/secret key), fix the operator
   configuration; do not rotate the envelope master key to clear an auth error.
3. If pgBackRest cannot reach the store, the backup did not run. Treat the last
   successful backup as the recovery point and escalate; do not start a restore
   against a repository you cannot read.

## Recovery

- **Dev MinIO down:** `docker compose -f infra/compose/dev/docker-compose.yml up -d minio`
  (it depends on `minio-init` for volume chown,
  `docker-compose.yml`:67-74,89-91), then re-check the health path and buckets.
- **Missing bucket:** in dev, recreate `ibex-sessions` with `make stack-init`
  (`infra/scripts/stack-init.sh`:68-96; it also creates the declared
  `ibex-exports` bucket) and re-run the failed capture. In `v1-single-node` the
  only provisioned bucket is `ibex-pgbackrest`; recreate it with
  `mc mb --ignore-existing` or re-run `objectstore-init`
  (`infra/compose/v1-single-node/compose.yml`:209-225), then re-run the backup.
- **Encrypted blob cannot be read:** this is a master-key problem, not an object
  store problem, and the key is the **archive** key — `S3_MASTER_KEY_B64` (or its
  alias `OBJECTSTORE_MASTER_KEY_B64`), read in
  `services/worker/app/objectstore_client.py`:137-143. That is **not**
  `IBEX_CREDENTIALS_MASTER_KEY`, which decrypts provider credentials (see the
  restore and master-key runbooks). Point recovery at the archive key; the
  archive is unrecoverable without the key that sealed it.
- **Org-deletion purge incomplete:** after the store recovers, re-run the
  deletion job targeting the recorded object URIs; do not mark the org deleted
  while copies remain.

## Escalation

- Escalate to infrastructure when the S3 endpoint or its credentials are the
  owner's, and to security when archives appear under an unexpected bucket or
  prefix.
- Escalate to the owner if `v1-single-node` is expected to provide capture/export
  archive storage: its `objectstore` service exists only for pgBackRest and
  creates only `ibex-pgbackrest`.

## Evidence to keep

- Health-probe output and bucket listing.
- The exact `pgbackrest info` output before and after recovery.
- The object URIs the deletion/capture job reported, with the org id.
- Whether an archive was skipped silently versus failed loudly.
