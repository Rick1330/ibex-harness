#!/usr/bin/env bash
# w85-tenancy-profile.sh — start, inspect and remove one isolated v1-single-node
# run for the W8.5 two-tenant browser journey, without touching the operator's
# supported profile.
#
# Why a launcher and not `make v1-up`
#
#   `make v1-*` and `infra/scripts/dev-tool.sh v1` drive a single Compose file
#   and cannot carry `-p` or a second `-f` (compose_files in dev-tool.sh emits
#   only `-f <profile> --env-file <profile .env>`). The profile also hardcodes
#   its internal network name (`ibex-v1-single-node-internal`), which `-p` does
#   not scope: a second project that joins that bridge can resolve the operator's
#   `postgres`. `dev-tool.sh v1 down -v` forwards `-v`, so the wrong project here
#   deletes the operator's volumes.
#
#   This script therefore owns every Compose invocation. One run id selects one
#   project name (`ibex-w85-<run-id>`), one network name
#   (`ibex-w85-<run-id>-internal`) and one directory under a temp base. A
#   generated overlay displaces the network name, the ten file secrets, the
#   bootstrap credential directory and the pgBackRest configuration directory;
#   every one of those would otherwise be the operator's own. A run id must be
#   unique across concurrent runs: the names derive from it alone, not from the
#   base directory.
#
# What each mode may do
#
#   --render-only (default)  generate the run's material and prove the render is
#                            isolated. It creates only directories inside its own
#                            run directory; it never creates a container, network
#                            or volume, and never deletes one. A failed run is
#                            removed rather than left holding generated keys.
#   --up                     not implemented in this slice. It fails closed rather
#                            than starting a profile the harness cannot yet drive
#                            through provisioning and teardown unverified.
#   --teardown RUN_ID        remove exactly one run: re-prove the overlay on
#                            disk is the isolated one, drive `down -v` on the
#                            run's own project and overlay, then remove the run
#                            directory. It refuses anything it did not create and
#                            anything whose names do not match the run id. The
#                            edge port is always derived from the run, never from
#                            the caller's flag or environment.
#
# Secrets
#
#   Every value comes from infra/scripts/gen-v1-secrets.sh, redirected with the
#   supported IBEX_V1_* overrides into the run directory. The generator refuses
#   unsafe directories, stages every write atomically and never prints a value.
#   This script never reads, prints or uploads a secret; it reports paths only.
#   The operator's .env, secrets/, certs/, bootstrap/ and pgBackRest directory
#   are never read, written or rotated.
#
# Environments
#
#   Compose gives the process environment precedence over --env-file, so an
#   exported POSTGRES_PASSWORD (or any other interpolated name) would silently
#   render a stack that disagrees with the run's own .env. Every name the profile
#   interpolates is cleared before each Compose call, except the two the run
#   pins: IBEX_V1_BOOTSTRAP_DIR and IBEX_EDGE_PORT.
#
# Engine selection
#
#   IBEX_W85_COMPOSE_CLI overrides the Compose front-end as one command line
#   (`podman compose`, `docker compose`, or a stub in the test suite). It is a
#   test seam: the value is word-split and executed, never evaluated by a shell,
#   so it must only ever come from a trusted caller. Otherwise the same detection
#   dev-tool.sh uses applies: docker when its Compose plugin and daemon are
#   reachable, else podman compose, else a clear failure.
#
# Usage:
#   infra/scripts/w85-tenancy-profile.sh [--render-only] [--run-id ID]
#                                        [--run-base DIR] [--edge-port PORT]
#   infra/scripts/w85-tenancy-profile.sh --teardown RUN_ID
#   infra/scripts/w85-tenancy-profile.sh --up            (refused: not implemented)
#
# Environment:
#   IBEX_W85_RUN_BASE     parent of the run directory (default: ${TMPDIR:-/tmp})
#   IBEX_W85_EDGE_PORT    edge HTTPS port written into the run's .env
#                         (default: 18443; must be >= 1024 for a rootless engine)
#   IBEX_W85_COMPOSE_CLI  Compose front-end override (one command line)
#   IBEX_RUNTIME          docker | podman | auto (as in dev-tool.sh)
set -euo pipefail
# Every file this script creates holds run material, and the teardown path also
# writes a render that carries credential values. The umask is process-wide so
# no code path can be missed.
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"

