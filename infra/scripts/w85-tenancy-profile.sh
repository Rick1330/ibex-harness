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
#   project name (`ibex-w85-<run-id>-<base-key>`), one network name
#   (`<project>-internal`) and one directory under a temp base. A
#   generated overlay displaces the network name, the ten file secrets, the
#   bootstrap credential directory, the pgBackRest configuration directory and
#   the Caddyfile (mounted from a run-local copy, see below); every one of those
#   would otherwise be the operator's own. The project and network names carry a
#   key over the run base and the effective uid, so the same run id under another
#   base is a different project and cannot be named from here.
#
# What each mode may do
#
#   --render-only (default)  generate the run's material and prove the render is
#                            isolated. A new run must name its edge port: there
#                            is no default, because a fixed one collides across
#                            concurrent runs. It creates the run directory and,
#                            outside it, one claim in the per-user port registry. It creates only directories inside its own
#                            run directory; it never creates a container, network
#                            or volume, and never deletes one. A failed run is
#                            removed rather than left holding generated keys.
#   --up RUN_ID              start an existing, already-rendered run. Before
#                            anything starts it repeats the full render proof
#                            (shipped file vs overlay, forbidden paths, secrets,
#                            network, volumes), re-checks the run's base, engine
#                            identity and port claim, and only then runs
#                            `compose up -d --wait`. It never creates a project,
#                            network or volume that the proof did not cover.
#   --teardown RUN_ID        remove exactly one run: re-prove the overlay on
#                            disk is the isolated one, drive `down -v` on the
#                            run's own project and overlay, then remove the run
#                            directory. It refuses anything it did not create and
#                            anything whose names do not match the run id. The
#                            edge port is always derived from the run, never from
#                            the caller's flag or environment. A run that lost
#                            its .env after a start was attempted is preserved,
#                            with its claim, and refused with the manual removal:
#                            without the .env the project cannot be re-rendered,
#                            so nothing here can prove what `down -v` would hit.
#
# Secrets
#
#   Every value comes from infra/scripts/gen-v1-secrets.sh, redirected with the
#   supported IBEX_V1_* overrides into the run directory. The generator refuses
#   unsafe directories, stages every write atomically and never prints a value.
#   This script never reads, prints or uploads a secret; it reports paths, and a
#   sanitised tail of a failure log with the path to read instead. The operator's
#   .env, secrets/, certs/, bootstrap/ and pgBackRest directory are never read,
#   written or rotated.
#
#   The one directory the container itself must reach is pgbackrest/: it is bind
#   mounted at /etc/pgbackrest for a Postgres that runs as the image's uid 999,
#   which on a rootless engine is a subordinate host uid (see `podman info`:
#   container 1..65536 maps to 100000..165535). That directory alone is therefore
#   mode 0711 — traverse, not list — while the run directory and the secrets
#   directory stay 0700. It holds only pgbackrest.conf, which the generator
#   writes 0644 and which carries no credential: the repository keys travel as
#   container environment variables.
#
# Caddyfile
#
#   The shipped edge service bind-mounts infra/compose/v1-single-node/edge/
#   Caddyfile with `:Z`, which relabels the source on an enforcing SELinux host.
#   The run stages a byte-identical copy at <run>/caddy/Caddyfile (0700 directory,
#   0600 file, installed by rename) and the overlay mounts that copy instead. The
#   render check requires the copy to be the only Caddyfile source and to remain
#   byte-identical to the committed file, so a refused run cannot leave the
#   operator's shared file relabelled.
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
#   `timeout` (coreutils or busybox) is required: every Compose capability probe
#   is bounded to 5s, and the launcher refuses to start without it.
#
#   IBEX_W85_COMPOSE_CLI overrides the Compose front-end as one command line
#   (`podman compose`, `docker compose`, or a stub in the test suite). It is a
#   test seam: the value is word-split and executed, never evaluated by a shell,
#   so it must only ever come from a trusted caller. Otherwise the same detection
#   dev-tool.sh uses applies: docker when its Compose plugin and daemon are
#   reachable, else podman compose, else a clear failure. A podman front-end is
#   also proved able to render `config --format json` and to run `up` and `down`
#   before it is selected: a `version` answer alone does not, because a front-end
#   can delegate to standalone podman-compose, which rejects that render.
#
# Identity and isolation
#
#   The project and network names carry a key derived from the run id, the
#   canonical run base and the effective uid. Two bases that choose the same run
#   id derive different names, so a teardown driven from one base cannot address
#   resources created under another. The marker records those names, the edge
#   port and a digest of the container engine and its connection variables, so a
#   run cannot be re-rendered or removed through a different engine or daemon.
#   Neither the key nor the digest is printed as a value: only the engine family
#   is named in a refusal.
#
# Edge port
#
#   A new run must choose its edge port (--edge-port or IBEX_W85_EDGE_PORT).
#   The port is reserved with an exclusive claim in a per-user registry
#   (W85_PORT_DIR, default <account home>/.local/state/ibex-w85/ports), so
#   two runs cannot hold one port even across different run bases. A claim is
#   taken under a mutex, refused when the port is already bound on the host, and
#   released on teardown. The generated CORS origin is derived from it.
#
#   The lock and the registry live under one coordination root derived from the
#   account's home directory in the password database (or $HOME when the account
#   has no entry there), not from XDG_RUNTIME_DIR: a cron job or `su` session can
#   run without it, and two sessions that disagreed would take different locks
#   for one run.
#
# Usage:
#   infra/scripts/w85-tenancy-profile.sh [--render-only] [--run-id ID]
#                                        [--run-base DIR] --edge-port PORT
#   infra/scripts/w85-tenancy-profile.sh --teardown RUN_ID
#   infra/scripts/w85-tenancy-profile.sh --up RUN_ID
#
# Environment:
#   IBEX_W85_RUN_BASE     parent of the run directory (default: ${TMPDIR:-/tmp})
#   IBEX_W85_EDGE_PORT    edge HTTPS port for a new run (required; 1024..65535)
#   IBEX_W85_COMPOSE_CLI  Compose front-end override (one command line)
#   W85_PORT_DIR          per-user port registry (default
#                         <account home>/.local/state/ibex-w85/ports); set it in
#                         every session, or one session uses a different registry
#   W85_LOCK_DIR          per-run lock directory (default
#                         <account home>/.local/state/ibex-w85/locks); set it in
#                         every session, or two sessions do not serialise a run
#   IBEX_RUNTIME          docker | podman | auto (as in dev-tool.sh)
set -euo pipefail
# Every file this script creates holds run material, and the teardown path also
# writes a render that carries credential values. The umask is process-wide so
# no code path can be missed.
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
# The command printed for teardown must be pasteable from any directory, so it
# names this script by its canonical path rather than a bare basename.
SCRIPT_PATH="$(realpath -- "${BASH_SOURCE[0]}")"

COMPOSE_FILE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
GEN_SECRETS="$ROOT_DIR/infra/scripts/gen-v1-secrets.sh"
DOTENV="$ROOT_DIR/infra/scripts/lib/dotenv.py"
RENDER_CHECK="$ROOT_DIR/infra/scripts/lib/w85-render-check.py"
# The committed Caddyfile the run copies. It is only ever read here: the shipped
# file mounts it with `:Z`, which relabels it on an enforcing SELinux host.
REPO_CADDYFILE="$ROOT_DIR/infra/compose/v1-single-node/edge/Caddyfile"

SHIPPED_PROJECT="ibex-v1-single-node"
SHIPPED_NETWORK="ibex-v1-single-node-internal"
PROJECT_PREFIX="ibex-w85-"
RUN_ID_RE='^[a-z0-9]{8,32}$'
MARKER_NAME=".w85-run"
# Written immediately before the first `compose up`, so a run whose .env is lost
# afterwards cannot be mistaken for one that never started.
ATTEMPT_NAME=".w85-start-attempt"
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

# Variables that select *which* container engine and daemon a call reaches. A
# run records a digest of the ones that are set, so a start on one daemon and a
# teardown on another is refused. The values themselves are never printed.
# The per-user port registry. It lives outside any run base so two bases cannot
# hold one host port, and outside a world-writable directory so another user
# cannot squat a claim.
PORT_DIR="${W85_PORT_DIR:-}"

# The per-run lock lives outside the run directory, so two invocations that both
# intend to create the same run serialise before either decides its port or
# layout. The lock file is named after the derived project, which already carries
# the run base and the effective uid.
LOCK_DIR="${W85_LOCK_DIR:-}"

ENGINE_CONNECTION_VARS=(
  CONTAINER_CONNECTION
  CONTAINER_HOST
  DOCKER_CERT_PATH
  DOCKER_CONFIG
  DOCKER_CONTEXT
  DOCKER_HOST
  DOCKER_TLS_VERIFY
  PODMAN_CONNECTION
)

