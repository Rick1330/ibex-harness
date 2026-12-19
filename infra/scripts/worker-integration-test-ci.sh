#!/usr/bin/env bash
# Run services/worker integration tests (Redis + Postgres + optional CH/MinIO multistore).
# Pass --check-redis-env to validate the dedicated Redis endpoint guard and exit.
set -euo pipefail

_TEST_REDIS_HOST="127.0.0.1"
_TEST_REDIS_PORT="6380"

_fail_redis_guard() {
  echo "worker integration Redis guard: $*" >&2
  exit 2
}

_require_dedicated_db() {
  local name="$1"
  local value="$2"
  if [[ -z "$value" ]]; then
    _fail_redis_guard "$name must not be empty"
  fi
  if [[ ! "$value" =~ ^([1-9]|1[0-5])$ ]]; then
    _fail_redis_guard "$name must be a Redis DB index between 1 and 15 without leading zeros (got $value)"
  fi
}

if [[ "${IBEX_TEST_REDIS_PORT+x}" == x && "${IBEX_TEST_REDIS_PORT}" != "6380" ]]; then
  _fail_redis_guard "IBEX_TEST_REDIS_PORT override is not supported; the dedicated test Redis port is fixed at 6380"
fi
if [[ "${REDIS_DB_QUEUE+x}" == x ]]; then
  _QUEUE_DB="$REDIS_DB_QUEUE"
else
  _QUEUE_DB="1"
fi
if [[ "${REDIS_DB_RESULTS+x}" == x ]]; then
  _RESULTS_DB="$REDIS_DB_RESULTS"
else
  _RESULTS_DB="3"
fi
_require_dedicated_db REDIS_DB_QUEUE "$_QUEUE_DB"
_require_dedicated_db REDIS_DB_RESULTS "$_RESULTS_DB"
if [[ "$_QUEUE_DB" == "$_RESULTS_DB" ]]; then
  _fail_redis_guard "REDIS_DB_QUEUE and REDIS_DB_RESULTS must be distinct (both $_QUEUE_DB)"
fi

_EXPECTED_REDIS_URL="redis://${_TEST_REDIS_HOST}:${_TEST_REDIS_PORT}/0"
_EXPECTED_BROKER_URL="redis://${_TEST_REDIS_HOST}:${_TEST_REDIS_PORT}/${_QUEUE_DB}"
_EXPECTED_RESULT_URL="redis://${_TEST_REDIS_HOST}:${_TEST_REDIS_PORT}/${_RESULTS_DB}"

if [[ "${REDIS_URL+x}" == x && "$REDIS_URL" != "$_EXPECTED_REDIS_URL" ]]; then
  _fail_redis_guard "REDIS_URL must be non-empty and equal dedicated test endpoint $_EXPECTED_REDIS_URL"
fi
if [[ "${IBEX_WORKER_BROKER_URL+x}" == x && "$IBEX_WORKER_BROKER_URL" != "$_EXPECTED_BROKER_URL" ]]; then
  _fail_redis_guard "IBEX_WORKER_BROKER_URL must be non-empty and equal dedicated test endpoint $_EXPECTED_BROKER_URL"
fi
if [[ "${IBEX_WORKER_RESULT_BACKEND+x}" == x && "$IBEX_WORKER_RESULT_BACKEND" != "$_EXPECTED_RESULT_URL" ]]; then
  _fail_redis_guard "IBEX_WORKER_RESULT_BACKEND must be non-empty and equal dedicated test endpoint $_EXPECTED_RESULT_URL"
fi
if [[ "${IBEX_EXTRACTION_REDIS_URL+x}" == x && "$IBEX_EXTRACTION_REDIS_URL" != "$_EXPECTED_REDIS_URL" ]]; then
  _fail_redis_guard "IBEX_EXTRACTION_REDIS_URL must be non-empty and equal dedicated test endpoint $_EXPECTED_REDIS_URL"
fi
if [[ "${IBEX_WORKER_REDIS_URL+x}" == x && "$IBEX_WORKER_REDIS_URL" != "$_EXPECTED_REDIS_URL" ]]; then
  _fail_redis_guard "IBEX_WORKER_REDIS_URL must be non-empty and equal dedicated test endpoint $_EXPECTED_REDIS_URL"