COMPOSE_FILE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
GEN_SECRETS="$ROOT_DIR/infra/scripts/gen-v1-secrets.sh"
DOTENV="$ROOT_DIR/infra/scripts/lib/dotenv.py"
RENDER_CHECK="$ROOT_DIR/infra/scripts/lib/w85-render-check.py"

SHIPPED_PROJECT="ibex-v1-single-node"
SHIPPED_NETWORK="ibex-v1-single-node-internal"
PROJECT_PREFIX="ibex-w85-"
RUN_ID_RE='^[a-z0-9]{8,32}$'
MARKER_NAME=".w85-run"
OVERLAY_NAME="compose.override.yml"

# The ten file secrets the profile mounts. Their order is irrelevant; the set is
# the contract, and lib/w85-render-check.py validates the same set.
SECRET_KEYS=(
  auth.crt
  auth.key
  ca.crt
  edge.crt
  edge.key
  jwt_private.pem
  jwt_public.pem
  policy_private.pem
  policy_public_keys.json
  redis.conf
)

# Every variable infra/compose/v1-single-node/compose.yml interpolates. The test
# suite re-derives this list from the Compose file, so a new interpolation that
# is not cleared here fails the suite rather than leaking an ambient value into
# the run.
PINNED_ENV_VARS=(IBEX_V1_BOOTSTRAP_DIR IBEX_EDGE_PORT)
PROFILE_ENV_VARS=(
  DASHBOARD_CSRF_SECRET
  IBEX_ALLOWED_ORIGINS
  IBEX_AUTH_DB_PASSWORD
  IBEX_AUTH_ISSUE_TOKEN
  IBEX_AUTH_LIFECYCLE_TOKEN
  IBEX_BOOTSTRAP_AGENT_NAME
  IBEX_BOOTSTRAP_AGENT_SLUG
  IBEX_BOOTSTRAP_ALLOW_SECOND_ORG
  IBEX_BOOTSTRAP_DB_PASSWORD
  IBEX_BOOTSTRAP_ORG_NAME
  IBEX_BOOTSTRAP_ORG_SLUG
  IBEX_BOOTSTRAP_PAT_NAME
  IBEX_BOOTSTRAP_USER_EMAIL
  IBEX_BOOTSTRAP_USER_NAME
  IBEX_CONTEXT_GRPC_SERVICE_TOKEN
  IBEX_CREDENTIALS_MASTER_KEY
  IBEX_EDGE_PORT
  IBEX_EMBEDDING_API_TOKEN
  IBEX_ENV
  IBEX_LLM_MODE
  IBEX_MEMORY_API_TOKEN
  IBEX_OBJECTSTORE_ACCESS_KEY
  IBEX_OBJECTSTORE_SECRET_KEY
  IBEX_OPERATOR_CURSOR_SECRET
  IBEX_OPERATOR_FEATURE_ENABLED
  IBEX_RUNTIME_DB_PASSWORD
  IBEX_V1_BOOTSTRAP_DIR
  IBEX_V1_TEI_HEALTH_RETRIES
  IBEX_V1_TEI_START_PERIOD
  IBEX_WORKER_DB_PASSWORD
  IBEX_WORKER_ENQUEUE_API_TOKEN
  NUXT_PUBLIC_IBEX_ENV
  OPENAI_API_KEY
  PGBACKREST_REPO1_CIPHER_PASS
  POSTGRES_DB
  POSTGRES_PASSWORD
  POSTGRES_USER
  REDIS_PASSWORD
)

die() {
  printf 'w85-tenancy-profile.sh: %s\n' "$*" >&2
  exit 1
}

# dief is die with a printf format, used wherever the message carries a value a
# caller supplied: %q keeps control bytes from rewriting the terminal or a log.
dief() {
  local format="$1"
  shift
  # shellcheck disable=SC2059 # the format is a literal at every call site, and %q is the point of this helper
  printf "w85-tenancy-profile.sh: $format\n" "$@" >&2
  exit 1
}