# Every variable infra/compose/v1-single-node/compose.yml interpolates. The test
# suite re-derives this list from the Compose file, so a new interpolation that
# is not cleared here fails the suite rather than leaking an ambient value into
# the run.
PINNED_ENV_VARS=(IBEX_V1_BOOTSTRAP_DIR IBEX_EDGE_PORT)
PROFILE_ENV_VARS=(
  DASHBOARD_CSRF_SECRET
  IBEX_ALLOWED_ORIGINS
  IBEX_API_AUTH_CREDENTIALS
  IBEX_API_RATE_LIMIT_LOGIN_PER_MINUTE
  IBEX_API_RATE_LIMIT_MANAGEMENT_PER_MINUTE
  IBEX_API_RATE_LIMIT_REDIS_TIMEOUT_MS
  IBEX_API_SERVED_ORGS
  IBEX_AUTH_DB_PASSWORD
  IBEX_AUTH_ISSUE_TOKEN
  IBEX_AUTH_LIFECYCLE_TOKEN
  IBEX_BOOTSTRAP_AGENT_NAME
  IBEX_BOOTSTRAP_AGENT_SLUG
  IBEX_BOOTSTRAP_ALLOW_SECOND_ORG
  IBEX_BOOTSTRAP_DB_PASSWORD
  IBEX_BOOTSTRAP_MEMORY_CREDENTIALS
  IBEX_BOOTSTRAP_ORG_NAME
  IBEX_BOOTSTRAP_ORG_SLUG
  IBEX_BOOTSTRAP_PAT_NAME
  IBEX_BOOTSTRAP_USER_EMAIL
  IBEX_BOOTSTRAP_USER_NAME
  IBEX_CONTEXT_DB_PASSWORD
  IBEX_CONTEXT_GRPC_SERVICE_TOKEN
  IBEX_CONTEXT_MEMORY_API_TOKEN
  IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS
  IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE
  IBEX_CONTEXT_MEMORY_CREDENTIALS
  IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS
  IBEX_CONTEXT_SERVED_SCOPES
  IBEX_CREDENTIALS_MASTER_KEY
  IBEX_EDGE_PORT
  IBEX_EMBEDDING_API_TOKEN
  IBEX_ENV
  IBEX_LLM_MODE
  IBEX_MEMORY_API_TOKEN
  IBEX_MEMORY_CREDENTIAL_KEY
  IBEX_MEMORY_CREDENTIAL_KEY_ID
  IBEX_WORKER_MEMORY_API_TOKEN
  IBEX_WORKER_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS
  IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE
  IBEX_WORKER_MEMORY_CREDENTIALS
  IBEX_WORKER_SERVED_SCOPES
  IBEX_OBJECTSTORE_ACCESS_KEY
  IBEX_OBJECTSTORE_SECRET_KEY
  IBEX_OPERATOR_CURSOR_SECRET
  IBEX_OPERATOR_FEATURE_ENABLED
  IBEX_PROXY_POLICY_REVOKED_KEY_IDS
  IBEX_RUNTIME_DB_PASSWORD
  IBEX_V1_BOOTSTRAP_DIR
  IBEX_V1_TEI_HEALTH_RETRIES
  IBEX_V1_TEI_START_PERIOD
  IBEX_WORKER_DB_PASSWORD
  IBEX_WORKER_ENQUEUE_API_TOKEN
  IBEX_WORKER_ENQUEUE_CLAIM_KEY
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
RUN_KEY=""
ENGINE_KIND=""
ENGINE_SHA256=""
PORT_LOCK=""
PORT_LOCK_HELD=0
# 1 only when this invocation installed the claim. An adopted claim is evidence
# that an earlier invocation may already have started a stack for the run.
PORT_LOCK_NEW=0
LOCK_FILE=""
RUN_LOCK_HELD=0
START_ATTEMPTED=0
CREATED_HERE=0
# Every temporary path stage_file created. Cleanup removes these and only these:
# a glob under RUN_ROOT follows a symbolic link, so on a refused directory it
# would delete `.stage.*` files this launcher never wrote.
STAGE_TEMPS=()
RENDER_OK=0
COMPOSE_ENV_ARGS=()

parse_args() {
  local arg
  while (($#)); do
    arg="$1"
    case "$arg" in
      --render-only) ACTION="render" ;;
      --up)
        ACTION="up"
        shift
        local value="${1:-}"
        [[ -n "$value" ]] || die "--up requires a run id"
        TEARDOWN_ID="$value"
        ;;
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
  # Teardown has nothing to derive from here; its caller refuses a directory it
  # did not create before any port matters.
  [[ "$ACTION" == "render" ]] || return 0
  # A fixed default collides across concurrent runs, so a new run must choose.
  ((EDGE_PORT_EXPLICIT)) ||
    die "a new run requires --edge-port PORT (or IBEX_W85_EDGE_PORT); there is no default"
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
  # The run inherits this directory. A base another account can write to would
  # let it rename the run directory and redirect generated secret material, so
  # accept only a base this user owns with no group/world write, or a sticky
  # base (e.g. /tmp) owned by root or this user. The default TMPDIR path
  # qualifies; a shared 0775 build tree does not.
  if ! component_is_private "$RUN_BASE" && ! ancestor_is_safe "$RUN_BASE"; then
    dief "--run-base %q is writable by another account (neither private nor sticky); the run owns secret material and needs a private or sticky base" "$RUN_BASE"
  fi
}

# --- engine selection ------------------------------------------------------

# compose_renders_json proves the selected front-end can render the minimal
# document to JSON. `config` reads only what it is given (here, stdin), so the
# probe contacts no daemon and creates nothing. The explicit project name and
# empty env file are both part of every launcher call; without them `config`
# would take a name from the working directory and read an `.env` this probe did
# not choose, so an unrelated `.env` could be reported as a provider limitation.
compose_renders_json() {
  local rendered
  rendered="$(
    printf '%s\n' 'services:' '  probe:' '    image: scratch' |
      with_timeout "${COMPOSE_CLI[@]}" --env-file /dev/null -p ibex-w85-probe \
        -f - config --format json 2>/dev/null
  )" || return 1
  [[ "$rendered" == "{"* ]]
}

# compose_provider_missing prints the first launcher capability the selected
# Compose front-end lacks, or nothing when it has them all. `version` alone
# proves nothing: a front-end that delegates to standalone podman-compose
# answers it and then rejects `config --format json`, which would otherwise fail
# only after the run directory existed. The same shape exists for docker (a v1
# `docker-compose` shim installed as the plugin), so both front-ends are proved.
compose_provider_missing() {
  if ! with_timeout "${COMPOSE_CLI[@]}" up --help >/dev/null 2>&1; then
    printf '%s' "'up'"
    return 0
  fi
  if ! with_timeout "${COMPOSE_CLI[@]}" down --help >/dev/null 2>&1; then
    printf '%s' "'down'"
    return 0
  fi
  if ! compose_renders_json; then
    printf '%s' "'config --format json'"
  fi
  return 0
}

# require_compose_provider refuses a Compose front-end that cannot run the calls
# this launcher makes. IBEX_W85_COMPOSE_CLI is the trusted escape hatch: it skips
# selection entirely, so the diagnostic names it.
require_compose_provider() {
  local frontend="$1" missing
  missing="$(compose_provider_missing)"
  if [[ -n "$missing" ]]; then
    dief "the selected %s compose front-end does not support %s, which this launcher needs; install Docker Compose v2 or another provider that supports it, or set IBEX_W85_COMPOSE_CLI to a working front-end" "$frontend" "$missing"
  fi
}

# require_frontend_version proves `<frontend> compose version` answers inside the
# bound. A missing plugin and a hung one get different diagnostics: both are
# refusals, and neither is allowed to block the launcher.
require_frontend_version() {
  local frontend="$1" rc=0
  command -v "$frontend" >/dev/null 2>&1 ||
    die "IBEX_RUNTIME=${frontend} but the ${frontend} CLI is missing"
  with_timeout "$frontend" compose version >/dev/null 2>&1 || rc=$?
  if ((rc == 124)); then
    die "${frontend} compose version did not answer within 5s; the front-end is hung and cannot be used by this launcher"
  fi
  ((rc == 0)) || die "IBEX_RUNTIME=${frontend} but the Compose plugin is missing (compose version exited ${rc})"
}

resolve_compose_cli() {
  # The bound is a requirement for every probe, and the probe call sites
  # redirect stderr; a check inside with_timeout would be swallowed and the
  # launcher would exit with no explanation. Refuse here, before any of them,
  # including the IBEX_W85_COMPOSE_CLI path (engine_context is bounded too).
  command -v timeout >/dev/null 2>&1 ||
    die "the 'timeout' utility is required to bound front-end probes (5s each); install coreutils (or busybox) and retry"
  if [[ -n "${IBEX_W85_COMPOSE_CLI:-}" ]]; then
    read -r -a COMPOSE_CLI <<<"$IBEX_W85_COMPOSE_CLI"
    ((${#COMPOSE_CLI[@]})) || die "IBEX_W85_COMPOSE_CLI is empty"
    return 0
  fi
  case "${IBEX_RUNTIME:-auto}" in
    docker)
      require_frontend_version docker
      COMPOSE_CLI=(docker compose)
      require_compose_provider docker
      ;;
    podman)
      require_frontend_version podman
      COMPOSE_CLI=(podman compose)
      require_compose_provider podman
      ;;
    auto)
      if command -v docker >/dev/null 2>&1 && with_timeout docker compose version >/dev/null 2>&1 \
        && with_timeout docker info >/dev/null 2>&1; then
        COMPOSE_CLI=(docker compose)
        require_compose_provider docker
      elif command -v podman >/dev/null 2>&1 && with_timeout podman compose version >/dev/null 2>&1; then
        COMPOSE_CLI=(podman compose)
        require_compose_provider podman
      else
        die "no supported Compose front-end found; set IBEX_W85_COMPOSE_CLI or install Docker Compose v2 / podman compose"
      fi
      ;;
    *) die "IBEX_RUNTIME must be docker, podman or auto (got: ${IBEX_RUNTIME:-})" ;;
  esac
}