fi
if [[ "${IBEX_WORKER_REDIS_DB_QUEUE+x}" == x && "$IBEX_WORKER_REDIS_DB_QUEUE" != "$_QUEUE_DB" ]]; then
  _fail_redis_guard "IBEX_WORKER_REDIS_DB_QUEUE must be non-empty and equal selected queue DB index $_QUEUE_DB"
fi
if [[ "${IBEX_WORKER_REDIS_DB_RESULTS+x}" == x && "$IBEX_WORKER_REDIS_DB_RESULTS" != "$_RESULTS_DB" ]]; then
  _fail_redis_guard "IBEX_WORKER_REDIS_DB_RESULTS must be non-empty and equal selected results DB index $_RESULTS_DB"
fi

export REDIS_URL="$_EXPECTED_REDIS_URL"
export REDIS_DB_QUEUE="$_QUEUE_DB"
export REDIS_DB_RESULTS="$_RESULTS_DB"

if [[ "${1:-}" == "--check-redis-env" ]]; then
  exit 0
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORKER_DIR="$ROOT/services/worker"

if [[ ! -f "$WORKER_DIR/pyproject.toml" ]]; then
  echo "services/worker not present — worker integration tests required in CI" >&2
  exit 1
fi

export POSTGRES_TEST_DSN="${POSTGRES_TEST_DSN:-postgres://ibex:ibex@127.0.0.1:${IBEX_TEST_POSTGRES_PORT:-5433}/ibex_test?sslmode=disable}"

export POSTGRES_DSN="${POSTGRES_TEST_DSN}"
export POSTGRES_MIGRATE_DSN="${POSTGRES_MIGRATE_DSN:-${POSTGRES_TEST_DSN}}"

cd "$ROOT"
bash "$ROOT/infra/scripts/db-migrate.sh" up

# Multi-store org-deletion absence tests (pytest skips if env incomplete).
if [[ -n "${CLICKHOUSE_DSN:-}" ]]; then
  if [[ -z "${CLICKHOUSE_MIGRATE_DSN:-}" ]]; then
    if [[ -n "${CLICKHOUSE_NATIVE_DSN:-}" ]]; then
      export CLICKHOUSE_MIGRATE_DSN="${CLICKHOUSE_NATIVE_DSN}"
    elif [[ "${CLICKHOUSE_DSN}" == http* ]] || [[ "${CLICKHOUSE_DSN}" == https* ]]; then
      echo "CLICKHOUSE_MIGRATE_DSN (native) required when CLICKHOUSE_DSN is HTTP" >&2
      exit 1
    else
      export CLICKHOUSE_MIGRATE_DSN="${CLICKHOUSE_DSN}"
    fi
  fi
  bash "$ROOT/infra/scripts/clickhouse-migrate.sh" up
  export IBEX_ORG_DELETION_MULTISTORE_TEST="${IBEX_ORG_DELETION_MULTISTORE_TEST:-1}"
  export IBEX_ORG_DELETION_DEPLOYED_STORES="${IBEX_ORG_DELETION_DEPLOYED_STORES:-postgres,clickhouse,redis,objectstore}"
fi

if [[ -n "${S3_ENDPOINT:-}" ]]; then
  export S3_ALLOW_INSECURE_HTTP="${S3_ALLOW_INSECURE_HTTP:-1}"
  export S3_ACCESS_KEY="${S3_ACCESS_KEY:-minioadmin}"
  export S3_SECRET_KEY="${S3_SECRET_KEY:-minioadmin}"
  export S3_BUCKET_SESSIONS="${S3_BUCKET_SESSIONS:-ibex-sessions}"
  export S3_REGION="${S3_REGION:-us-east-1}"
  if [[ -z "${S3_MASTER_KEY_B64:-}" ]]; then
    S3_MASTER_KEY_B64="$(python3 -c 'import base64,os; print(base64.b64encode(os.urandom(32)).decode())')"
    export S3_MASTER_KEY_B64
  fi
fi

cd "$WORKER_DIR"
bash "$ROOT/infra/scripts/worker-uv-sync.sh"
.venv/bin/pytest -q -m integration