usage() {
  sed -n '/^# Usage:/,/^#   IBEX_RUNTIME/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

# --- arguments -------------------------------------------------------------

ACTION="render"
RUN_ID=""
TEARDOWN_ID=""
PROJECT=""
NETWORK=""
RUN_ROOT=""
RUN_BASE="${IBEX_W85_RUN_BASE:-${TMPDIR:-/tmp}}"
EDGE_PORT="${IBEX_W85_EDGE_PORT:-18443}"
EDGE_PORT_EXPLICIT=0
if [[ -n "${IBEX_W85_EDGE_PORT:-}" ]]; then
  EDGE_PORT_EXPLICIT=1
fi
CREATED_HERE=0
RENDER_OK=0
COMPOSE_ENV_ARGS=()

parse_args() {
  local arg
  while (($#)); do
    arg="$1"
    case "$arg" in
      --render-only) ACTION="render" ;;
      --up) ACTION="up" ;;
      --teardown)
        ACTION="teardown"
        shift
        local value="${1:-}"
        [[ -n "$value" ]] || die "--teardown requires a run id"
        TEARDOWN_ID="$value"
        ;;
      --run-id)
        shift
        local value="${1:-}"
        [[ -n "$value" ]] || die "--run-id requires a value"
        RUN_ID="$value"
        ;;
      --run-base)
        shift
        local value="${1:-}"
        [[ -n "$value" ]] || die "--run-base requires a value"
        RUN_BASE="$value"
        ;;
      --edge-port)
        shift
        local value="${1:-}"
        [[ -n "$value" ]] || die "--edge-port requires a value"
        EDGE_PORT="$value"
        EDGE_PORT_EXPLICIT=1
        ;;
      -h | --help)
        usage
        exit 0
        ;;
      *) dief "unknown argument: %q (see --help)" "$arg" ;;
    esac
    shift
  done
}

validate_run_id() {
  local run_id="$1" why="$2"
  [[ "$run_id" =~ $RUN_ID_RE ]] || dief "$why: run id must match $RUN_ID_RE (got: %q)" "$run_id"
}