# with_timeout bounds every capability probe to five seconds. A probe that runs
# unbounded turns a hung CLI into a hung launcher, so the utility is a
# requirement. The real render and the `up`/`down` lifecycle calls are
# deliberately not bounded here: a legitimate render or start may exceed 5s.
with_timeout() {
  command -v timeout >/dev/null 2>&1 ||
    die "the 'timeout' utility is required to bound front-end probes (5s each); install coreutils (or busybox) and retry"
  timeout 5 "$@"
}

# engine_context prints the front-end's selected connection profile. It reads
# configuration only, never contacts a daemon, and its value is hashed rather
# than printed.
engine_context() {
  local kind="$1"
  case "$kind" in
    # The endpoint, not the context name: a context can be re-pointed at another
    # daemon without its name changing.
    docker) with_timeout docker context inspect --format '{{.Endpoints.docker.Host}}' 2>/dev/null || true ;;
    # Only the selected connection: an unrelated saved connection must not make
    # every existing run un-teardownable.
    podman)
      with_timeout podman system connection list --format '{{.Name}} {{.URI}} {{.Default}}' 2>/dev/null |
        awk '$3 == "true" { print $1 " " $2; exit }' || true
      ;;
    *) : ;;
  esac
}

# engine_identity fingerprints the engine this invocation would reach: the
# resolved executable, the front-end words, and every connection variable that
# is set. The digest is recorded in the run marker; no value is printed.
engine_identity() {
  local cli_path kind digest var
  cli_path="$(command -v -- "${COMPOSE_CLI[0]}" 2>/dev/null || printf '%s' "${COMPOSE_CLI[0]}")"
  case "$(basename -- "${COMPOSE_CLI[0]}")" in
    docker) kind="docker" ;;
    podman) kind="podman" ;;
    *) kind="custom" ;;
  esac
  digest="$(
    {
      printf 'cli=%s\n' "$cli_path"
      printf 'args=%s\n' "${COMPOSE_CLI[*]}"
      for var in "${ENGINE_CONNECTION_VARS[@]}"; do
        if [[ -v "$var" ]]; then
          printf '%s=%s\n' "$var" "${!var}"
        fi
      done
      # A CLI can select another daemon without any variable changing (docker
      # context, podman connections), so the selected context is hashed too.
      printf 'context=%s\n' "$(engine_context "$kind")"
    } | sort | sha256sum | cut -d' ' -f1
  )"
  ENGINE_KIND="$kind"
  ENGINE_SHA256="$digest"
}

# legacy_run_refusal explains a directory written by an earlier build, before
# the run was bound to its base, engine and port record. Such a run owns no
# containers or volumes because --up was never implemented, so the directory is
# the only thing left to remove.
legacy_run_refusal() {
  dief "refusing: %q was created by an earlier build of this harness (before the run was bound to its base, engine and port record); it owns no containers or volumes, so remove its directory to discard it" "$RUN_ROOT"
}