validate_edge_port() {
  # A canonical decimal is required before any arithmetic runs: bash reads a
  # leading zero as octal, so `08` failed the comparison itself, the `if` saw a
  # non-zero status, and the range guard was skipped.
  [[ "$EDGE_PORT" =~ ^[1-9][0-9]{3,4}$ ]] ||
    dief "--edge-port must be a canonical decimal port between 1024 and 65535 (got: %q)" "$EDGE_PORT"
  if ((10#$EDGE_PORT < 1024 || 10#$EDGE_PORT > 65535)); then
    dief "--edge-port must be between 1024 and 65535 (got: %q); a rootless engine cannot bind below 1024" "$EDGE_PORT"
  fi
}

# resolve_edge_port binds one run id to one edge port. The marker records the
# port the run was created with, so a re-render that omits --edge-port adopts it
# instead of silently rewriting the generated .env and the CORS origin derived
# from it. An explicit port that disagrees is refused, never applied.
# recorded_edge_port prints the port the run was created with: the marker's
# record, or — for a run created before the marker carried it — the value the
# generator wrote into the run's own .env. It prints nothing when neither
# records one, so the caller can refuse instead of inventing a default.
recorded_edge_port() {
  local from_marker=""
  if [[ -f "$MARKER" ]]; then
    from_marker="$(marker_value "$MARKER" edge_port)"
  fi
  if [[ -n "$from_marker" ]]; then
    printf '%s\n' "$from_marker"
    return 0
  fi
  if [[ -f "$ENV_FILE" ]]; then
    python3 "$DOTENV" IBEX_EDGE_PORT <"$ENV_FILE" 2>/dev/null || true
  fi
}

resolve_edge_port() {
  local recorded
  recorded="$(recorded_edge_port)"
  if [[ -n "$recorded" ]]; then
    [[ "$recorded" =~ ^[1-9][0-9]{3,4}$ ]] ||
      # The recorded value is not echoed: a hand-edited .env can interpolate a
      # secret into it, and this message must never be the thing that prints one.
      dief "the run records an invalid edge port in %q; refusing to continue" "$RUN_ROOT"
  fi
  if [[ -n "$recorded" ]]; then
    # A run keeps the port it was created with. A render that names a different
    # one is refused; teardown never consults the flag, because it needs the
    # run's recorded port only to keep the Compose environment consistent.
    if [[ "$ACTION" == "render" ]] && ((EDGE_PORT_EXPLICIT)) && [[ "$EDGE_PORT" != "$recorded" ]]; then
      validate_edge_port
      dief "refusing to change the edge port of run %q: it was created with %q; pass --edge-port %q or omit the flag" \
        "$RUN_ID" "$recorded" "$recorded"
    fi
    EDGE_PORT="$recorded"
    validate_edge_port
    return 0
  fi
  if [[ -f "$MARKER" || -f "$ENV_FILE" ]]; then
    dief "cannot determine the edge port recorded for %q; refusing to invent one" "$RUN_ROOT"
  fi
  validate_edge_port
}

# canonical_run_base resolves the parent directory of the run and refuses one
# that would put the run's secrets inside the repository. A symlinked or relative
# base is canonicalised first, because the bootstrap-directory validator refuses
# a non-canonical override and the run's own .env must describe the real path.
canonical_run_base() {
  [[ "$RUN_BASE" == /* ]] || dief "--run-base must be an absolute path (got: %q)" "$RUN_BASE"
  [[ "$RUN_BASE" != "/" ]] || die "--run-base must not be the filesystem root"
  # ASCII with no colon: the values reach a generated YAML file and a bind mount
  # specification, where a quote, a newline or a colon changes the meaning.
  [[ "$RUN_BASE" =~ ^/[A-Za-z0-9._/-]+$ ]] ||
    dief "--run-base may contain only ASCII letters, digits, '.', '_', '/' and '-' (got: %q)" "$RUN_BASE"
  [[ -d "$RUN_BASE" ]] || dief "--run-base is not a directory: %q" "$RUN_BASE"
  RUN_BASE="$(realpath -m -- "$RUN_BASE")"
  # Re-check the resolved path: a base that is itself a symlink could otherwise
  # smuggle bytes past the guard above and into the generated YAML.
  [[ "$RUN_BASE" != "/" ]] || die "--run-base must not be the filesystem root"
  [[ "$RUN_BASE" =~ ^/[A-Za-z0-9._/-]+$ ]] ||
    dief "--run-base resolves to a path outside the permitted character set (%q)" "$RUN_BASE"
  local repo_real
  repo_real="$(realpath -m -- "$ROOT_DIR")"
  if [[ "$RUN_BASE/" == "$repo_real"/* ]]; then
    dief "--run-base resolves inside the repository (%q); the run owns secret material and must live outside it" "$RUN_BASE"
  fi
}

# --- engine selection ------------------------------------------------------

resolve_compose_cli() {
  if [[ -n "${IBEX_W85_COMPOSE_CLI:-}" ]]; then
    read -r -a COMPOSE_CLI <<<"$IBEX_W85_COMPOSE_CLI"
    ((${#COMPOSE_CLI[@]})) || die "IBEX_W85_COMPOSE_CLI is empty"
    return 0
  fi
  case "${IBEX_RUNTIME:-auto}" in
    docker)
      command -v docker >/dev/null 2>&1 || die "IBEX_RUNTIME=docker but the docker CLI is missing"
      docker compose version >/dev/null 2>&1 || die "IBEX_RUNTIME=docker but the Compose plugin is missing"
      COMPOSE_CLI=(docker compose)
      ;;
    podman)
      command -v podman >/dev/null 2>&1 || die "IBEX_RUNTIME=podman but the podman CLI is missing"
      podman compose version >/dev/null 2>&1 || die "IBEX_RUNTIME=podman but podman compose is missing"
      COMPOSE_CLI=(podman compose)
      ;;
    auto)
      if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
        COMPOSE_CLI=(docker compose)
      elif command -v podman >/dev/null 2>&1 && podman compose version >/dev/null 2>&1; then
        COMPOSE_CLI=(podman compose)
      else
        die "no supported Compose front-end found; set IBEX_W85_COMPOSE_CLI or install Docker Compose v2 / podman compose"
      fi
      ;;
    *) die "IBEX_RUNTIME must be docker, podman or auto (got: ${IBEX_RUNTIME:-})" ;;
  esac
}

# compose_env_args builds the `env` prefix shared by every Compose call: the
# Compose selection variables, then every interpolated name except the ones the
# run pins. Built once so no call site can forget one.
build_compose_env_args() {
  local -a args=(-u COMPOSE_FILE -u COMPOSE_PROJECT_NAME -u COMPOSE_PROFILES -u COMPOSE_ENV_FILES)
  local name pinned
  for name in "${PROFILE_ENV_VARS[@]}"; do
    pinned=0
    for candidate in "${PINNED_ENV_VARS[@]}"; do
      [[ "$name" == "$candidate" ]] && pinned=1
    done
    ((pinned)) || args+=(-u "$name")
  done
  COMPOSE_ENV_ARGS=("${args[@]}")
}

# --- run selection ---------------------------------------------------------

# select_run derives every name from one validated run id and refuses a derived
# name that collides with the shipped profile. It sets PROJECT, NETWORK,
# RUN_ROOT, ENV_FILE, SECRETS_DIR, CERTS_DIR, PGBACKREST_DIR, BOOTSTRAP_DIR,
# OVERLAY and MARKER.
select_run() {
  local run_id="$1" why="$2"
  validate_run_id "$run_id" "$why"
  canonical_run_base

  RUN_ID="$run_id"
  PROJECT="${PROJECT_PREFIX}${run_id}"
  NETWORK="${PROJECT_PREFIX}${run_id}-internal"
  RUN_ROOT="$RUN_BASE/${PROJECT_PREFIX}${run_id}"

  [[ "$PROJECT" != "$SHIPPED_PROJECT" ]] || die "refusing to run as the shipped project $SHIPPED_PROJECT"
  [[ "$NETWORK" != "$SHIPPED_NETWORK" ]] || die "refusing to run on the shipped network $SHIPPED_NETWORK"

  ENV_FILE="$RUN_ROOT/.env"
  SECRETS_DIR="$RUN_ROOT/secrets"
  CERTS_DIR="$RUN_ROOT/certs"
  PGBACKREST_DIR="$RUN_ROOT/pgbackrest"
  BOOTSTRAP_DIR="$RUN_ROOT/bootstrap"
  OVERLAY="$RUN_ROOT/$OVERLAY_NAME"
  MARKER="$RUN_ROOT/$MARKER_NAME"
}

# --- compose ---------------------------------------------------------------

# compose owns one argument list for every lifecycle call, so no call can omit
# the project name or the overlay, and no ambient variable can override the
# run's env file.
compose() {
  env \
    "${COMPOSE_ENV_ARGS[@]}" \
    IBEX_V1_BOOTSTRAP_DIR="$BOOTSTRAP_DIR" \
    IBEX_EDGE_PORT="$EDGE_PORT" \
    "${COMPOSE_CLI[@]}" \
    -p "$PROJECT" \
    -f "$COMPOSE_FILE" \
    -f "$OVERLAY" \
    --env-file "$ENV_FILE" \
    "$@"
}

# compose_base renders the shipped file alone under the same project name, with
# the bootstrap bind left to the profile default. The comparison then shows the
# operator's directory being displaced rather than two identical paths. The
# bootstrap variable is unset explicitly rather than left to be inherited: an
# exported value would otherwise make the control render depend on it.
compose_base() {
  env \
    "${COMPOSE_ENV_ARGS[@]}" \
    -u IBEX_V1_BOOTSTRAP_DIR \
    IBEX_EDGE_PORT="$EDGE_PORT" \
    "${COMPOSE_CLI[@]}" \
    -p "$PROJECT" \
    -f "$COMPOSE_FILE" \
    --env-file "$ENV_FILE" \
    "$@"
}

# --- material generation ---------------------------------------------------

assert_not_symlink() {
  local path
  for path in "$@"; do
    [[ -L "$path" ]] && dief "refusing: %q is a symbolic link; a reused run directory must contain no links" "$path"
  done
  return 0
}

# assert_plain_file_or_absent refuses a path a later redirect would follow or
# block on. Only an absent path or a regular file is acceptable for an output
# this script truncates: a link truncates its target, and a fifo blocks forever.
assert_plain_file_or_absent() {
  local path
  for path in "$@"; do
    if [[ -L "$path" ]] || { [[ -e "$path" ]] && [[ ! -f "$path" ]]; }; then
      dief "refusing: %q exists and is not a regular file; it would be followed or blocked on" "$path"
    fi
  done
  return 0
}

# assert_run_paths covers every path this script later writes: the directories,
# the three hand-written files and the five redirected outputs. Both the render
# and the teardown path call it before their first write.
assert_run_paths() {
  assert_not_symlink "$RUN_ROOT" "$SECRETS_DIR" "$CERTS_DIR" "$PGBACKREST_DIR" "$BOOTSTRAP_DIR"
  assert_plain_file_or_absent "$ENV_FILE" "$OVERLAY" "$MARKER" \
    "$RUN_ROOT/generate.log" "$RUN_ROOT/render.log" \
    "$RUN_ROOT/render-base.json" "$RUN_ROOT/render-overlay.json" \
    "$RUN_ROOT/render-teardown.json"
}

# assert_private_dir proves the run directory itself is real, owned by this user
# and mode 0700. The teardown path writes the same credential-bearing render the
# render path does, so it must not write into a directory it cannot vouch for.
assert_private_dir() {
  local path="$1" owner mode
  [[ -d "$path" ]] || dief "no run directory at %q" "$path"
  owner="$(stat -c %u -- "$path")" || dief "cannot inspect the run directory %q" "$path"
  mode="$(stat -c %a -- "$path")" || dief "cannot inspect the run directory %q" "$path"
  [[ "$owner" == "$EUID" ]] ||
    dief "refusing: run directory %q is owned by uid %s, not the effective uid %s" "$path" "$owner" "$EUID"
  [[ "$mode" == "700" ]] ||
    dief "refusing: run directory %q has mode %s, expected 0700" "$path" "$mode"
}

# make_run_layout creates the run directory and proves it is the real one. The
# leaf is checked for a symbolic link BEFORE mkdir and chmod: chmod follows a
# link, so tightening one would change a directory outside the run. Canonicality
# is proved before the mode change for the same reason.
make_run_layout() {
  if [[ -e "$RUN_ROOT" ]]; then
    CREATED_HERE=0
  else
    CREATED_HERE=1
  fi
  assert_run_paths

  mkdir -p -- "$RUN_ROOT"
  [[ "$(realpath -m -- "$RUN_ROOT")" == "$RUN_ROOT" ]] ||
    die "the run directory resolves through a symbolic link: $RUN_ROOT"
  chmod 0700 -- "$RUN_ROOT"
}

write_marker() {
  local tmp="$MARKER.tmp.$$"
  {
    printf 'run_id=%s\n' "$RUN_ID"
    printf 'project=%s\n' "$PROJECT"
    printf 'network=%s\n' "$NETWORK"
    printf 'run_base=%s\n' "$RUN_BASE"
    printf 'run_root=%s\n' "$RUN_ROOT"
    printf 'edge_port=%s\n' "$EDGE_PORT"
  } >"$tmp"
  chmod 0600 -- "$tmp"
  mv -f -- "$tmp" "$MARKER"
}

generate_material() {
  local log="$RUN_ROOT/generate.log"
  rm -f -- "$log"
  # TMPDIR is pinned to the base that contains the run: the bootstrap-directory
  # validator accepts an override only inside HOME, XDG_STATE_HOME,
  # XDG_RUNTIME_DIR or TMPDIR, and an unset TMPDIR would leave the run outside
  # every permitted root.
  if ! env \
    IBEX_V1_ENV_FILE="$ENV_FILE" \
    IBEX_V1_SECRETS_DIR="$SECRETS_DIR" \
    IBEX_V1_CERTS_DIR="$CERTS_DIR" \
    IBEX_V1_PGBACKREST_CONF="$PGBACKREST_DIR/pgbackrest.conf" \
    IBEX_V1_BOOTSTRAP_DIR="$BOOTSTRAP_DIR" \
    IBEX_EDGE_PORT="$EDGE_PORT" \
    TMPDIR="$RUN_BASE" \
    bash "$GEN_SECRETS" >"$log" 2>&1; then
    cat "$log" >&2
    die "secret generation failed; the log is $log"
  fi
}

# write_overlay renders the one file that makes the run isolated. Each entry
# overrides exactly one shipped field: the network name (a hardcoded global name
# that `-p` does not scope), the ten secret files, and the two bind sources that
# would otherwise mount operator material. Compose merges `volumes` and `secrets`
# entries by target, so re-declaring one replaces its source and leaves every
# other mount untouched; the render check proves nothing else moved. The write is
# staged and renamed so an interrupted run cannot leave a partial overlay that
# omits the network override.
write_overlay() {
  local tmp="$OVERLAY.tmp.$$"
  {
    printf '# Generated by w85-tenancy-profile.sh for run %s.\n' "$RUN_ID"
    printf '# Test-only: this file lives in the run directory and is never committed.\n'
    printf 'services:\n'
    printf '  postgres:\n'
    printf '    volumes:\n'
    printf '      - "%s:/etc/pgbackrest:ro,z"\n' "$PGBACKREST_DIR"
    printf '  bootstrap:\n'
    printf '    volumes:\n'
    printf '      - "%s:/run/ibex:Z"\n' "$BOOTSTRAP_DIR"
    printf 'secrets:\n'
    local key
    for key in "${SECRET_KEYS[@]}"; do
      printf '  "%s":\n' "$key"
      printf '    file: "%s"\n' "$SECRETS_DIR/$key"
    done
    printf 'networks:\n'
    printf '  internal:\n'
    printf '    name: "%s"\n' "$NETWORK"
  } >"$tmp"
  chmod 0600 -- "$tmp"
  mv -f -- "$tmp" "$OVERLAY"
}

# --- render ----------------------------------------------------------------

# render_and_check renders the shipped profile and the isolated one under the
# same project name and proves the difference is exactly the run-isolation set.
render_and_check() {
  local suffix="$1" check_extra=()
  local base_json="$RUN_ROOT/render-base.json"
  local render_json="$RUN_ROOT/render-$suffix.json"
  local log="$RUN_ROOT/render.log"
  [[ "$suffix" != "overlay" ]] && check_extra=(--skip-secret-existence)
  # A redirect truncates in place and keeps the existing mode, so a stale file
  # written under a wider umask would stay readable. Each output is recreated.
  rm -f -- "$base_json" "$render_json" "$log"

  if ! compose_base config --format json >"$base_json" 2>"$log"; then
    cat "$log" >&2
    die "the shipped render failed; the log is $log"
  fi
  if ! compose config --format json >"$render_json" 2>"$log"; then
    cat "$log" >&2
    die "the isolated render failed; the log is $log"
  fi

  python3 "$RENDER_CHECK" \
    --base "$base_json" \
    --render "$render_json" \
    --project "$PROJECT" \
    --network "$NETWORK" \
    --run-root "$RUN_ROOT" \
    --secrets-dir "$SECRETS_DIR" \
    --bootstrap-dir "$BOOTSTRAP_DIR" \
    --pgbackrest-dir "$PGBACKREST_DIR" \
    --repo-root "$ROOT_DIR" \
    --shipped-project "$SHIPPED_PROJECT" \
    --shipped-network "$SHIPPED_NETWORK" \
    "${check_extra[@]}"
}

# cleanup_failed_render removes a run directory this invocation created when the
# run did not reach a proven state, so generated keys are not left behind with no
# supported removal path. A directory that already existed belongs to its owner
# and is never touched.
cleanup_failed_render() {
  local rc=$?
  if ((rc != 0 && CREATED_HERE == 1 && RENDER_OK == 0)) && [[ -n "$RUN_ROOT" ]]; then
    rm -rf -- "$RUN_ROOT" 2>/dev/null || true
    printf 'w85-tenancy-profile.sh: removed the failed run directory %s\n' "$RUN_ROOT" >&2
  fi
  return "$rc"
}

do_render() {
  [[ -z "$RUN_ID" ]] && RUN_ID="$(date -u +%Y%m%d%H%M%S)$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
  select_run "$RUN_ID" "--run-id"
  assert_run_paths
  resolve_edge_port
  resolve_compose_cli
  build_compose_env_args
  trap cleanup_failed_render EXIT

  make_run_layout
  write_marker
  # The overlay is written before generation so a failed generation still leaves
  # a directory `--teardown` can prove and remove.
  write_overlay
  generate_material
  render_and_check overlay
  RENDER_OK=1

  printf 'run %s: render-only OK\n' "$RUN_ID"
  printf '  project   %s\n' "$PROJECT"
  printf '  network   %s\n' "$NETWORK"
  printf '  directory %s\n' "$RUN_ROOT"
  printf '  teardown  %s --teardown %s\n' "${BASH_SOURCE[0]##*/}" "$RUN_ID"
  printf 'no container, network or volume was created\n'
}

# --- teardown --------------------------------------------------------------

# marker_value prints one value from the run's marker under a strict pattern, so
# a marker that was edited by hand cannot name another project or another tree.
marker_value() {
  local file="$1" key="$2"
  sed -n "s/^${key}=//p" "$file" | head -n1
}

# validate_overlay re-renders the overlay that is about to be handed to
# `down -v` and runs the same identity checks as a start would. `down -v`
# deletes resources by the names the overlay declares, so an edited, partial or
# swapped overlay is refused rather than obeyed, even though the run directory is
# the operator's own.
validate_overlay() {
  local render_json="$RUN_ROOT/render-teardown.json"
  local log="$RUN_ROOT/render.log"
  rm -f -- "$render_json" "$log"
  if ! compose config --format json >"$render_json" 2>"$log"; then
    cat "$log" >&2
    die "refusing: the run's overlay does not render; nothing was removed"
  fi
  python3 "$RENDER_CHECK" \
    --render "$render_json" \
    --project "$PROJECT" \
    --network "$NETWORK" \
    --run-root "$RUN_ROOT" \
    --secrets-dir "$SECRETS_DIR" \
    --bootstrap-dir "$BOOTSTRAP_DIR" \
    --pgbackrest-dir "$PGBACKREST_DIR" \
    --repo-root "$ROOT_DIR" \
    --shipped-project "$SHIPPED_PROJECT" \
    --shipped-network "$SHIPPED_NETWORK" \
    --skip-secret-existence ||
    die "refusing: the run's overlay is not the isolated one it must be; nothing was removed"
}

do_teardown() {
  local run_id="$1"
  select_run "$run_id" "--teardown"
  assert_run_paths
  assert_private_dir "$RUN_ROOT"
  resolve_edge_port
  resolve_compose_cli
  build_compose_env_args

  [[ "$(realpath -m -- "$RUN_ROOT")" == "$RUN_ROOT" ]] ||
    die "refusing: the run directory resolves through a symbolic link"
  [[ -f "$MARKER" ]] ||
    die "refusing to remove $RUN_ROOT: it has no $MARKER_NAME marker, so this launcher did not create it"
  [[ -f "$OVERLAY" ]] ||
    die "refusing to remove $RUN_ROOT: its overlay $OVERLAY is missing, so the project cannot be proven"

  local m_run_id m_project m_network m_base m_root
  m_run_id="$(marker_value "$MARKER" run_id)"
  m_project="$(marker_value "$MARKER" project)"
  m_network="$(marker_value "$MARKER" network)"
  m_base="$(marker_value "$MARKER" run_base)"
  m_root="$(marker_value "$MARKER" run_root)"

  [[ "$m_run_id" == "$RUN_ID" ]] || dief "marker run_id %q does not match %q" "$m_run_id" "$RUN_ID"
  [[ "$m_project" == "$PROJECT" ]] || dief "marker project %q does not match %q" "$m_project" "$PROJECT"
  [[ "$m_network" == "$NETWORK" ]] || dief "marker network %q does not match %q" "$m_network" "$NETWORK"
  [[ "$m_root" == "$RUN_ROOT" ]] || dief "marker run_root %q does not match %q" "$m_root" "$RUN_ROOT"
  [[ "$m_base" == "$RUN_BASE" ]] ||
    dief "run was created under %q; pass --run-base %q to remove it" "$m_base" "$m_base"
  [[ "$m_project" != "$SHIPPED_PROJECT" ]] || die "refusing to remove the shipped project"
  [[ "$m_network" != "$SHIPPED_NETWORK" ]] || die "refusing to remove the shipped network"

  validate_overlay
  compose down -v --remove-orphans

  # The directory is removed only after the overlay and the marker agreed with
  # every derived name, and only when it is exactly the path this run id names.
  [[ "$RUN_ROOT" == "$RUN_BASE/${PROJECT_PREFIX}${RUN_ID}" ]] ||
    dief "refusing to remove %q: it is not this run id's directory" "$RUN_ROOT"
  rm -rf -- "$RUN_ROOT"
  printf 'run %s: removed (project %s, network %s)\n' "$RUN_ID" "$PROJECT" "$NETWORK"
}

# --- main ------------------------------------------------------------------

main() {
  parse_args "$@"
  case "$ACTION" in
    up)
      die "--up is not implemented: this slice proves the isolated render only, and a start would need tenant provisioning and teardown verified first; use --render-only"
      ;;
    teardown)
      do_teardown "$TEARDOWN_ID"
      ;;
    render)
      do_render
      ;;
    *) die "unknown action: $ACTION" ;;
  esac
}

main "$@"