# assert_engine_matches refuses a re-render or teardown that would reach a
# different engine or daemon than the run recorded.
assert_engine_matches() {
  [[ -f "$MARKER" ]] || return 0
  local recorded_kind recorded_sha
  recorded_kind="$(marker_value "$MARKER" engine_kind)"
  recorded_sha="$(marker_value "$MARKER" engine_sha256)"
  if [[ -z "$recorded_sha" || -z "$recorded_kind" ]]; then
    legacy_run_refusal
  fi
  if [[ "$recorded_kind" != "$ENGINE_KIND" || "$recorded_sha" != "$ENGINE_SHA256" ]]; then
    dief "refusing: this run was created with the %q engine and a different connection; re-create the run or use the same engine and connection" "$recorded_kind"
  fi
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

# run_key binds a run to its base and its owner. Two bases that choose the same
# run id derive different project and network names, so resources created under
# one base cannot be named by a teardown driven from another.
run_key() {
  local base="$1" id="$2"
  printf '%s\n%s\n%s\n' "$base" "$EUID" "$id" | sha256sum | cut -c1-10
}

# select_run derives every name from one validated run id and refuses a derived
# name that collides with the shipped profile. It sets PROJECT, NETWORK,
# RUN_ROOT, ENV_FILE, SECRETS_DIR, CERTS_DIR, PGBACKREST_DIR, BOOTSTRAP_DIR,
# CADDY_DIR, CADDYFILE, OVERLAY and MARKER.
select_run() {
  local run_id="$1" why="$2"
  validate_run_id "$run_id" "$why"
  canonical_run_base

  RUN_ID="$run_id"
  RUN_KEY="$(run_key "$RUN_BASE" "$run_id")"
  PROJECT="${PROJECT_PREFIX}${run_id}-${RUN_KEY}"
  NETWORK="${PROJECT}-internal"
  RUN_ROOT="$RUN_BASE/${PROJECT_PREFIX}${run_id}"

  [[ "$PROJECT" != "$SHIPPED_PROJECT" ]] || die "refusing to run as the shipped project $SHIPPED_PROJECT"
  [[ "$NETWORK" != "$SHIPPED_NETWORK" ]] || die "refusing to run on the shipped network $SHIPPED_NETWORK"

  ENV_FILE="$RUN_ROOT/.env"
  SECRETS_DIR="$RUN_ROOT/secrets"
  CERTS_DIR="$RUN_ROOT/certs"
  PGBACKREST_DIR="$RUN_ROOT/pgbackrest"
  BOOTSTRAP_DIR="$RUN_ROOT/bootstrap"
  CADDY_DIR="$RUN_ROOT/caddy"
  CADDYFILE="$CADDY_DIR/Caddyfile"
  OVERLAY="$RUN_ROOT/$OVERLAY_NAME"
  MARKER="$RUN_ROOT/$MARKER_NAME"
  ATTEMPT_MARKER="$RUN_ROOT/$ATTEMPT_NAME"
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

# --- edge-port reservation -------------------------------------------------

# port_bound succeeds when the edge port cannot be bound on this host. It is a
# probe, not a reservation: the reservation is the lock file, taken under an
# atomic link so two launchers cannot both claim the same port.
port_bound() {
  python3 - "$EDGE_PORT" <<'PROBE'
import socket
import sys

port = int(sys.argv[1])
probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    probe.bind(("0.0.0.0", port))
except OSError:
    sys.exit(0)
finally:
    probe.close()
sys.exit(1)
PROBE
}

# claim_port_lock writes a candidate in the run base and links it into place:
# `ln` fails when the target exists, so the claim is atomic and its content is
# complete the moment another process can see it.
claim_port_lock() {
  local candidate
  # The candidate must live on the registry's filesystem so the link is atomic.
  candidate="$(mktemp "$PORT_DIR/.port-$EDGE_PORT.XXXXXX")" || return 1
  if ! printf 'run_id=%s\nrun_base=%s\n' "$RUN_ID" "$RUN_BASE" >"$candidate"; then
    rm -f -- "$candidate"
    return 1
  fi
  chmod 0600 -- "$candidate" || {
    rm -f -- "$candidate"
    return 1
  }
  if ln -- "$candidate" "$PORT_LOCK" 2>/dev/null; then
    rm -f -- "$candidate"
    return 0
  fi
  rm -f -- "$candidate"
  return 1
}

# private_dir_ok succeeds only for a real directory (not a link), owned by this
# user and already mode 0700. A registry or lock directory that fails is refused
# rather than tightened, and the same proof runs again after creation: `mkdir` and
# `chmod` both follow a symbolic link, so the directory that appears is not
# necessarily the one this invocation meant to create.
private_dir_ok() {
  local path="$1" owner mode
  if [[ ! -d "$path" ]]; then
    return 1
  fi
  if [[ -L "$path" ]]; then
    return 1
  fi
  owner="$(stat -c %u -- "$path" 2>/dev/null)" || return 1
  mode="$(stat -c %a -- "$path" 2>/dev/null)" || return 1
  [[ "$owner" == "$EUID" ]] || return 1
  [[ "$mode" == "700" ]] || return 1
  return 0
}

# stable_home prints the account's home directory from the password database.
# It is deliberately not $HOME: a cron job, a systemd unit or an `su` session can
# run with HOME unset or pointing elsewhere, and two sessions that disagree on
# HOME would resolve different lock and registry paths for one run. An `--up` and
# a `--teardown` for that run would then not serialise, and teardown could remove
# the directory while the other command was still starting the stack.
stable_home() {
  local home=""
  if command -v getent >/dev/null 2>&1; then
    home="$(getent passwd "$EUID" 2>/dev/null | cut -d: -f6)" || home=""
  fi
  if [[ -z "$home" ]]; then
    home="${HOME:-}"
  fi
  printf '%s' "$home"
}

# component_is_private succeeds for a real directory this user owns that no other
# account can write to. Mode 0755 is acceptable: the property that matters is
# that nobody else can rename, replace or add to it, not that it is unreadable.
component_is_private() {
  local path="$1" owner mode
  [[ "$path" == /* ]] || return 1
  [[ -d "$path" && ! -L "$path" ]] || return 1
  owner="$(stat -c %u -- "$path" 2>/dev/null)" || return 1
  mode="$(stat -c %a -- "$path" 2>/dev/null)" || return 1
  [[ "$owner" == "$EUID" ]] || return 1
  (((8#$mode & 022) == 0))
}

# ancestor_is_safe succeeds when no other account can rename or remove an entry in
# the directory. Renaming a directory needs write permission on its *parent*, so
# this is the property that matters above the home. The sticky bit is enough on
# its own: with it, only the owner of an entry may rename or delete that entry,
# which is why `/tmp` (1777) is a safe ancestor and a plain 0775 `/home` is not.
ancestor_is_safe() {
  local path="$1" owner mode perm
  [[ "$path" == /* ]] || return 1
  [[ -d "$path" && ! -L "$path" ]] || return 1
  owner="$(stat -c %u -- "$path" 2>/dev/null)" || return 1
  mode="$(stat -c %a -- "$path" 2>/dev/null)" || return 1
  # The owner of a directory may rename or remove any entry in it, whatever the
  # mode and even when the sticky bit is set. Only root (outside this threat
  # model) and this user are acceptable owners.
  [[ "$owner" == 0 || "$owner" == "$EUID" ]] || return 1
  perm=$((8#$mode))
  if (((perm & 01000) != 0)); then
    return 0
  fi
  (((perm & 0022) == 0))
}

# ancestors_are_safe proves every directory above the home, up to the filesystem
# root. Without it the chain below the home is proved but the home itself could
# still be renamed by another account and replaced, which would put the lock file
# and the port claim in an attacker-controlled tree.
ancestors_are_safe() {
  local current="$1"
  while [[ "$current" != "/" ]]; do
    if [[ "$current" == */* ]]; then
      current="${current%/*}"
      [[ -n "$current" ]] || current="/"
    else
      current="/"
    fi
    ancestor_is_safe "$current" || return 1
  done
  return 0
}

# coord_path_proof proves every component that already exists between the account
# home and the coordination root. A component another account cannot write to
# cannot be renamed or replaced by that account, so a chain of such components is
# still the same chain when it is used: that is the property `realpath` equality
# alone cannot state, and it is what keeps two invocations locking one file. The
# walk stops at the first missing component, because nothing below it can exist
# yet.
coord_path_proof() {
  local home="$1" target="$2" current part rest
  [[ -n "$home" && "$target" == "$home"/* ]] || return 1
  component_is_private "$home" || return 1
  ancestors_are_safe "$home" || return 1
  current="$home"
  rest="${target#"$home"/}"
  while [[ -n "$rest" ]]; do
    if [[ "$rest" == */* ]]; then
      part="${rest%%/*}"
      rest="${rest#*/}"
    else
      part="$rest"
      rest=""
    fi
    current="$current/$part"
    if [[ ! -e "$current" && ! -L "$current" ]]; then
      return 0
    fi
    component_is_private "$current" || return 1
  done
  return 0
}

# coord_root prints the per-user coordination root that holds the port registry
# and the run locks. It is outside every run base, so two bases cannot hold one
# host port, and it is derived from the account rather than the session
# environment, so every invocation for one user resolves the same path.
coord_root() {
  local home
  home="$(stable_home)"
  # The home is proved as given, never resolved first: `realpath` would discard
  # the logical components, so a home reached through a symlink could be
  # repointed by whoever owns that link's parent and two sessions would resolve
  # different roots. A home that is a symlink, relative or not this user's is
  # refused here; W85_LOCK_DIR and W85_PORT_DIR are the escape hatch for a layout
  # such as ostree's `/var/home`, and `getent` already reports the physical path
  # there.
  component_is_private "$home" || return 1
  printf '%s/.local/state/ibex-w85' "$home"
}

# make_coord_root creates the coordination root, deriving the home it must sit
# under from the root itself: the proof is then run against the same home
# coord_root resolved, with no second account lookup that could disagree. mkdir -p
# follows a link, so a linked or other-user-writable ancestor is refused before
# anything exists; otherwise `state/ibex-w85` would be created inside the link
# target and only refused afterwards. An explicit W85_PORT_DIR or W85_LOCK_DIR
# never reaches this function: it is validated in place and refused when it is not
# private.
make_coord_root() {
  local root="$1"
  local home="${root%/.local/state/ibex-w85}"
  [[ "$home" != "$root" ]] || return 1
  coord_path_proof "$home" "$root" || return 1
  mkdir -p -- "$root" || return 1
  # Refuse before the mode change as well: chmod follows a link, so the leaf is
  # proved again after creation and before it is tightened.
  [[ -L "$root" ]] && return 1
  chmod 0700 -- "$root" || return 1
  coord_path_proof "$home" "$root" || return 1
  private_dir_ok "$root"
}

# ensure_port_dir creates the per-user registry with a private mode. It is
# outside every run base and outside any world-writable directory, and its
# default location comes from coord_root rather than from XDG_RUNTIME_DIR or
# HOME, so two sessions of one user cannot end up holding two registries.
ensure_port_dir() {
  local root="" owner mode
  if [[ -z "$PORT_DIR" ]]; then
    root="$(coord_root)" || {
      printf 'w85-tenancy-profile.sh: could not resolve a private coordination directory for this user (home missing, linked, not owned by this user, or group/world-writable); set W85_PORT_DIR to a private absolute path in every session that acts on this run\n' >&2
      return 1
    }
    make_coord_root "$root" || {
      printf 'w85-tenancy-profile.sh: could not create a private coordination directory at %s; set W85_PORT_DIR to a private absolute path in every session that acts on this run\n' "$root" >&2
      return 1
    }
    PORT_DIR="$root/ports"
  fi
  if [[ ! "$PORT_DIR" == /* ]]; then
    printf 'w85-tenancy-profile.sh: the port registry must be an absolute path (got %q)\n' "$PORT_DIR" >&2
    return 1
  fi
  if [[ -d "$PORT_DIR" ]]; then
    # Never tighten or write into a directory this user does not own and that is
    # not already private: a plausible slip (W85_PORT_DIR=$HOME) must be refused,
    # not silently chmod-ed.
    if ! private_dir_ok "$PORT_DIR"; then
      owner="$(stat -c %u -- "$PORT_DIR" 2>/dev/null || printf '?')"
      mode="$(stat -c %a -- "$PORT_DIR" 2>/dev/null || printf '?')"
      printf 'w85-tenancy-profile.sh: the port registry %s is not a private directory owned by this user (uid %s, mode %s); refusing\n' \
        "$PORT_DIR" "$owner" "$mode" >&2
      return 1
    fi
    return 0
  fi
  mkdir -p -- "$PORT_DIR" || return 1
  chmod 0700 -- "$PORT_DIR" || return 1
  private_dir_ok "$PORT_DIR" || {
    printf 'w85-tenancy-profile.sh: the port registry %s was created but is not a private directory owned by this user; refusing\n' \
      "$PORT_DIR" >&2
    return 1
  }
}

# claim_edge_port reserves the port for this run. A claim naming this run is
# adopted; a claim naming a live run is refused; a claim whose run directory is
# gone is stale and is reclaimed once. A port already bound on the host is
# refused before any claim is written.
claim_edge_port() {
  ensure_port_dir || dief "could not prepare the port registry; refusing to claim a port"
  PORT_LOCK="$PORT_DIR/port-$EDGE_PORT.lock"
  local attempt=0 owner_id owner_base probe=0
  # One mutex serialises read, reclaim and claim, so two launchers cannot both
  # decide a claim is stale and then both install a fresh one.
  command -v flock >/dev/null 2>&1 ||
    die "flock (util-linux) is required to serialise edge-port claims; install it or set W85_PORT_DIR on a local filesystem"
  exec {W85_PORT_FD}>"$PORT_DIR/.mutex"
  flock -w 10 "$W85_PORT_FD" || dief "could not take the port-allocation mutex in %q" "$PORT_DIR"
  while ((attempt < 3)); do
    owner_id=""
    owner_base=""
    if [[ -f "$PORT_LOCK" ]]; then
      owner_id="$(sed -n 's/^run_id=//p' "$PORT_LOCK" | head -n1)"
      owner_base="$(sed -n 's/^run_base=//p' "$PORT_LOCK" | head -n1)"
      if [[ "$owner_id" == "$RUN_ID" && "$owner_base" == "$RUN_BASE" ]]; then
        # Adopted, not created: PORT_LOCK_NEW stays 0 so a failed start keeps the
        # reservation an earlier invocation took.
        PORT_LOCK_HELD=1
        flock -u "$W85_PORT_FD"
        exec {W85_PORT_FD}>&-
        return 0
      fi
      if [[ -z "$owner_id" || -z "$owner_base" ]]; then
        dief "edge port %s is reserved by an unreadable claim at %q; remove it once no run owns it" "$EDGE_PORT" "$PORT_LOCK"
      fi
      # A claim is live while the run directory it names exists, wherever that
      # base is. The claim carries the absolute directory, so a claim from
      # another base is judged on its own terms.
      if [[ ! -d "$owner_base/${PROJECT_PREFIX}${owner_id}" ]]; then
        rm -f -- "$PORT_LOCK" ||
          dief "could not reclaim the stale claim at %q" "$PORT_LOCK"
        attempt=$((attempt + 1))
        continue
      fi
      dief "edge port %s is reserved by run %q; choose another port or tear that run down" "$EDGE_PORT" "$owner_id"
    fi
    if [[ -e "$PORT_LOCK" || -L "$PORT_LOCK" ]]; then
      dief "edge port %s is reserved by an unreadable claim at %q; remove it once no run owns it" "$EDGE_PORT" "$PORT_LOCK"
    fi
    probe=0
    port_bound || probe=$?
    case "$probe" in
      0) dief "edge port %s is already bound on this host; choose another" "$EDGE_PORT" ;;
      1) : ;;
      *) dief "could not probe edge port %s on this host; refusing to claim it blindly" "$EDGE_PORT" ;;
    esac
    if claim_port_lock; then
      PORT_LOCK_HELD=1
      PORT_LOCK_NEW=1
      flock -u "$W85_PORT_FD"
      exec {W85_PORT_FD}>&-
      return 0
    fi
    attempt=$((attempt + 1))
  done
  flock -u "$W85_PORT_FD"
  exec {W85_PORT_FD}>&-
  dief "could not claim edge port %s after repeated attempts" "$EDGE_PORT"
}

# release_edge_port drops the claim only when it still names this run, so a run
# that lost a race cannot release another run's reservation.
release_edge_port() {
  [[ -n "$PORT_LOCK" && "$PORT_LOCK_HELD" == 1 ]] || return 0
  [[ -f "$PORT_LOCK" ]] || return 0
  local owner_id owner_base
  owner_id="$(sed -n 's/^run_id=//p' "$PORT_LOCK" | head -n1)"
  owner_base="$(sed -n 's/^run_base=//p' "$PORT_LOCK" | head -n1)"
  [[ "$owner_id" == "$RUN_ID" && "$owner_base" == "$RUN_BASE" ]] || return 0
  rm -f -- "$PORT_LOCK" 2>/dev/null || true
  PORT_LOCK_HELD=0
  PORT_LOCK_NEW=0
}

# --- per-run serialization -------------------------------------------------

# ensure_lock_dir creates the per-user lock directory with a private mode, under
# the same checks as the port registry: a directory this user does not own, or
# one that is not already private, is refused rather than tightened.
ensure_lock_dir() {
  local root="" owner mode
  if [[ -z "$LOCK_DIR" ]]; then
    root="$(coord_root)" || {
      printf 'w85-tenancy-profile.sh: could not resolve a private coordination directory for this user (home missing, linked, not owned by this user, or group/world-writable); set W85_LOCK_DIR to a private absolute path in every session that acts on this run\n' >&2
      return 1
    }
    make_coord_root "$root" || {
      printf 'w85-tenancy-profile.sh: could not create a private coordination directory at %s; set W85_LOCK_DIR to a private absolute path in every session that acts on this run\n' "$root" >&2
      return 1
    }
    LOCK_DIR="$root/locks"
  fi
  if [[ ! "$LOCK_DIR" == /* ]]; then
    printf 'w85-tenancy-profile.sh: the run lock directory must be an absolute path (got %q)\n' "$LOCK_DIR" >&2
    return 1
  fi
  if [[ -d "$LOCK_DIR" ]]; then
    if ! private_dir_ok "$LOCK_DIR"; then
      owner="$(stat -c %u -- "$LOCK_DIR" 2>/dev/null || printf '?')"
      mode="$(stat -c %a -- "$LOCK_DIR" 2>/dev/null || printf '?')"
      printf 'w85-tenancy-profile.sh: the run lock directory %s is not a private directory owned by this user (uid %s, mode %s); refusing\n' \
        "$LOCK_DIR" "$owner" "$mode" >&2
      return 1
    fi
    return 0
  fi
  mkdir -p -- "$LOCK_DIR" || return 1
  chmod 0700 -- "$LOCK_DIR" || return 1
  # Same proof as the pre-existing case: mkdir and chmod follow a link, so the
  # directory every invocation's lock lives in is verified, not assumed.
  private_dir_ok "$LOCK_DIR" || {
    printf 'w85-tenancy-profile.sh: the run lock directory %s was created but is not a private directory owned by this user; refusing\n' \
      "$LOCK_DIR" >&2
    return 1
  }
}

# prove_exclusive_lock proves the filesystem enforces flock instead of accepting
# the call and ignoring it, which some network filesystems do. A child process
# opens the same file on its own descriptor and asks for a non-blocking lock:
# while this invocation holds the lock, that request must be refused. Re-opening
# inside this process would not prove anything — the kernel converts an existing
# lock rather than refusing it — so the probe runs as a separate process.
prove_exclusive_lock() {
  local file="$1"
  ! flock -n "$file" true 2>/dev/null
}

# take_run_lock serialises every invocation for one run id, outside the run
# directory, before any port or layout decision. The lock is held for the whole
# invocation, so two launchers that both intend to create the same run cannot
# both choose its port, its layout or its marker. The file name is the derived
# project, which already carries the base key and the effective uid.
take_run_lock() {
  ensure_lock_dir ||
    die "could not prepare the run lock directory; refusing to act on a run without serialising it"
  command -v flock >/dev/null 2>&1 ||
    die "flock (util-linux) is required to serialise invocations for one run; install it or set W85_LOCK_DIR on a local filesystem"
  LOCK_FILE="$LOCK_DIR/$PROJECT.lock"
  if ! exec {W85_RUN_FD}>"$LOCK_FILE"; then
    dief "could not open the run lock at %q" "$LOCK_FILE"
  fi
  if ! flock -w 30 "$W85_RUN_FD"; then
    exec {W85_RUN_FD}>&-
    dief "could not take the run lock for %q within 30s; another launcher is acting on this run" "$RUN_ID"
  fi
  RUN_LOCK_HELD=1
  prove_exclusive_lock "$LOCK_FILE" ||
    dief "flock did not exclude a second process on a file in %q, so this run cannot be serialised; set W85_LOCK_DIR to a local filesystem in every session" "$LOCK_DIR"
}

# release_run_lock drops the lock this invocation holds. The fd stays open for
# the whole invocation, so the kernel still releases the lock on a signal; the
# EXIT trap calls this after its own cleanup has run.
release_run_lock() {
  [[ "$RUN_LOCK_HELD" == 1 ]] || return 0
  flock -u "$W85_RUN_FD" 2>/dev/null || true
  exec {W85_RUN_FD}>&-
  RUN_LOCK_HELD=0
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
# the hand-written files and the redirected outputs. Both the render and the
# teardown path call it before their first write.
assert_run_paths() {
  assert_not_symlink "$RUN_ROOT" "$SECRETS_DIR" "$CERTS_DIR" "$PGBACKREST_DIR" "$BOOTSTRAP_DIR" "$CADDY_DIR"
  assert_plain_file_or_absent "$ENV_FILE" "$OVERLAY" "$MARKER" "$ATTEMPT_MARKER" "$CADDYFILE" \
    "$RUN_ROOT/generate.log" "$RUN_ROOT/render.log" "$RUN_ROOT/start.log" \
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

# adopt_run_layout accepts an existing run directory only when it is provably
# the one this run id and base derive: a real directory (not a link), owned by
# this user, already mode 0700, carrying a marker whose run id, project, network,
# base and root all match the derived values. A failure is never repaired with
# chmod: tightening a directory or adopting one on a guess would let this
# invocation vouch for material it did not create.
adopt_run_layout() {
  local value
  [[ -d "$RUN_ROOT" && ! -L "$RUN_ROOT" ]] ||
    dief "refusing: %q exists and is not a real directory; this launcher did not create it" "$RUN_ROOT"
  [[ "$(realpath -m -- "$RUN_ROOT")" == "$RUN_ROOT" ]] ||
    die "the run directory resolves through a symbolic link: $RUN_ROOT"
  assert_private_dir "$RUN_ROOT"
  [[ -f "$MARKER" ]] ||
    # The directory can also be the wreck of an interrupted creation, between the
    # mkdir and the marker write, so the refusal names the removal that resolves
    # it instead of leaving the operator with a directory nothing will touch.
    dief "refusing: %q exists without a %s marker for this run; this launcher did not create it. If an interrupted run left it behind, remove it by hand: rm -rf %q" \
      "$RUN_ROOT" "$MARKER_NAME" "$RUN_ROOT"
  value="$(marker_value "$MARKER" run_id)"
  [[ "$value" == "$RUN_ID" ]] ||
    dief "refusing: %q exists with a marker for run %q; this launcher did not create it for %q" \
      "$RUN_ROOT" "$value" "$RUN_ID"
  value="$(marker_value "$MARKER" project)"
  [[ "$value" == "$PROJECT" ]] ||
    dief "refusing: %q exists with a marker for project %q, not the project derived from this run id under this base; this launcher did not create it" \
      "$RUN_ROOT" "$value"
  value="$(marker_value "$MARKER" network)"
  [[ "$value" == "$NETWORK" ]] ||
    dief "refusing: %q exists with a marker for network %q, not the network derived from this run id under this base; this launcher did not create it" \
      "$RUN_ROOT" "$value"
  value="$(marker_value "$MARKER" run_base)"
  [[ "$value" == "$RUN_BASE" ]] ||
    dief "refusing: %q exists with a marker for base %q; this launcher did not create it under %q" \
      "$RUN_ROOT" "$value" "$RUN_BASE"
  value="$(marker_value "$MARKER" run_root)"
  [[ "$value" == "$RUN_ROOT" ]] ||
    dief "refusing: %q exists with a marker naming %q; this launcher did not create it" \
      "$RUN_ROOT" "$value"
}

# assert_reused_run_root_private proves an existing run directory is this user's
# private directory before anything reads its marker or .env. The render path
# resolves the recorded edge port from both files before it decides whether to
# adopt the directory, so the proof cannot wait for that decision: an owner or
# mode that is not ours is refused here, not after its contents were parsed.
assert_reused_run_root_private() {
  [[ -e "$RUN_ROOT" || -L "$RUN_ROOT" ]] || return 0
  [[ -d "$RUN_ROOT" && ! -L "$RUN_ROOT" ]] ||
    dief "refusing: %q exists and is not a real directory; this launcher did not create it" "$RUN_ROOT"
  assert_private_dir "$RUN_ROOT"
  [[ "$(realpath -m -- "$RUN_ROOT")" == "$RUN_ROOT" ]] ||
    die "the run directory resolves through a symbolic link: $RUN_ROOT"
}

# make_run_layout creates the run directory exclusively and proves it is the
# real one. The leaf is checked for a symbolic link BEFORE the creation and the
# mode change: chmod follows a link, so tightening one would change a directory
# outside the run. Canonicality is proved before the mode change for the same
# reason.
make_run_layout() {
  assert_run_paths
  # Re-proved after the pre-layout work: a base whose ownership or mode changed
  # in between must not receive the run directory.
  if ! component_is_private "$RUN_BASE" && ! ancestor_is_safe "$RUN_BASE"; then
    dief "--run-base %q changed ownership or mode after validation; refusing" "$RUN_BASE"
  fi
  if mkdir -- "$RUN_ROOT" 2>/dev/null; then
    CREATED_HERE=1
    [[ "$(realpath -m -- "$RUN_ROOT")" == "$RUN_ROOT" ]] ||
      die "the run directory resolves through a symbolic link: $RUN_ROOT"
    chmod 0700 -- "$RUN_ROOT"
    return 0
  fi
  [[ -e "$RUN_ROOT" || -L "$RUN_ROOT" ]] ||
    dief "could not create the run directory %q" "$RUN_ROOT"
  CREATED_HERE=0
  adopt_run_layout
}

# stage_file writes a file through a securely created temporary in the run
# directory and installs it with a rename. The temporary is created with mktemp
# (O_EXCL, mode 0600), so a predictable name cannot be pre-created, and any
# failure removes it rather than leaking a partial file.
stage_file() {
  local dest="$1" body="$2" tmp
  tmp="$(mktemp "$RUN_ROOT/.stage.XXXXXX")" || dief "could not stage %q" "$dest"
  # Recorded before anything can fail, so cleanup can remove exactly the files
  # this invocation created and never a glob under a directory it refused.
  STAGE_TEMPS+=("$tmp")
  if ! "$body" >"$tmp"; then
    rm -f -- "$tmp"
    dief "could not write %q; nothing was replaced" "$dest"
  fi
  if ! chmod 0600 -- "$tmp"; then
    rm -f -- "$tmp"
    dief "could not restrict %q" "$dest"
  fi
  if ! mv -f -- "$tmp" "$dest"; then
    rm -f -- "$tmp"
    dief "could not install %q" "$dest"
  fi
}

write_marker() {
  stage_file "$MARKER" write_marker_body
}

write_marker_body() {
  printf 'run_id=%s\n' "$RUN_ID"
  printf 'project=%s\n' "$PROJECT"
  printf 'network=%s\n' "$NETWORK"
  printf 'run_base=%s\n' "$RUN_BASE"
  printf 'run_root=%s\n' "$RUN_ROOT"
  printf 'edge_port=%s\n' "$EDGE_PORT"
  printf 'engine_kind=%s\n' "$ENGINE_KIND"
  printf 'engine_sha256=%s\n' "$ENGINE_SHA256"
}

# sanitise_diagnostic strips anything a diagnostic could carry a credential in:
#
#   * the userinfo of an URL or DSN — `scheme://user:pass@host` becomes
#     `scheme://redacted@host`. The match runs to the *last* `@` of the same
#     non-space run, because a password may contain `/` (`//tenant:pa/ss@host`);
#     stopping at the first `/` left the password in place;
#   * a PAT (`ibex_pat_…`, whose payload carries `-` and `_`);
#   * an HTTP Basic credential (`Authorization: Basic <base64>`);
#   * an HTTP Bearer credential (`Authorization: Bearer <jwt>`), whose payload is
#     dotted and so splits before the long-token rule can see it whole;
#   * a `name=value` credential whose name ends in password, secret, token or
#     key. Only the value goes: `IBEX_OBJECTSTORE_SECRET_KEY=[redacted]` keeps
#     the variable name an operator has to read, and a bare name such as
#     `IBEX_RUNTIME_DB_PASSWORD` (no `=`) is untouched;
#   * any long token-shaped run.
#
# Underscore and hyphen are deliberately outside the long-token alphabet:
# `IBEX_RUNTIME_DB_PASSWORD` and `w85-tenancy-profile.sh` are the words an
# operator needs to read, and no secret this script or the generator creates
# survives that split intact enough to matter.
sanitise_diagnostic() {
  local input="$1"
  printf '%s\n' "$input" | sed -E \
    -e 's#(://)[^[:space:]]*@#\1redacted@#g' \
    -e 's#ibex_pat_[A-Za-z0-9_-]+#ibex_pat_[redacted]#g' \
    -e 's#Basic [A-Za-z0-9+/=]+#Basic [redacted]#g' \
    -e 's#Bearer [A-Za-z0-9._-]+#Bearer [redacted]#g' \
    -e 's#(password|secret|token|key)=[^[:space:]]+#\1=[redacted]#gI' \
    -e 's#[A-Za-z0-9+/=]{24,}#[redacted]#g'
}

# print_diagnostics prints a bounded, sanitised tail of one log file. A generator
# or Compose failure can quote an interpolated value — an object-store endpoint or
# a DSN with `user:pass@` — so the raw file is never copied to stderr. It reaches
# the operator through the path named here, at mode 0600, and nowhere else.
print_diagnostics() {
  local log="$1" line
  # shellcheck disable=SC2312 # a missing or unreadable log must not change the failure being reported
  while IFS= read -r line; do
    printf 'w85-tenancy-profile.sh: %s\n' "$(sanitise_diagnostic "$line")" >&2
  done < <(grep -v '^[[:space:]]*$' -- "$log" 2>/dev/null | tail -n 5 || true)
}

# grant_pgbackrest_search gives the postgres container search permission on the
# pgBackRest configuration directory, and on nothing else.
#
# The container runs as the image's postgres uid 999, which a rootless engine
# maps to a subordinate host uid (verified with `podman info`: container 1..65536
# -> host 100000..165535, so 999 -> 100998). The generator creates the directory
# under `umask 077`, so it is 0700 and owned by the invoking user; that uid can
# neither traverse it nor read pgbackrest.conf inside it, and nothing fails until
# archive-push runs. Mode 0711 grants traversal only: the container can open the
# one 0644 file it is given and cannot list the directory. The run directory and
# secrets/ stay 0700 — the mount resolves inside the container from the mount
# point, so no ancestor of the bind source needs to be reachable by that uid, and
# the operator profile's own infra/backup/pgbackrest is 0775 for the same reason.
grant_pgbackrest_search() {
  [[ -d "$PGBACKREST_DIR" ]] || return 0
  chmod 0711 -- "$PGBACKREST_DIR" ||
    dief "could not grant the postgres container traversal on %q" "$PGBACKREST_DIR"
  [[ "$(stat -c %a -- "$PGBACKREST_DIR")" == "711" ]] ||
    dief "refusing: %q is not mode 0711 after chmod" "$PGBACKREST_DIR"
}

# record_start_attempt writes the durable "Compose may have been invoked" marker
# before `compose up` runs. A start can fail after containers exist, so the run
# directory must not become removable on the strength of a missing .env alone.
record_start_attempt() {
  stage_file "$ATTEMPT_MARKER" write_start_attempt_body
}

write_start_attempt_body() {
  printf 'run_id=%s\n' "$RUN_ID"
  printf 'edge_port=%s\n' "$EDGE_PORT"
  printf 'start_attempted=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}

# failure_log_hint says what will happen to the log a failure message names. A
# run this invocation created is removed by the exit trap, so pointing the
# operator at <run>/generate.log would send them to a file that no longer exists.
# The raw log is deliberately not moved outside the run: it is the generator's
# unfiltered output, which can carry the values the redactor strips, and a second
# copy would be a new place for them to persist. The sanitised tail is already on
# stderr, so that is what the message points at.
failure_log_hint() {
  local log="$1"
  if ((CREATED_HERE == 1)); then
    printf 'the sanitised tail above is the diagnostic; the full log is removed with the failed run directory unless that removal itself fails, which is reported next'
  else
    printf 'the full log is at %q and is not printed' "$log"
  fi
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
    print_diagnostics "$log"
    dief "secret generation failed; %s" "$(failure_log_hint "$log")"
  fi
}

# make_caddy_dir creates the run's private directory for its Caddyfile copy. A
# directory that already exists is accepted only when it is already private:
# tightening one would let this invocation vouch for material it did not write.
make_caddy_dir() {
  if mkdir -- "$CADDY_DIR" 2>/dev/null; then
    chmod 0700 -- "$CADDY_DIR" || dief "could not restrict %q" "$CADDY_DIR"
    return 0
  fi
  private_dir_ok "$CADDY_DIR" ||
    dief "refusing: %q exists and is not this run's private Caddyfile directory" "$CADDY_DIR"
}

# write_caddyfile stages the run's own copy of the committed Caddyfile, so the
# overlay can mount a file the run owns: `:Z` then relabels only run material and
# the operator's shared file is never a mount source. stage_file installs it
# atomically at 0600 inside the 0700 directory; the render check proves the copy
# is byte-identical to the committed file.
write_caddyfile() {
  make_caddy_dir
  stage_file "$CADDYFILE" write_caddyfile_body
}

write_caddyfile_body() {
  cat -- "$REPO_CADDYFILE"
}

# write_overlay renders the one file that makes the run isolated. Each entry
# overrides exactly one shipped field: the network name (a hardcoded global name
# that `-p` does not scope), the ten secret files, and the three bind sources
# that would otherwise mount or relabel operator material. Compose merges
# `volumes` and `secrets` entries by target, so re-declaring one replaces its
# source and leaves every other mount untouched; the render check proves nothing
# else moved. The write is staged and renamed so an interrupted run cannot leave
# a partial overlay that omits the network override.
write_overlay() {
  stage_file "$OVERLAY" write_overlay_body
}

write_overlay_body() {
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
    printf '  edge:\n'
    printf '    volumes:\n'
    printf '      - "%s:/etc/caddy/Caddyfile:ro,Z"\n' "$CADDYFILE"
    printf 'secrets:\n'
    local key
    for key in "${SECRET_KEYS[@]}"; do
      printf '  "%s":\n' "$key"
      printf '    file: "%s"\n' "$SECRETS_DIR/$key"
    done
    printf 'networks:\n'
    printf '  internal:\n'
    printf '    name: "%s"\n' "$NETWORK"
  }
}

# --- render ----------------------------------------------------------------

# render_and_check renders the shipped profile and the isolated one under the
# same project name and proves the difference is exactly the run-isolation set.
render_and_check() {
  local suffix="$1"
  local base_json="$RUN_ROOT/render-base.json"
  local render_json="$RUN_ROOT/render-$suffix.json"
  local log="$RUN_ROOT/render.log"
  # A redirect truncates in place and keeps the existing mode, so a stale file
  # written under a wider umask would stay readable. Each output is recreated.
  rm -f -- "$base_json" "$render_json" "$log"

  if ! compose_base config --format json >"$base_json" 2>"$log"; then
    print_diagnostics "$log"
    die "the shipped render failed; $(failure_log_hint "$log")"
  fi
  if ! compose config --format json >"$render_json" 2>"$log"; then
    print_diagnostics "$log"
    die "the isolated render failed; $(failure_log_hint "$log")"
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
    --shipped-network "$SHIPPED_NETWORK"
}

# failed_render_owns_directory succeeds when this invocation must remove the run
# directory it created: it failed, the render was never proven, the directory is
# this invocation's, and there is a directory to remove.
failed_render_owns_directory() {
  local rc="$1"
  if ((rc == 0)); then
    return 1
  fi
  if ((RENDER_OK == 1)); then
    return 1
  fi
  if ((CREATED_HERE == 0)); then
    return 1
  fi
  [[ -n "$RUN_ROOT" ]]
}

# cleanup_failed_render removes a run directory this invocation created when the
# run did not reach a proven state, so generated keys are not left behind with no
# supported removal path. A directory that already existed belongs to its owner
# and is never touched. The message states what actually happened: a removal that
# failed leaves the material in place and must not be reported as success.
cleanup_failed_render() {
  local rc=$?
  if ((rc != 0)) && ((${#STAGE_TEMPS[@]} > 0)); then
    # Only the temporaries this invocation created are removed. A glob under
    # RUN_ROOT followed a symbolic link and, on a directory this launcher
    # refused, deleted `.stage.*` files it never wrote.
    rm -f -- "${STAGE_TEMPS[@]}" 2>/dev/null || true
  fi
  if failed_render_owns_directory "$rc"; then
    # Only a directory this invocation created is removed, and only then is its
    # claim released: nothing can have started from it, and a directory created
    # here cannot carry a claim adopted from an earlier invocation (a claim whose
    # run directory is absent is reclaimed, then installed anew). A failed
    # re-render of an adopted run keeps its claim, because the run's stack may
    # already hold the port.
    release_edge_port
    rm -rf -- "$RUN_ROOT" 2>/dev/null || true
    if [[ ! -e "$RUN_ROOT" ]]; then
      printf 'w85-tenancy-profile.sh: removed the failed run directory %s\n' "$RUN_ROOT" >&2
    else
      printf 'w85-tenancy-profile.sh: the failed run directory and its generated material remain at %s; remove it once the cause is fixed\n' \
        "$RUN_ROOT" >&2
    fi
  fi
  release_run_lock
  return "$rc"
}

do_render() {
  [[ -z "$RUN_ID" ]] && RUN_ID="$(date -u +%Y%m%d%H%M%S)$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
  select_run "$RUN_ID" "--run-id"
  # Serialised before any port or layout decision, so two launchers for one run
  # cannot both decide what that run is.
  take_run_lock
  trap cleanup_failed_render EXIT
  # A signal is cleaned up like any other failure: the EXIT trap runs, so a
  # half-written run directory does not survive an interrupt.
  trap 'exit 130' INT
  trap 'exit 143' TERM
  trap 'exit 129' HUP
  # A pre-existing directory is proved to be this user's private one before the
  # edge port is resolved from its marker or .env. The type-only proof that ran
  # here before (`assert_not_symlink`) did not cover owner or mode, so a foreign
  # or non-private directory had its marker read before it was refused.
  assert_run_paths
  assert_reused_run_root_private
  resolve_edge_port
  resolve_compose_cli
  build_compose_env_args
  engine_identity
  assert_engine_matches

  make_run_layout
  if ((CREATED_HERE == 1)); then
    # The marker is written before the port is claimed, so a SIGKILL between the
    # two leaves a directory teardown can prove rather than an unmarked orphan.
    # An adopted directory keeps the marker it was proved with: rewriting it
    # would let this invocation vouch for a run it did not create.
    write_marker
  fi
  # The overlay is written before generation so a failed generation still leaves
  # a directory `--teardown` can prove and remove. The Caddyfile copy comes first:
  # the overlay names it and the proof reads it.
  write_caddyfile
  write_overlay
  claim_edge_port
  generate_material
  # The directory the postgres container must reach is widened only after the
  # generator has created it, and only that directory.
  grant_pgbackrest_search
  render_and_check overlay
  RENDER_OK=1

  printf 'run %s: render-only OK\n' "$RUN_ID"
  printf '  project   %s\n' "$PROJECT"
  printf '  network   %s\n' "$NETWORK"
  printf '  directory %s\n' "$RUN_ROOT"
  printf '  teardown  %q --teardown %q --run-base %q\n' "$SCRIPT_PATH" "$RUN_ID" "$RUN_BASE"
  printf 'no container, network or volume was created\n'
}

# --- start -----------------------------------------------------------------

# start_stack runs the one `compose up` and keeps the engine's output out of the
# terminal. `-d --wait` prints the failing services' logs when the wait fails, and
# those logs quote interpolated values (a DSN, a token), so the output goes to a
# 0600 file in the run directory: on failure the launcher prints the sanitised
# tail and names the log, and on success it prints nothing the engine said.
start_stack() {
  local log="$RUN_ROOT/start.log"
  rm -f -- "$log"
  if ! compose up -d --wait >"$log" 2>&1; then
    print_diagnostics "$log"
    dief "the start failed; the full log is at %q and is not printed" "$log"
  fi
}

# do_up starts an existing run. The order is the gate: prove the identity, take
# (or adopt) the port claim, then repeat the *full* render comparison and the
# forbidden-path checks immediately before the first start, and only then run
# `compose up`. A render-only proof from an earlier invocation is never trusted
# on its own: the overlay and the env file can change in between.
do_up() {
  local run_id="$1"
  select_run "$run_id" "--up"
  take_run_lock
  trap cleanup_failed_start EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  trap 'exit 129' HUP
  verify_run_paths
  resolve_edge_port
  resolve_compose_cli
  build_compose_env_args
  engine_identity
  verify_run_identity
  claim_edge_port

  # Re-run the same proof render-only uses, with the base comparison, at the
  # point of use. It refuses a changed overlay, a foreign bind, a missing or
  # misplaced secret, a foreign network or volume, and a pinned container name.
  render_and_check overlay
  assert_all_secrets_present
  # A run rendered by an earlier build still has a 0700 pgBackRest directory;
  # widen exactly that before the container has to read through it.
  grant_pgbackrest_search

  # Durable before the first start: from here on, a lost .env must not make this
  # run look like one that never started.
  record_start_attempt
  START_ATTEMPTED=1
  start_stack
  printf 'run %s: started (project %s, network %s)\n' "$RUN_ID" "$PROJECT" "$NETWORK"
  printf '  https://localhost:%s (accept the per-install CA)\n' "$EDGE_PORT"
  printf '  teardown  %q --teardown %q --run-base %q\n' "$SCRIPT_PATH" "$RUN_ID" "$RUN_BASE"
}

# pre_start_failure_owns_claim succeeds when this invocation may release the port
# claim it holds: it failed, nothing was started, and the claim is one this
# invocation installed rather than adopted.
pre_start_failure_owns_claim() {
  local rc="$1"
  if ((rc == 0)); then
    return 1
  fi
  if ((START_ATTEMPTED == 1)); then
    return 1
  fi
  ((PORT_LOCK_NEW == 1))
}

# cleanup_failed_start releases the port claim when this invocation created it and
# the proof failed *before* anything was started: nothing holds the port, and the
# claim would otherwise strand both the port and a teardown that the same tampered
# overlay refuses. A claim adopted from an earlier invocation is retained even on
# such a failure — that run may already have started a stack that holds the port,
# and only its teardown may release it. A failed `compose up` also keeps its claim,
# because a partial stack may hold it. The directory is never removed here: the
# run still owns its material.
cleanup_failed_start() {
  local rc=$?
  if pre_start_failure_owns_claim "$rc"; then
    release_edge_port
  fi
  release_run_lock
  return "$rc"
}

# assert_all_secrets_present refuses a start when any profile file secret is
# missing from the run. The render check proves the *declared* paths; this
# proves each file exists at exactly `$SECRETS_DIR/<name>` and is a real file,
# not a link, before the engine reads it.
assert_all_secrets_present() {
  local name path
  for name in "${SECRET_KEYS[@]}"; do
    path="$SECRETS_DIR/$name"
    [[ -f "$path" && ! -L "$path" ]] ||
      dief "refusing to start: %q is missing or is not a regular file; re-render the run first" "$path"
  done
}

# --- teardown --------------------------------------------------------------

# marker_value prints one value from the run's marker under a strict pattern, so
# a marker that was edited by hand cannot name another project or another tree.
marker_value() {
  local file="$1" key="$2"
  sed -n "s/^${key}=//p" "$file" | head -n1
}

# verify_run_identity proves the directory, marker, base, engine and port all
# describe one run this invocation may act on. Shared by --up and --teardown so
# a start cannot be held to a weaker standard than a removal.
verify_run_paths() {
  # Runs before anything reads the marker or .env: a symlinked or non-regular
  # file must be refused before it is opened, and the directory must be proven
  # private before its contents are parsed.
  assert_run_paths
  assert_private_dir "$RUN_ROOT"
  [[ "$(realpath -m -- "$RUN_ROOT")" == "$RUN_ROOT" ]] ||
    die "refusing: the run directory resolves through a symbolic link"
}

verify_run_identity() {
  [[ -f "$MARKER" ]] ||
    die "refusing to act on $RUN_ROOT: it has no $MARKER_NAME marker, so this launcher did not create it"
  [[ -f "$OVERLAY" ]] ||
    die "refusing to act on $RUN_ROOT: its overlay $OVERLAY is missing, so the project cannot be proven"

  local m_run_id m_project m_network m_base m_root
  m_run_id="$(marker_value "$MARKER" run_id)"
  m_project="$(marker_value "$MARKER" project)"
  m_network="$(marker_value "$MARKER" network)"
  m_base="$(marker_value "$MARKER" run_base)"
  m_root="$(marker_value "$MARKER" run_root)"

  [[ "$m_run_id" == "$RUN_ID" ]] || dief "marker run_id %q does not match %q" "$m_run_id" "$RUN_ID"
  if [[ "$m_project" == "${PROJECT_PREFIX}${RUN_ID}" ]]; then
    legacy_run_refusal
  fi
  assert_engine_matches
  [[ "$m_project" == "$PROJECT" ]] || dief "marker project %q does not match %q" "$m_project" "$PROJECT"
  [[ "$m_network" == "$NETWORK" ]] || dief "marker network %q does not match %q" "$m_network" "$NETWORK"
  [[ "$m_root" == "$RUN_ROOT" ]] || dief "marker run_root %q does not match %q" "$m_root" "$RUN_ROOT"
  [[ "$m_base" == "$RUN_BASE" ]] ||
    dief "run was created under %q; pass --run-base %q to act on it" "$m_base" "$m_base"
  [[ "$m_project" != "$SHIPPED_PROJECT" ]] || die "refusing to act on the shipped project"
  [[ "$m_network" != "$SHIPPED_NETWORK" ]] || die "refusing to act on the shipped network"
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
    print_diagnostics "$log"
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

# refuse_unproven_teardown stops a teardown that cannot prove what to remove. The
# attempt marker says Compose may have been invoked; the missing .env means this
# script can no longer render the project it would delete. Both the directory and
# the claim stay, and the message names the recovery. The commands are
# label-filtered and need no Compose file: `ps` without `-a` hides stopped
# containers that still hold the project network, `volume ls` names the volumes
# that outlive `rm -rf`, and a Compose call would need the very overlay this run
# can no longer render. Nothing broader than this project's label is suggested,
# and the directory is removed only after all three lists are empty.
refuse_unproven_teardown() {
  local label="com.docker.compose.project=$PROJECT" i cut=-1
  local -a engine=("${COMPOSE_CLI[@]}")
  # The recovery commands are engine commands. Everything before the `compose`
  # word is the engine invocation and is kept: the wrapper (`sudo -n`) is part of
  # the connection, and so are the engine's global options (`--context`,
  # `--remote`). The `compose` word and anything after it (`--ansi`, `--profile`)
  # are Compose's, and a query must not carry them to reach the recorded daemon.
  for i in "${!engine[@]}"; do
    if [[ "$(basename -- "${engine[i]}")" == "compose" ]]; then
      cut=$i
      break
    fi
  done
  if ((cut > 0)); then
    engine=("${engine[@]:0:cut}")
  fi
  {
    printf 'w85-tenancy-profile.sh: refusing to remove %q: it has no .env but carries %s,\n' "$RUN_ROOT" "$ATTEMPT_NAME"
    printf 'so containers or volumes may still exist and this run cannot prove what to remove.\n'
    printf 'The run directory and its edge-port claim are preserved. Check, with no Compose file\n'
    printf 'and with the engine connection this run recorded (DOCKER_HOST, --context or\n'
    printf 'PODMAN_CONNECTION), so the query reaches the same daemon:\n'
    printf '  %s ps -a --filter label=%s\n' "$(sanitise_diagnostic "${engine[*]}")" "$label"
    printf '  %s volume ls --filter label=%s\n' "$(sanitise_diagnostic "${engine[*]}")" "$label"
    printf '  %s network ls --filter label=%s\n' "$(sanitise_diagnostic "${engine[*]}")" "$label"
    printf 'Remove each listed container, volume and network by its own name, and remove the\n'
    printf 'directory by hand only after all three lists are empty: rm -rf %q\n' "$RUN_ROOT"
  } >&2
  exit 1
}

do_teardown() {
  local run_id="$1"
  select_run "$run_id" "--teardown"
  take_run_lock
  trap release_run_lock EXIT
  verify_run_paths
  resolve_edge_port
  resolve_compose_cli
  build_compose_env_args
  engine_identity
  verify_run_identity

  # Releasing the claim is secondary: a teardown must not fail because a
  # registry directory is unavailable, so it is skipped when it cannot be
  # prepared (release_edge_port still checks that the claim names this run).
  if ensure_port_dir; then
    PORT_LOCK="$PORT_DIR/port-$EDGE_PORT.lock"
    PORT_LOCK_HELD=1
  fi
  if [[ -f "$ENV_FILE" ]]; then
    validate_overlay
    compose down -v --remove-orphans
  elif [[ -f "$ATTEMPT_MARKER" ]]; then
    # The stack may exist but the file that names it cannot be rendered. Nothing
    # is released or removed: a claim that is still needed must survive.
    refuse_unproven_teardown
  else
    # No generated .env and no recorded start attempt: the stack cannot exist, so
    # the directory is the only artefact.
    printf 'run %s: no .env was generated and no start was recorded, so no stack can exist; removing the directory only\n' "$RUN_ID"
  fi
  release_edge_port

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
      do_up "$TEARDOWN_ID"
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
