#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DB_MIGRATE="$ROOT_DIR/infra/scripts/db-migrate.sh"
CH_MIGRATE="$ROOT_DIR/infra/scripts/clickhouse-migrate.sh"
PROTO_DIR="$ROOT_DIR/packages/proto"
DEV_COMPOSE="$ROOT_DIR/infra/compose/dev/docker-compose.yml"
DEV_ENV="$ROOT_DIR/infra/compose/dev/.env.example"
TEST_COMPOSE="$ROOT_DIR/infra/compose/test/docker-compose.yml"
TEST_ENV="$ROOT_DIR/infra/compose/test/.env.example"
OBS_COMPOSE="$ROOT_DIR/infra/compose/observability/docker-compose.yml"
OBS_ENV="$ROOT_DIR/infra/compose/observability/.env.example"
V1_COMPOSE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
# The Compose project is one explicit input: every v1 Compose command honours
# COMPOSE_PROJECT_NAME, and the profile's own name is the compatible default.
# The memory adapter resolves the container by this project and the memory
# service label, so preparation, the native memory exec and the inventory all
# bind to the same project. It never guesses a name or falls back to Docker or
# to the default project.
V1_DEFAULT_PROJECT="ibex-v1-single-node"
V1_MEMORY_SERVICE="memory"
# The supported profile uses its own operator-owned .env (0600) under
# infra/compose/v1-single-node so development credentials cannot leak in.
# IBEX_V1_ENV_FILE is the same test/tooling override gen-v1-secrets.sh uses, so a
# caller can point both at one file without writing repository state.
V1_ENV="${IBEX_V1_ENV_FILE:-$ROOT_DIR/infra/compose/v1-single-node/.env}"
MANIFEST="$ROOT_DIR/infra/tool-versions.conf"
# benchmarks/scripts/check_reproducibility.py fails closed when jsonschema is
# absent, so the gate must not inherit whatever the system interpreter happens to
# have. This venv is provisioned once from the hash-locked requirement file CI
# installs, and every wheel hash is verified on the way in.
REPRO_VENV="$ROOT_DIR/.cache/reproducibility-venv"
REPRO_REQUIREMENTS="$ROOT_DIR/.github/requirements/jsonschema.txt"
PROTO_BREAKING_AGAINST="${PROTO_BREAKING_AGAINST:-https://github.com/Rick1330/ibex-harness.git#branch=main,subdir=packages/proto}"

source "$MANIFEST"

# One library resolves the bootstrap bind directory, so this script's Compose
# wrapper, its PAT reader, gen-v1-secrets.sh and any second consumer use the same
# value. The library root is overridable so a test can point it at a temporary
# checkout; it defaults to this repository.
V1_BOOTSTRAP_LIB_ROOT="${V1_BOOTSTRAP_LIB_ROOT:-$ROOT_DIR}"
V1_BOOTSTRAP_ENV_FILE="${V1_BOOTSTRAP_ENV_FILE:-$V1_ENV}"
# shellcheck source=infra/scripts/lib/v1-bootstrap-dir.sh
source "$ROOT_DIR/infra/scripts/lib/v1-bootstrap-dir.sh"

# Per-command bootstrap state. One v1 command runs per process, and
# v1_bootstrap_prepare resets these before choosing the value, so a teardown
# cannot inherit a decision from an earlier call in the same process.
V1_BOOTSTRAP_DIR_EFFECTIVE=""
V1_BOOTSTRAP_COMPOSE_UNSET=0
V1_BOOTSTRAP_DEFAULT_ENV_FILE=""
V1_MERGED_ENV_FILE=""
V1_COMPOSE_ARGS=()

# v1_bootstrap_default_env_file_cleanup removes private temporary env files:
# the one-line interpolation file an omitted teardown value may need and the
# merged env file standalone podman-compose receives. It is registered where a
# file is created and runs on every exit path.
v1_bootstrap_default_env_file_cleanup() {
  local file
  for file in "${V1_BOOTSTRAP_DEFAULT_ENV_FILE:-}" "${V1_MERGED_ENV_FILE:-}"; do
    [[ -n "$file" ]] && rm -f -- "$file"
  done
  return 0
}

if command -v cygpath >/dev/null 2>&1 && [[ -n "${LOCALAPPDATA:-}" ]]; then
  export PATH="$(cygpath -u "$LOCALAPPDATA")/Microsoft/WinGet/Links:$PATH"
fi

require_tool() {
  local tool="$1" message="$2"
  command -v "$tool" >/dev/null 2>&1 || { echo "$message" >&2; exit 1; }
}

# v1_yaml_python prints the interpreter the v1 credential guard must use: the
# PATH python3 when it has PyYAML, otherwise a venv provisioned from the same
# hash-locked requirement file CI installs. That keeps `make repo-guards` usable
# on a host without PyYAML while the real converter cases stay mandatory.
v1_yaml_python() {
  local py venv
  py="$(command -v python3 2>/dev/null || true)"
  if [[ -n "$py" && "$py" == /* ]] && "$py" -c 'import yaml' >/dev/null 2>&1; then
    printf '%s\n' "$py"
    return 0
  fi
  venv="$ROOT_DIR/.cache/v1-pyyaml"
  if [[ ! -x "$venv/bin/python" ]] || ! "$venv/bin/python" -c 'import yaml' >/dev/null 2>&1; then
    if [[ -z "$py" || "$py" != /* ]]; then
      echo 'v1 guard: python3 must resolve to an absolute interpreter path to provision the PyYAML venv' >&2
      return 1
    fi
    "$py" -m venv "$venv" >/dev/null 2>&1 || return 1
    "$venv/bin/python" -m pip install --quiet --disable-pip-version-check \
      --no-cache-dir --only-binary :all: --require-hashes \
      -r "$ROOT_DIR/.github/requirements/pyyaml.txt" >/dev/null 2>&1 || return 1
  fi
  printf '%s\n' "$venv/bin/python"
}

runtime() {
  local requested="${IBEX_RUNTIME:-auto}"
  case "$requested" in
    docker)
      require_tool docker 'Docker CLI is missing. Install Docker Desktop/Engine and Compose v2.'
      docker compose version >/dev/null 2>&1 || { echo 'Docker Compose v2 is unavailable.' >&2; exit 1; }
      echo docker ;;
    podman)
      require_tool podman 'Podman is missing. Install Podman and podman-compose.'
      if podman compose version >/dev/null 2>&1; then echo podman
      elif command -v podman-compose >/dev/null 2>&1; then echo podman-compose
      else echo 'Podman Compose is missing. Install podman-compose.' >&2; exit 1; fi ;;
    auto)
      if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then echo docker
      elif command -v podman >/dev/null 2>&1 && (podman compose version >/dev/null 2>&1 || command -v podman-compose >/dev/null 2>&1); then
        if podman compose version >/dev/null 2>&1; then echo podman; else echo podman-compose; fi
      else echo 'No supported container runtime found. Install Docker Compose v2 or Podman + podman-compose.' >&2; exit 1; fi ;;
    *) echo "IBEX_RUNTIME must be docker, podman, or auto (got $requested)" >&2; exit 2 ;;
  esac
}

# podman_engine prints the podman invocation that owns the containers: plain
# podman for a rootless install, `sudo -n podman` when the rootful store is in
# use. Every engine call (compose, inspect, run) must use the same choice, or it
# looks in the wrong store.
podman_engine() {
  if [[ "${IBEX_PODMAN_SUDO:-0}" == 1 ]] || {
    [[ "$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null || true)" == true ]] &&
    sudo -n podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null | grep -qx false
  }; then
    echo 'sudo -n podman'
  else
    echo podman
  fi
}

# v1_bootstrap_compose_value VALUE prints the value exported to the provider
# for one resolved decision. The profile default is exported as the empty
# string, not as its absolute path: Compose's `:-` then selects the compose
# file's own `./bootstrap`, which Compose resolves relative to the file after it
# has parsed the mount spec. Passing the absolute default instead put the whole
# checkout path into the spec, so a checkout under a directory containing ':'
# failed as "too many colons" where the compose file's own `./bootstrap` had
# worked. An override is exported unchanged: it is the value the resolver
# validated.
v1_bootstrap_compose_value() {
  local value="${1:-}"
  if [[ "$value" == "$(v1_bootstrap_dir_profile_default)" ]]; then
    return 0
  fi
  printf '%s\n' "$value"
}

# compose_engine fills PODMAN_ENGINE with the podman invocation that owns the
# containers. When that invocation is a rootful `sudo -n podman` and a bootstrap
# directory is resolved for this command, it inserts one explicit
# `env IBEX_V1_BOOTSTRAP_DIR=<value>` argument: `sudo -n` resets the environment,
# so an exported variable would not arrive, and preserving the whole environment
# to carry one value is not an option. The value is the one resolved for this
# command, so `up`, `run` and `config` all render the bind source the resolver
# validated; the profile default crosses as an empty assignment so Compose still
# uses its own `./bootstrap`.
compose_engine() {
  PODMAN_ENGINE=()
  read -r -a PODMAN_ENGINE <<<"$(podman_engine)"
  local last=$(( ${#PODMAN_ENGINE[@]} - 1 ))
  if (( last >= 1 )) && [[ -n "${V1_BOOTSTRAP_DIR_EFFECTIVE:-}" ]]; then
    PODMAN_ENGINE=(
      "${PODMAN_ENGINE[@]:0:last}"
      env "IBEX_V1_BOOTSTRAP_DIR=$(v1_bootstrap_compose_value "$V1_BOOTSTRAP_DIR_EFFECTIVE")"
      "${PODMAN_ENGINE[last]}"
    )
  fi
}

# v1_extra_env_keys FILE prints one variable name per line for the assignments
# defined in a Compose env file. Only keys are emitted; values are never read
# into shell state, argv or stdout, so a private env file can carry a secret
# while compose() unsets the inherited copy of each key by name only. The
# shared dotenv reader owns Compose's grammar (export whitespace and multiline
# quoted values), so a continuation line inside a value is never a key.
v1_extra_env_keys() {
  local env_file="$1"
  python3 - "$env_file" "$ROOT_DIR/infra/scripts/lib" <<'PY'
import sys

sys.path.insert(0, sys.argv[2])
from dotenv import DotenvError, read_keys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        keys = read_keys(handle)
except (OSError, DotenvError):
    sys.exit(1)
for key in keys:
    print(key)
PY
}

# v1_merge_env_file_layers DEST FILE... appends env files in argument order to
# DEST with a newline boundary after each one, so Compose's last-assignment-wins
# applies across the files exactly as if they had been passed in that order.
v1_merge_env_file_layers() {
  local merged="$1" file
  shift
  for file in "$@"; do
    cat -- "$file" >>"$merged" || return 1
    printf '\n' >>"$merged" || return 1
  done
}

# v1_stage_merged_env_file FILE... writes one private 0600 temp file holding
# all env files in argument order and records it in V1_MERGED_ENV_FILE. Only the
# path reaches argv; the contents (which may carry secrets) never do. The EXIT
# trap removes it, and a later staging call replaces the previous temp file.
v1_stage_merged_env_file() {
  if [[ -n "${V1_MERGED_ENV_FILE:-}" ]]; then
    rm -f -- "$V1_MERGED_ENV_FILE"
    V1_MERGED_ENV_FILE=""
  fi
  local merged
  merged="$(umask 077 && mktemp "${TMPDIR:-/tmp}/ibex-compose-env.XXXXXX")" || return 1
  if ! chmod 0600 -- "$merged" || ! v1_merge_env_file_layers "$merged" "$@"; then
    rm -f -- "$merged"
    return 1
  fi
  V1_MERGED_ENV_FILE="$merged"
  trap v1_bootstrap_default_env_file_cleanup EXIT
}

# v1_podman_compose_args rebuilds V1_COMPOSE_ARGS for standalone podman-compose.
# Pinned podman-compose v1.6.0 declares --env-file as a single string and loads
# only the last flag, so when more than one env file is passed this merges them
# in argument order into one private temp file and passes that single path.
v1_podman_compose_args() {
  local -a source_args=("$@") env_files=() rebuilt=()
  local index=0 arg
  while (( index < ${#source_args[@]} )); do
    arg="${source_args[index]}"
    if [[ "$arg" == "--env-file" ]] && (( index + 1 < ${#source_args[@]} )); then
      env_files+=("${source_args[index + 1]}")
      index=$(( index + 2 ))
      continue
    fi
    rebuilt+=("$arg")
    index=$(( index + 1 ))
  done
  if (( ${#env_files[@]} <= 1 )); then
    V1_COMPOSE_ARGS=("${source_args[@]}")
    return 0
  fi
  v1_stage_merged_env_file "${env_files[@]}" || return 1
  V1_COMPOSE_ARGS=(--env-file "$V1_MERGED_ENV_FILE" "${rebuilt[@]}")
}

compose() {
  # The resolved value (or its omission) is applied to every transport, so the
  # provider renders the decision this command made rather than inheriting a raw
  # process value. Under a rootful sudo the outer `env` is dropped and
  # compose_engine adds the same value after sudo instead. The profile default
  # is applied as an empty value, so Compose interpolates the compose file's own
  # `./bootstrap` and a checkout path containing ':' never enters the mount spec.
  #
  # A private IBEX_COMPOSE_EXTRA_ENV_FILE (the org-B memory token) is the last
  # --env-file the invocation passes, but Compose lets an operator process
  # environment value win over env files for ordinary variables. An operator
  # export of the same key would therefore hide the generated org-B value even
  # though the file is passed last. Unset each key the extra file defines, by
  # name only, before the explicit bootstrap assignment so the file wins for
  # this invocation and no value enters argv. These unsets are computed from the
  # original arguments before standalone podman-compose merges env files.
  local -a env_prefix=() env_changes=()
  local arg prev="" extra_env="" key="" keys_out
  if [[ -n "${IBEX_COMPOSE_EXTRA_ENV_FILE:-}" ]]; then
    for arg in "$@"; do
      if [[ "$prev" == "--env-file" && "$arg" == "$IBEX_COMPOSE_EXTRA_ENV_FILE" ]]; then
        extra_env="$arg"
        break
      fi
      prev="$arg"
    done
  fi
  if [[ -n "$extra_env" ]]; then
    if ! keys_out="$(v1_extra_env_keys "$extra_env")"; then
      echo "cannot read keys from ${extra_env}" >&2
      return 2
    fi
    while IFS= read -r key; do
      [[ -n "$key" ]] || continue
      env_changes+=(-u "$key")
    done <<<"$keys_out"
  fi
  if (( V1_BOOTSTRAP_COMPOSE_UNSET )); then
    env_changes+=(-u IBEX_V1_BOOTSTRAP_DIR)
  elif [[ -n "${V1_BOOTSTRAP_DIR_EFFECTIVE:-}" ]]; then
    env_changes+=("IBEX_V1_BOOTSTRAP_DIR=$(v1_bootstrap_compose_value "$V1_BOOTSTRAP_DIR_EFFECTIVE")")
  fi
  if (( ${#env_changes[@]} > 0 )); then
    env_prefix=(env "${env_changes[@]}")
  fi
  case "$(runtime)" in
    docker) "${env_prefix[@]+"${env_prefix[@]}"}" docker compose "$@" ;;
    podman)
      local -a podman_bin
      compose_engine
      podman_bin=("${PODMAN_ENGINE[@]}")
      "${env_prefix[@]+"${env_prefix[@]}"}" "${podman_bin[@]}" compose "$@" ;;
    podman-compose)
      # podman-compose selects its engine with --podman-path, a single
      # executable; it has no lever for `sudo -n podman`. Refuse the rootful
      # combination instead of running Compose in the rootless store while the
      # health check inspects the rootful one.
      local -a podman_bin
      read -r -a podman_bin <<<"$(podman_engine)"
      if (( ${#podman_bin[@]} > 1 )); then
        echo 'podman-compose cannot target the rootful podman store; install the podman compose provider or run as the store owner' >&2
        return 2
      fi
      if ! v1_podman_compose_args "$@"; then
        echo 'cannot stage the merged env file for standalone podman-compose' >&2
        return 2
      fi
      "${env_prefix[@]+"${env_prefix[@]}"}" podman-compose "${V1_COMPOSE_ARGS[@]}" ;;
    *) echo "unsupported container runtime: $(runtime)" >&2; return 2 ;;
  esac
}

compose_files() {
  local kind="$1"
  case "$kind" in
    dev) printf '%s\n' -f "$DEV_COMPOSE" --env-file "$DEV_ENV" ;;
    test) printf '%s\n' -f "$TEST_COMPOSE" --env-file "$TEST_ENV" ;;
    observability) printf '%s\n' -f "$OBS_COMPOSE" --env-file "$OBS_ENV" ;;
    v1) printf '%s\n' -f "$V1_COMPOSE" --env-file "$V1_ENV" ;;
    *) echo "unknown compose stack: $kind" >&2; return 2 ;;
  esac
}

compose_with_mode() {
  local kind="$1"; shift
  local bootstrap_mode=strict
  # --relaxed-bootstrap is an internal option chosen by the teardown call sites,
  # never by the environment: nothing that can export a variable can select it.
  if [[ "$kind" == v1 && "${1:-}" == "--relaxed-bootstrap" ]]; then
    bootstrap_mode=relaxed
    shift
  fi
  local args=()
  if [[ "$kind" == v1 && "${IBEX_NETWORK:-bridge}" == host ]]; then
    echo 'IBEX_NETWORK=host is not supported for v1-single-node: the profile publishes only the edge HTTPS port' >&2
    exit 2
  fi
  if [[ "$kind" == v1 && ! -f "$V1_ENV" ]]; then
    echo "missing $V1_ENV; run: make v1-secrets" >&2
    exit 1
  fi
  if [[ "$kind" == v1 ]]; then
    # One effective bootstrap bind directory per command: planned here, then used
    # by the PAT reader, the banner and every v1 Compose invocation. Nothing is
    # created here. A start plans, proves in the render below that the provider
    # mounts that same source, and only then materialises it, so a provider that
    # would render another source refuses with nothing created. Every other
    # command plans and validates too (an unusable value is refused) and stops
    # there: `build` runs before a start's own check, so a command that prepared
    # the directory here would create or tighten it before the render was proven.
    case "${1:-}" in
      up | run) v1_bootstrap_prepare_start "$bootstrap_mode" || exit 1 ;;
      *) v1_bootstrap_prepare "$bootstrap_mode" || exit 1 ;;
    esac
  fi
  if [[ "${IBEX_NETWORK:-bridge}" == host ]]; then
    local overlay="$ROOT_DIR/infra/compose/overlays/host/${kind}.yml"
    [[ -f "$overlay" ]] || { echo "missing host-network overlay: $overlay" >&2; exit 1; }
    args+=( -p "ibex-${kind}" -f "$overlay" --env-file "$ROOT_DIR/infra/compose/${kind}/.env.example" )
  elif [[ "${IBEX_NETWORK:-bridge}" != bridge ]]; then
    echo 'IBEX_NETWORK must be bridge or host' >&2; exit 2
  else
    while IFS= read -r arg; do args+=("$arg"); done < <(compose_files "$kind")
  fi
  if [[ "$kind" == v1 && -n "${COMPOSE_PROJECT_NAME:-}" ]]; then
    # Compose reads COMPOSE_PROJECT_NAME from the process environment, but
    # `sudo -n` resets it on the rootful path. Pass the validated value as an
    # explicit argument so inspection, start and teardown target one project on
    # every transport. An unset variable keeps the compose file's own name.
    if [[ ! "$COMPOSE_PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
      printf 'invalid COMPOSE_PROJECT_NAME %q: Compose project names must match [a-z0-9][a-z0-9_-]*\n' "$COMPOSE_PROJECT_NAME" >&2
      exit 2
    fi
    args+=( -p "$COMPOSE_PROJECT_NAME" )
  fi
  if [[ -n "$V1_BOOTSTRAP_DEFAULT_ENV_FILE" ]]; then
    # Appended after the profile env file so its empty value wins: Compose then
    # interpolates ${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap} as the profile default.
    # The file holds one line and never carries a secret.
    args+=( --env-file "$V1_BOOTSTRAP_DEFAULT_ENV_FILE" )
  fi
  if [[ "$kind" == v1 && -n "${IBEX_COMPOSE_EXTRA_ENV_FILE:-}" ]]; then
    # One private, 0600 env file for values that must cross a `sudo -n`
    # boundary (the org-B memory token) and must never appear in argv. Validate
    # the path and mode here: a world-readable file would disclose the value.
    if [[ "$IBEX_COMPOSE_EXTRA_ENV_FILE" != /* || ! -f "$IBEX_COMPOSE_EXTRA_ENV_FILE" ]]; then
      echo 'IBEX_COMPOSE_EXTRA_ENV_FILE must be an absolute path to a regular file' >&2
      exit 2
    fi
    if [[ "$(stat -c %a -- "$IBEX_COMPOSE_EXTRA_ENV_FILE" 2>/dev/null || true)" != "600" ]]; then
      echo 'IBEX_COMPOSE_EXTRA_ENV_FILE must be mode 0600' >&2
      exit 2
    fi
    args+=( --env-file "$IBEX_COMPOSE_EXTRA_ENV_FILE" )
  fi
  if [[ "$kind" == v1 ]]; then
    case "${1:-}" in
      up | run)
        # Prove the provider is about to mount the directory this process
        # resolved before anything mutates. The check reads only the bootstrap
        # bind source out of the render, and the directory is created only once
        # the render agrees: a mismatch leaves the filesystem untouched.
        v1_bootstrap_verify_render "${args[@]}" || exit 1
        v1_bootstrap_materialize || exit 1
        ;;
    esac
  fi
  compose "${args[@]}" "$@"
}

# container_runtime_bin maps the compose front-end to the engine binary.
# `runtime()` may return `podman-compose`, which is a front-end and has no
# `inspect`/`run` of its own; the engine is always `podman`.
container_runtime_bin() {
  case "$(runtime)" in
    docker) echo docker ;;
    *) podman_engine ;;
  esac
}

# v1_bootstrap_use_effective_value sets V1_BOOTSTRAP_DIR_EFFECTIVE from the value
# Compose would interpolate, without validating the path, creating anything or
# printing anything. It is what a render-only command uses so its render carries
# the resolver's decision, including the profile default: leaving the variable
# empty here made an inspection disagree with a start when the process set it to
# empty and the env file named another directory, because `sudo -n` dropped the
# empty value and Compose then read the env file.
#
# One value is refused here rather than forwarded: anything carrying a newline or
# carriage return. The value reaches the provider through a command substitution
# (`env "IBEX_V1_BOOTSTRAP_DIR=$(...)"`), which strips every trailing newline, so
# `$'/tmp/private\n'` arrived as `/tmp/private` -- a different path from the one
# this command resolved, both directly and after the `sudo -n env` insertion.
# Every other command already refuses such a value (the override must be ASCII
# and canonical, and the env-file capture keeps the newline so the same check
# refuses it), so no usable decision can carry one. Refusing before the provider
# is invoked keeps the render honest instead of printing a shortened path, and
# the message names the value with %q so the newline is visible.
v1_bootstrap_use_effective_value() {
  V1_BOOTSTRAP_DIR_EFFECTIVE=""
  if v1_bootstrap_dir_effective_vars; then
    V1_BOOTSTRAP_DIR_EFFECTIVE="$V1_BOOTSTRAP_DIR_VALUE"
    if [[ "$V1_BOOTSTRAP_DIR_EFFECTIVE" == *$'\n'* || "$V1_BOOTSTRAP_DIR_EFFECTIVE" == *$'\r'* ]]; then
      v1_bootstrap_dir_reject "it contains a newline or carriage return, which the provider transport would lose or alter, so it cannot be forwarded unchanged" \
        "$V1_BOOTSTRAP_DIR_EFFECTIVE" "$V1_BOOTSTRAP_DIR_ORIGIN"
      return 1
    fi
  fi
  return 0
}

# v1_bootstrap_reset_state drops the per-command bootstrap state. A retry
# re-enters preparation, so the previous decision may not survive.
v1_bootstrap_reset_state() {
  V1_BOOTSTRAP_COMPOSE_UNSET=0
  if [[ -n "$V1_BOOTSTRAP_DEFAULT_ENV_FILE" ]]; then
    rm -f -- "$V1_BOOTSTRAP_DEFAULT_ENV_FILE"
    V1_BOOTSTRAP_DEFAULT_ENV_FILE=""
  fi
  if [[ -n "$V1_MERGED_ENV_FILE" ]]; then
    rm -f -- "$V1_MERGED_ENV_FILE"
    V1_MERGED_ENV_FILE=""
  fi
}

# v1_bootstrap_prepare_start MODE sets V1_BOOTSTRAP_DIR_EFFECTIVE for `up` and
# `run` without creating or tightening anything, so the render check in
# compose_with_mode runs first and a provider that would mount another source
# refuses before a directory exists. MODE must be strict: relaxed is chosen only
# for `down` and `stop`, and a start may never use it.
v1_bootstrap_prepare_start() {
  local mode="$1"
  if [[ "$mode" != strict ]]; then
    printf 'internal error: a starting command requires the strict bootstrap mode (got %q)\n' "$mode" >&2
    return 2
  fi
  v1_bootstrap_reset_state
  V1_BOOTSTRAP_DIR_EFFECTIVE="$(v1_bootstrap_dir_plan)" || return 1
  return 0
}

# v1_bootstrap_materialize creates or tightens the directory the start planned,
# once the render has proven the provider mounts it, and republishes the value so
# the PAT reader and the banner use the same directory as the mount. Only the
# planned value is passed: the library does not re-read the selection, so a value
# that changed since planning cannot choose another directory or another rule.
v1_bootstrap_materialize() {
  local resolved
  resolved="$(v1_bootstrap_dir_materialize "$V1_BOOTSTRAP_DIR_EFFECTIVE")" || return 1
  V1_BOOTSTRAP_DIR_EFFECTIVE="$resolved"
  return 0
}

# v1_bootstrap_prepare MODE sets V1_BOOTSTRAP_DIR_EFFECTIVE for one v1 command.
#
# MODE is `strict` or `relaxed` and is chosen by this script, never by the
# environment: no variable can select relaxed mode, so nothing that can export a
# variable can start an unvalidated bind source.
#
# strict plans the directory through the shared library, which validates an
# operator override and refuses an unusable one: a command may refuse, and none
# creates anything here. `up` and `run` use v1_bootstrap_prepare_start, which
# plans the same way, and materialise only after their render check; the secret
# generator resolves and creates for itself, and the PAT reader only plans.
# relaxed is for teardown only. `down` and `stop` must target the project they
# started, so they pass the effective value through without validating it and say
# so.
#
# Teardown cannot simply forward an unusable value: Compose parses the mount spec
# for `down` and `stop` too, so `relative/dir` fails as an undefined volume and
# `a:b:c:d` fails with too many colons, leaving the stack stranded. When the
# effective value would not parse, the variable is omitted instead, and Compose
# interpolates the profile default mount spec. Only the mount spec is affected:
# the project name is fixed by `name: ibex-v1-single-node` in the profile, so
# teardown still targets the same stack.
v1_bootstrap_prepare() {
  local mode="$1"
  v1_bootstrap_reset_state
  case "$mode" in
    strict)
      # Plan only: refuse an unusable value without creating or chmod-ing
      # anything. A start materialises after its render check; the secret
      # generator resolves and creates for itself; the PAT reader only plans, so
      # an absent credential returns its missing result without preparing a
      # directory.
      V1_BOOTSTRAP_DIR_EFFECTIVE="$(v1_bootstrap_dir_plan)" || return 1
      return 0
      ;;
    relaxed) ;;
    *)
      printf 'internal error: v1_bootstrap_prepare got mode %q, expected strict or relaxed\n' "$mode" >&2
      return 2
      ;;
  esac
  if ! v1_bootstrap_dir_effective_vars; then
    printf 'v1 teardown: IBEX_V1_BOOTSTRAP_DIR could not be read from %s; omitting it so Compose uses the profile default mount spec; nothing was created\n' "$V1_BOOTSTRAP_ENV_FILE" >&2
    V1_BOOTSTRAP_DIR_EFFECTIVE=""
    V1_BOOTSTRAP_COMPOSE_UNSET=1
    return 0
  fi
  local value="$V1_BOOTSTRAP_DIR_VALUE" origin="$V1_BOOTSTRAP_DIR_ORIGIN"
  if ! v1_bootstrap_dir_is_mount_source "$value"; then
    printf 'v1 teardown: IBEX_V1_BOOTSTRAP_DIR=%q (from %s) does not parse as a mount source in %q; omitting it so Compose uses the profile default mount spec (the value used is the profile default); the project ibex-v1-single-node is targeted by name; nothing was created\n' \
      "$value" "$origin" "${value}:/run/ibex:Z" >&2
    V1_BOOTSTRAP_DIR_EFFECTIVE=""
    V1_BOOTSTRAP_COMPOSE_UNSET=1
    # The profile env file is passed with --env-file. If it carries the unusable
    # value, unsetting the process variable would expose it again, so a later
    # one-line env file supplies an empty value; `:-` then takes the default.
    local override
    if override="$(mktemp "${TMPDIR:-/tmp}/ibex-bootstrap-default.XXXXXX" 2>/dev/null)"; then
      if printf 'IBEX_V1_BOOTSTRAP_DIR=\n' >"$override"; then
        chmod 0600 -- "$override" 2>/dev/null || true
        V1_BOOTSTRAP_DEFAULT_ENV_FILE="$override"
        trap v1_bootstrap_default_env_file_cleanup EXIT
      else
        rm -f -- "$override"
      fi
    else
      printf 'v1 teardown: could not stage an empty interpolation value; a value the profile env file carries may still be read by Compose\n' >&2
    fi
    return 0
  fi
  V1_BOOTSTRAP_DIR_EFFECTIVE="$value"
  if (( V1_BOOTSTRAP_DIR_IS_DEFAULT )); then
    printf 'v1 teardown: no override is selected; leaving the profile default %q to the compose file and its own ./bootstrap so teardown uses the same decision as a start; nothing was created\n' "$value" >&2
  else
    printf 'v1 teardown: skipping IBEX_V1_BOOTSTRAP_DIR validation (a stop must not be blocked by the override); passing %q through unchanged; nothing was created\n' "$value" >&2
  fi
  return 0
}

# v1_bootstrap_bind_source_filter FORMAT SERVICE TARGET reads a rendered Compose
# configuration on stdin and prints the source of the single mount in SERVICE
# whose target is TARGET. Anything other than exactly one match fails, so a
# render this filter does not understand blocks the command instead of being read
# as agreement.
v1_bootstrap_bind_source_filter() {
  local program
  # The program is passed with -c, not through a stdin heredoc: the rendered
  # configuration arrives on stdin, and a heredoc would consume it before the
  # program could read it.
  program="$(cat <<'PY'
import json
import sys

fmt, service, target = sys.argv[1], sys.argv[2], sys.argv[3]
text = sys.stdin.read()


def from_json(document):
    volumes = document["services"][service]["volumes"]
    return [mount.get("source") for mount in volumes if mount.get("target") == target]


def from_yaml(document):
    """Read the long form compose config renders, and the short form older providers emit."""
    matches = []
    in_service = False
    item_source = None
    for line in document.splitlines():
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if stripped == service + ":" and indent == 2:
            in_service = True
            item_source = None
            continue
        if in_service and stripped and indent <= 2:
            in_service = False
            item_source = None
        if not in_service:
            continue
        if stripped.startswith("- "):
            item_source = None
            parts = stripped[2:].strip().strip('"').split(":")
            for index, part in enumerate(parts):
                if part == target and index > 0:
                    matches.append(parts[index - 1])
            continue
        key, separator, value = stripped.partition(":")
        if not separator:
            continue
        value = value.strip().strip('"')
        if key == "source" and value:
            item_source = value
        elif key == "target" and value == target and item_source:
            matches.append(item_source)
    return matches


try:
    found = from_json(json.loads(text)) if fmt == "json" else from_yaml(text)
except (KeyError, TypeError, ValueError, AttributeError):
    found = []
if len(found) != 1 or not found[0]:
    sys.stderr.write(
        f"expected exactly one {fmt} mount with target {target} in service {service}, found {len(found)}\n"
    )
    sys.exit(1)
sys.stdout.write(found[0] + "\n")
PY
)"
  python3 -c "$program" "$@"
}

# v1_compose_bootstrap_bind_source prints the bind source the selected provider
# and store render for the bootstrap service's /run/ibex mount, and nothing else.
# The expanded configuration is piped straight into the filter: `compose config`
# resolves every interpolated secret, so it must never reach the terminal, a log
# or a file.
v1_compose_bootstrap_bind_source() {
  local rendered
  if rendered="$(compose "$@" config --format json 2>/dev/null)"; then
    printf '%s' "$rendered" | v1_bootstrap_bind_source_filter json bootstrap /run/ibex
    return
  fi
  if rendered="$(compose "$@" config 2>/dev/null)"; then
    printf '%s' "$rendered" | v1_bootstrap_bind_source_filter yaml bootstrap /run/ibex
    return
  fi
  echo 'could not render the v1 profile to read the bootstrap bind source: the provider does not support "compose config" or the profile is not configurable (run make v1-secrets and retry)' >&2
  return 1
}

# v1_bootstrap_verify_render blocks up/run unless the provider renders the exact
# directory this command resolved.
v1_bootstrap_verify_render() {
  local expected="${V1_BOOTSTRAP_DIR_EFFECTIVE:-}" rendered
  if [[ -z "$expected" ]]; then
    echo 'refusing to start: no bootstrap directory was resolved for this command' >&2
    return 1
  fi
  if ! rendered="$(v1_compose_bootstrap_bind_source "$@")"; then
    printf 'refusing to start: the bootstrap bind source could not be rendered, so it cannot be proven that Compose would mount %q\n' "$expected" >&2
    return 1
  fi
  if [[ "$rendered" != "$expected" ]]; then
    printf 'refusing to start: Compose would mount %q at /run/ibex, but the resolved bootstrap directory is %q\n' "$rendered" "$expected" >&2
    return 1
  fi
  return 0
}

# v1_bootstrap_bind_source_command prints only the rendered bind source, for an
# operator inspecting what a second consumer would mount. It resolves and creates
# nothing, so it also works while an override is invalid -- and that is exactly
# its contract: it does not validate the path, so an absolute override whose
# directory exists with a foreign owner or a mode other than 0700 is printed
# here and refused by a start. `v1 bootstrap-dir` is the validating inspection.
# The only value it refuses is one the provider transport cannot carry unchanged
# (a newline or carriage return); see v1_bootstrap_use_effective_value.
v1_bootstrap_bind_source_command() {
  local -a args=()
  if [[ ! -f "$V1_ENV" ]]; then
    echo "missing $V1_ENV; run: make v1-secrets" >&2
    return 1
  fi
  while IFS= read -r arg; do args+=("$arg"); done < <(compose_files v1)
  # The render must carry the value a start would use, including across a
  # rootful boundary, but it must not validate the path, create or announce
  # anything. A value the transport cannot carry unchanged is refused, so the
  # render can never print a shortened path.
  v1_bootstrap_use_effective_value || return 1
  v1_compose_bootstrap_bind_source "${args[@]}"
}

v1_wait_healthy() {
  # The default budget covers TEI's two-hour first-start window (compose sets
  # start_period: 7200s); a warm start returns on the first pass.
  local attempts="${IBEX_V1_HEALTH_ATTEMPTS:-3600}" i ids statuses
  local required="postgres redis auth proxy api memory embedder worker context console edge tei"
  local -a engine
  read -r -a engine <<<"$(container_runtime_bin)"
  for ((i = 1; i <= attempts; i++)); do
    if (( i % 60 == 0 )); then
      echo "v1-single-node still starting (${i} of ${attempts} checks); set IBEX_V1_HEALTH_ATTEMPTS to shorten the wait" >&2
    fi
    ids="$(compose_with_mode v1 ps -q 2>/dev/null || true)"
    if [[ -n "$ids" ]]; then
      # `ps --format json` differs between Docker Compose and podman-compose,
      # and podman-compose omits health from it entirely. Asking the runtime
      # keeps one code path for both providers.
      # shellcheck disable=SC2086
      statuses="$("${engine[@]}" inspect --format '{{.Name}}|{{index .Config.Labels "com.docker.compose.service"}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' $ids 2>/dev/null || true)"
      if V1_STATUSES="$statuses" V1_REQUIRED="$required" python3 - <<'PY'
import os
import sys

required = os.environ.get("V1_REQUIRED", "").split()
lines = [line for line in os.environ.get("V1_STATUSES", "").splitlines() if line.strip()]
if not lines:
    sys.exit(1)


def service_name(container: str) -> str:
    parts = container.lstrip("/").split("-")
    if parts and parts[-1].isdigit():
        parts = parts[:-1]
    return parts[-1] if parts else container


seen = {}
for line in lines:
    name, _, rest = line.partition("|")
    label, _, health = rest.partition("|")
    seen[label.strip() or service_name(name)] = health.strip().lower()
if any(seen.get(service) != "healthy" for service in required):
    sys.exit(1)
PY
      then
        echo 'v1-single-node services are healthy'
        return 0
      fi
    fi
    sleep 2
  done
  echo 'v1-single-node services did not all become healthy' >&2
  compose_with_mode v1 ps >&2 || true
  return 1
}

# v1_bootstrap_pat_read prints the one-time PAT on stdout. It returns 3 when the
# file is absent (a re-run after the operator consumed it), and 1 when the file
# exists but is not operator-only: a world-readable credential is a refusal, not
# a warning. The banner belongs to v1_bootstrap_pat, so the smoke path can read
# the value without printing it.
#
# The directory is resolved by v1-bootstrap-dir.sh, the same resolver the Compose
# mount and gen-v1-secrets use. The name defaults to bootstrap.pat; a caller may
# pass one simple file name (the journey's second-org proof reads org-b.pat from
# the same private directory) but never a path.
v1_bootstrap_pat_read() {
  # The PAT is written by the one-shot into a host bind mount, so it outlives
  # the container. Reading the host file avoids `cp` (which streams a tar
  # archive) and any rootful/rootless container-store mismatch.
  #
  # The credential basename is optional and defaults to bootstrap.pat, so every
  # existing caller and the documented one-time PAT keep working. A name is
  # accepted only when it is a plain file name in the approved directory: no
  # separators, no traversal, no absolute path, and nothing that resolves
  # outside that directory.
  local dir="${1:-${V1_BOOTSTRAP_DIR_EFFECTIVE:-}}"
  local name="${2:-bootstrap.pat}"
  local path mode resolved real_dir
  local -a engine
  if [[ -z "$name" || "$name" == "." || "$name" == ".." ]]; then
    echo "refusing to read a PAT with name '$name': pass a plain file name" >&2
    return 1
  fi
  case "$name" in
    */* | *\\*)
      echo "refusing to read PAT '$name': a credential name is a plain file name, not a path" >&2
      return 1
      ;;
    *) ;;
  esac
  if [[ ! "$name" =~ ^[A-Za-z0-9._-]+$ ]]; then
    echo "refusing to read PAT '$name': only letters, digits, '.', '_' and '-' are allowed" >&2
    return 1
  fi
  if [[ -z "$dir" ]]; then
    # A read plans only: an absent credential returns the missing-file result
    # without creating or chmod-ing the directory the reader would look in.
    if ! dir="$(v1_bootstrap_dir_plan)"; then
      echo 'cannot read the bootstrap PAT: the bootstrap directory did not resolve' >&2
      return 1
    fi
  fi
  path="$dir/$name"
  if [[ ! -f "$path" ]]; then
    echo "no bootstrap PAT at $path; a first install writes it once during make v1-up" >&2
    return 3
  fi
  # A symlink inside the approved directory can point anywhere; the resolved
  # path must stay the plain file the name promises.
  real_dir="$(realpath -m -- "$dir")" || return 1
  resolved="$(realpath -m -- "$path")" || return 1
  if [[ "$resolved" != "$real_dir/$name" ]]; then
    echo "refusing to read $path: it resolves outside the bootstrap directory" >&2
    return 1
  fi
  mode="$(stat -c %a -- "$path")"
  if [[ "$mode" != "600" ]]; then
    echo "refusing to read $path: mode $mode, expected 600" >&2
    return 1
  fi
  if [[ -r "$path" ]]; then
    cat -- "$path"
    return 0
  fi
  # A rootful runtime writes the file as root, so the operator cannot read it
  # directly. Read it through the image that created it: the image runs as uid
  # 10001 by default, so the read needs an explicit root user, and the mount is
  # read-only.
  local -a run_args
  read -r -a engine <<<"$(container_runtime_bin)"
  run_args=("${engine[@]}" run --rm --user 0:0 --entrypoint cat)
  run_args+=(--security-opt label=disable)
  run_args+=(-v "$dir:/run/ibex:ro" ibex-v1-auth:local "/run/ibex/$name")
  "${run_args[@]}"
}

v1_bootstrap_pat() {
  local pat rc dir
  # Reading is plan-only: a missing PAT is reported, never manufactured, so this
  # command creates and chmods nothing.
  if ! dir="$(v1_bootstrap_dir_plan)"; then
    echo 'cannot read the bootstrap PAT: the bootstrap directory did not resolve' >&2
    return 1
  fi
  # `! cmd` reports the inverted status, so capture the function's real exit
  # code before testing it. A missing file is exit 3, not a success with no
  # output.
  pat="$(v1_bootstrap_pat_read "$dir")" && rc=0 || rc=$?
  if (( rc != 0 )); then
    return "$rc"
  fi
  echo "bootstrap PAT (store it in your secret manager, then delete $dir/bootstrap.pat):" >&2
  printf '%s\n' "$pat"
}

# v1_bootstrap_dir prints the resolved bootstrap bind directory, creating it at
# mode 0700 when absent. The integrated journey compares this with its own
# exported IBEX_V1_BOOTSTRAP_DIR before it starts anything.
v1_bootstrap_dir() {
  v1_bootstrap_dir_resolve
}

# v1_pg_env prints the effective POSTGRES_USER/POSTGRES_DB from the running
# postgres container, falling back to .env only when the container is not
# running. v1_pg_exec and v1_pg_exec_rows run SQL through Compose with those
# settings; the bootstrap command generates the ids with uuid.New(), so the
# smoke must query the database the container actually created.
v1_pg_env() {
  # The effective user and database are the ones the running container was
  # initialised with. Compose interpolates POSTGRES_USER/POSTGRES_DB from the
  # process environment before .env, so reading .env alone can name a database
  # the container never created. Fall back to .env only when no container is
  # running; a failed read from a running container is returned, never turned
  # into a decided `.env` answer.
  local out="" user db
  if ! out="$(compose_with_mode v1 ps -q postgres 2>/dev/null)"; then
    echo 'cannot determine whether the postgres container is running' >&2
    return 1
  fi
  if [[ -z "${out//[[:space:]]/}" ]]; then
    user="$(v1_env_value POSTGRES_USER)"; user="${user:-ibex}"
    db="$(v1_env_value POSTGRES_DB)"; db="${db:-ibex}"
    printf '%s\t%s\n' "$user" "$db"
    return 0
  fi
  if ! out="$(compose_with_mode v1 exec -T postgres sh -c 'printf "%s\t%s\n" "${POSTGRES_USER:-ibex}" "${POSTGRES_DB:-ibex}"' 2>/dev/null)"; then
    echo 'cannot read POSTGRES_USER/POSTGRES_DB from the running postgres container' >&2
    return 1
  fi
  IFS=$'\t' read -r user db <<<"$out"
  if [[ -z "$user" || -z "$db" ]]; then
    echo 'the running postgres container returned an empty POSTGRES_USER/POSTGRES_DB' >&2
    return 1
  fi
  printf '%s\t%s\n' "$user" "$db"
}

v1_pg_exec() {
  local sql="$1" user db env_out
  env_out="$(v1_pg_env)" || return $?
  IFS=$'\t' read -r user db <<<"$env_out"
  compose_with_mode v1 exec -T postgres psql -U "$user" -d "$db" -Atc "$sql"
}

v1_pg_exec_rows() {
  local sep="$1" sql="$2" user db env_out
  env_out="$(v1_pg_env)" || return $?
  IFS=$'\t' read -r user db <<<"$env_out"
  compose_with_mode v1 exec -T postgres psql -U "$user" -d "$db" -At -F "$sep" -c "$sql"
}

v1_is_uuid() {
  local value="$1"
  python3 -c 'import sys, uuid
try:
    uuid.UUID(sys.argv[1])
except (ValueError, AttributeError):
    sys.exit(1)
' "$value" 2>/dev/null
}

# v1_smoke_org_id resolves the bootstrap organization id. IBEX_V1_ORG_ID wins so
# an operator can run the smoke against a profile whose slug they changed.
v1_smoke_org_id() {
  local org="${IBEX_V1_ORG_ID:-}" slug
  if [[ -n "$org" ]]; then
    printf '%s\n' "$org"
    return 0
  fi
  slug="$(v1_env_value IBEX_BOOTSTRAP_ORG_SLUG)"; slug="${slug:-ibex}"
  if [[ ! "$slug" =~ ^[a-z0-9-]+$ ]]; then
    echo "refusing to query an invalid organization slug: $slug" >&2
    return 1
  fi
  v1_pg_exec "SELECT id FROM ibex_core.organizations WHERE slug = '$slug' AND deleted_at IS NULL ORDER BY created_at LIMIT 1"
}

v1_smoke_agent_id() {
  local org="$1" slug
  if [[ -n "${IBEX_V1_AGENT_ID:-}" ]]; then
    printf '%s\n' "$IBEX_V1_AGENT_ID"
    return 0
  fi
  slug="$(v1_env_value IBEX_BOOTSTRAP_AGENT_SLUG)"; slug="${slug:-default}"
  if [[ ! "$slug" =~ ^[a-z0-9-]+$ ]]; then
    echo "refusing to query an invalid agent slug: $slug" >&2
    return 1
  fi
  v1_pg_exec "SELECT id FROM ibex_core.agents WHERE org_id = '$org'::uuid AND slug = '$slug' AND deleted_at IS NULL ORDER BY created_at LIMIT 1"
}

v1_edge_port() {
  local port="${IBEX_EDGE_PORT:-}"
  [[ -n "$port" ]] || port="$(v1_env_value IBEX_EDGE_PORT)"
  printf '%s\n' "${port:-443}"
}

v1_edge_ca() {
  printf '%s\n' "$ROOT_DIR/infra/compose/v1-single-node/secrets/ca.crt"
}

# v1_memory_http runs the tracked C2B probe client inside the memory container.
# It is memory-only by construction: there is no service or file argument, the
# client's base URL is fixed to the memory loopback address, and the request
# JSON (including any bearer header) travels on stdin. No credential appears in
# argv, the container environment, or a log.
#
# The container is resolved with native podman, by the explicitly selected
# project (COMPOSE_PROJECT_NAME) and the memory service label, and executed with
# native `podman exec -i`. `compose exec` is deliberately not used: it can copy
# service environment into the argv of the process it starts, which would expose
# install credentials. The adapter fails closed when `podman ps` fails or when it
# cannot resolve exactly one container in exactly that project and store, and it
# never falls back to another engine, another project or the default project.
#
# The profile's internal network is pinned to one fixed name, so every
# installation started from this compose file shares it: a second project's
# container joined to that network can answer for `postgres` and `memory`, and an
# exec here would then read or write another installation's data while this
# command believed it addressed its own. Before any exec the adapter therefore
# reads the resolved container's network and every container attached to it,
# requires each to carry the selected project's
# `com.docker.compose.project` label, and refuses when a foreign project is
# attached or when that membership cannot be read.
#
# That check and the exec are two separate store operations, and Podman has no
# lock that spans them. A container can join the network, or a label can change,
# after the last read and before the exec, so the check narrows that window; it
# does not close it, and this command does not claim atomicity it cannot
# establish. Re-reading the membership immediately before the exec would move the
# remaining gap rather than remove it, and add a second read whose own failure
# must refuse. The operator therefore holds exclusive access to the install for
# the duration of a run: no other project is created on or attached to that
# network while the probe runs. engineering/DEPLOYMENT.md states the same window
# and the same obligation.
v1_memory_http() {
  local client="$ROOT_DIR/infra/scripts/probes/b2_memory_client.py"
  if [[ ! -f "$client" ]]; then
    echo "missing $client" >&2
    return 1
  fi
  # This adapter addresses the podman store directly, so a Docker selection is
  # not a variation it can serve: `docker exec` would be a different engine and
  # store, and the command would be addressing something other than the
  # profile's memory container. Refuse, naming both the adapter's constraint and
  # the runtime `runtime()` selected. `v1 engine` still reports the actual
  # selection, because it is a read-only report rather than this exec.
  local selected_runtime
  selected_runtime="$(runtime)" || return $?
  if [[ "$selected_runtime" == docker ]]; then
    echo "the C2B memory adapter is Podman-only; IBEX_RUNTIME resolved the docker runtime, which this adapter cannot address; refusing to exec" >&2
    return 1
  fi
  require_tool podman 'Podman is missing; the C2B memory adapter uses native podman exec.'
  local -a engine
  read -r -a engine <<<"$(podman_engine)"
  local project="${COMPOSE_PROJECT_NAME:-$V1_DEFAULT_PROJECT}"
  local err_file
  if ! err_file="$(mktemp "${TMPDIR:-/tmp}/ibex-memory-http.XXXXXX" 2>/dev/null)"; then
    echo "cannot resolve the $V1_MEMORY_SERVICE container: no temporary file for podman diagnostics; refusing to guess" >&2
    return 1
  fi
  local ids rc=0
  ids="$("${engine[@]}" ps \
    --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.service=$V1_MEMORY_SERVICE" \
    --format '{{.ID}}' 2>"$err_file")" || rc=$?
  if (( rc != 0 )); then
    # A real ps failure is an inspection failure even when it already wrote
    # partial stdout, so the captured ids are never read on this path.
    local detail
    detail="$(head -c 512 "$err_file" 2>/dev/null | tr '\n' ' ' | tr -s ' ')"
    rm -f "$err_file"
    echo "cannot resolve the $V1_MEMORY_SERVICE container in project $project: podman ps failed (exit $rc)${detail:+: $detail}; refusing to guess" >&2
    return 1
  fi
  rm -f "$err_file"
  local -a id_list=()
  local line
  while IFS= read -r line; do
    [[ -z "$line" ]] || id_list+=("$line")
  done <<<"$ids"
  if (( ${#id_list[@]} != 1 )); then
    echo "cannot resolve exactly one $V1_MEMORY_SERVICE container in project $project (found ${#id_list[@]}); refusing to guess" >&2
    return 1
  fi
  # A shared network is not proof of a shared project. Read this container's
  # network, list every container attached to it, and require each one to carry
  # this project's `com.docker.compose.project` label. Membership that cannot be
  # read is not proof of isolation, so an unreadable read refuses exactly like a
  # foreign project does. The whole check is read-only and bounded: `podman
  # inspect` and `podman ps`, a 512-byte diagnostic cap, and a container cap
  # above which the network cannot be one installation.
  if ! err_file="$(mktemp "${TMPDIR:-/tmp}/ibex-memory-http.XXXXXX" 2>/dev/null)"; then
    echo "cannot read the network membership for project $project: no temporary file for podman diagnostics; refusing to guess" >&2
    return 1
  fi
  local detail="" network="" members=""
  local net_rc=0 ps_rc=0
  network="$("${engine[@]}" inspect \
    --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{"\n"}}{{end}}' \
    "${id_list[0]}" 2>"$err_file")" || net_rc=$?
  if (( net_rc != 0 )); then
    detail="$(head -c 512 "$err_file" 2>/dev/null | tr '\n' ' ' | tr -s ' ')"
    rm -f "$err_file"
    echo "cannot read the network of the $V1_MEMORY_SERVICE container ${id_list[0]} in project $project: podman inspect failed (exit $net_rc)${detail:+: $detail}; refusing to guess" >&2
    return 1
  fi
  local -a network_list=()
  while IFS= read -r line; do
    [[ -z "$line" ]] || network_list+=("$line")
  done <<<"$network"
  if (( ${#network_list[@]} != 1 )); then
    rm -f "$err_file"
    echo "cannot resolve exactly one network for the $V1_MEMORY_SERVICE container ${id_list[0]} in project $project (found ${#network_list[@]}); refusing to guess" >&2
    return 1
  fi
  local network_name="${network_list[0]}"
  # A container's network name is not proof the network still exists, and an
  # absent network is authoritative evidence that nothing can be attached to
  # it: the membership read has nothing to prove, so the exec proceeds without
  # it. Only the store's own not-found diagnostic counts as absence. Any other
  # failure is an inspection failure, and skipping the isolation proof on it
  # would silently disable the check that protects a shared network.
  local absent_net=0 net_state_rc=0
  "${engine[@]}" network inspect "$network_name" >/dev/null 2>"$err_file" || net_state_rc=$?
  if (( net_state_rc != 0 )); then
    detail="$(head -c 512 "$err_file" 2>/dev/null | tr '\n' ' ' | tr -s ' ')"
    rm -f "$err_file"
    if grep -qiE '(no such network|network .* not found|network .* does not exist)' <<<"$detail"; then
      absent_net=1
    else
      echo "cannot inspect network $network_name for project $project: podman network inspect failed (exit $net_state_rc)${detail:+: $detail}; refusing to exec" >&2
      return 1
    fi
  fi
  if (( absent_net == 0 )); then
    members="$("${engine[@]}" ps -a \
      --filter "network=$network_name" \
      --format '{{.ID}}' 2>"$err_file")" || ps_rc=$?
    if (( ps_rc != 0 )); then
      detail="$(head -c 512 "$err_file" 2>/dev/null | tr '\n' ' ' | tr -s ' ')"
      rm -f "$err_file"
      echo "cannot list the containers attached to network $network_name for project $project: podman ps failed (exit $ps_rc)${detail:+: $detail}; refusing to guess" >&2
      return 1
    fi
    local -a members_list=()
    while IFS= read -r line; do
      [[ -z "$line" ]] || members_list+=("$line")
    done <<<"$members"
    if (( ${#members_list[@]} == 0 )); then
      rm -f "$err_file"
      echo "no container is listed on network $network_name, so the membership of the $V1_MEMORY_SERVICE container ${id_list[0]} could not be read: refusing to exec in project $project" >&2
      return 1
    fi
    if (( ${#members_list[@]} > 256 )); then
      rm -f "$err_file"
      echo "network $network_name carries ${#members_list[@]} containers, more than one installation; refusing to inspect it for project $project" >&2
      return 1
    fi
    if ! printf '%s\n' "${members_list[@]}" | grep -qxF "${id_list[0]}"; then
      rm -f "$err_file"
      echo "the $V1_MEMORY_SERVICE container ${id_list[0]} is not listed on network $network_name: refusing to exec in project $project" >&2
      return 1
    fi
    local cid="" label="" foreign="" label_rc=0
    for cid in "${members_list[@]}"; do
      label_rc=0
      label="$("${engine[@]}" inspect \
        --format '{{index .Config.Labels "com.docker.compose.project"}}' \
        "$cid" 2>"$err_file")" || label_rc=$?
      if (( label_rc != 0 )); then
        detail="$(head -c 512 "$err_file" 2>/dev/null | tr '\n' ' ' | tr -s ' ')"
        rm -f "$err_file"
        echo "cannot read the project label of container $cid on network $network_name: podman inspect failed (exit $label_rc)${detail:+: $detail}; refusing to guess" >&2
        return 1
      fi
      if [[ -z "$label" ]]; then
        rm -f "$err_file"
        echo "container $cid on network $network_name carries no com.docker.compose.project label, so its project is unknown: refusing to exec in project $project" >&2
        return 1
      fi
      if [[ "$label" != "$project" ]]; then
        case " $foreign " in
          *" $label "*) ;;
          *) foreign="${foreign:+$foreign, }$label" ;;
        esac
      fi
    done
    rm -f "$err_file"
    if [[ -n "$foreign" ]]; then
      echo "network $network_name is shared with project(s) $foreign; refusing to exec in project $project" >&2
      return 1
    fi
  fi
  # `python`, not `python3`: the memory image's own healthcheck proves that name
  # resolves, and the script is version-agnostic standard library. The fixed
  # client travels with -c; the request, including its bearer header, arrives on
  # stdin. No `--env`/`-e` flag is ever passed.
  "${engine[@]}" exec -i "${id_list[0]}" python -c "$(cat "$client")"
}

# v1_smoke_http is the one curl call the assertion uses. Keeping it separate
# lets the self-test replace `curl` with a stub and exercise the parsing and
# status assertions without a running profile.
#
# A fifth argument makes the call a POST whose request body is that file: it is
# how the chat check sends its JSON payload without putting it in argv. The
# payload is static and non-sensitive, but it travels the same path as the
# token-bearing call, so there is one code path to review.
#
# A sixth argument is a file to dump the response headers into (`curl -D`). The
# chat arm reads the proxy's X-IBEX-Context-* outcome headers from it, because a
# status alone cannot say whether context assembly ran: the proxy is fail-open
# and serves the completion anyway when assembly degrades.
#
# A seventh argument is an Idempotency-Key to send. The chat arm passes the
# fresh key v1_smoke_idem_key produces; every other call leaves it empty and is
# sent without the header.
#
# The bootstrap PAT is an admin credential, so it must not appear in curl's
# argv: OpenCode (and any process monitor) logs argv. The bearer header is
# written to a 0600 curl config file and passed with --config; only the file
# path is visible.
#
# The call is bounded. Without --connect-timeout/--max-time a socket that
# accepts the TCP connection and never answers keeps curl waiting forever, and
# the smoke hangs instead of reporting a status. The `|| true` at the call site
# is what preserves the retry behaviour: a timeout leaves the status empty, the
# assertion below reports it as a failed probe, and v1_smoke's own loop decides
# whether to try again — the smoke never dies inside curl.
v1_smoke_http() {
  local url="$1" token="$2" agent="$3" body="$4" payload="${5:-}" headers="${6:-}" idem="${7:-}"
  local -a args=(
    --cacert "$(v1_edge_ca)" -sS
    --connect-timeout 5 --max-time 20
    -o "$body" -w '%{http_code}'
  )
  local cfg="" status
  [[ -n "$headers" ]] && args+=(-D "$headers")
  if [[ -n "$token" ]]; then
    cfg="$(mktemp "${TMPDIR:-/tmp}/ibex-v1-smoke-curl.XXXXXX")"
    chmod 0600 "$cfg"
    printf 'header = "Authorization: Bearer %s"\n' "$token" >"$cfg"
    args+=(--config "$cfg")
  fi
  [[ -n "$agent" ]] && args+=(-H "X-IBEX-Agent-ID: $agent")
  [[ -n "$idem" ]] && args+=(-H "Idempotency-Key: $idem")
  if [[ -n "$payload" ]]; then
    args+=(-X POST -H "Content-Type: application/json" --data-binary "@$payload")
  fi
  status="$(curl "${args[@]}" "$url" || true)"
  [[ -n "$cfg" ]] && rm -f "$cfg"
  printf '%s' "$status"
}

# v1_smoke_body_org asserts the JSON body's org_id equals the requested org.
v1_smoke_body_org() {
  local body="$1" expected="$2"
  python3 - "$body" "$expected" <<'PY'
import json
import sys

path, expected = sys.argv[1], sys.argv[2].strip().lower()
try:
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
except (OSError, ValueError):
    sys.exit(1)
actual = str(payload.get("org_id", "")).strip().lower()
sys.exit(0 if actual == expected else 1)
PY
}

# v1_smoke_body_chat asserts the one thing the exit gate's chat check means: the
# edge answered a completion with a single assistant message. It is deliberately
# narrower than "any 2xx" and narrower than a schema check: an error envelope
# carrying 200, an SSE frame, an empty choices list and an unparseable body all
# fail. The mock provider's non-stream body is that shape
# (packages/provider/mockllm/provider.go: mockJSONBody), and the proxy re-encodes
# the response through packages/responsepipeline without dropping the message.
v1_smoke_body_chat() {
  local body="$1"
  python3 - "$body" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        payload = json.load(handle)
except (OSError, ValueError):
    sys.exit(1)
if not isinstance(payload, dict):
    sys.exit(1)
choices = payload.get("choices")
if not isinstance(choices, list) or not choices:
    sys.exit(1)
first = choices[0]
message = first.get("message") if isinstance(first, dict) else None
role = message.get("role") if isinstance(message, dict) else None
sys.exit(0 if role == "assistant" else 1)
PY
}

# v1_smoke_context_fallback classifies the chat response's
# X-IBEX-Context-Fallback header. The header is the outcome signal a status
# cannot carry: context assembly is fail-open by design and the proxy answers
# the completion directive-only when the Assemble RPC degrades or comes back
# empty (services/proxy/internal/http/chat_context_assemble.go:149-157), so a
# 200 proves the chat completes and nothing about assembly.
#
# Exit 0: present and "false" — the RPC ran and did not degrade.
# Exit 1: present and "true" — the RPC fail-opened; the completion was served
#         without assembled context.
# Exit 2: absent — Assemble was never attempted, so nothing is proven. The
#         writer returns early while Attempted is false (:359-363), which covers
#         assembly disabled, a Skip-Memory request, a request with no verified
#         principal, and one too incomplete to assemble. The profile takes none
#         of those paths, so absent fails the caller instead of passing blindly.
# Exit 3: present with a value other than true/false — the header contract
#         changed, and this check must not read a drifting value as a pass.
v1_smoke_context_fallback() {
  local headers="$1"
  python3 - "$headers" <<'PY'
import sys
from pathlib import Path

try:
    raw = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
except OSError:
    sys.exit(2)
values = []
for line in raw.splitlines():
    name, sep, value = line.partition(":")
    if sep and name.strip().lower() == "x-ibex-context-fallback":
        values.append(value.strip().lower())
if not values:
    sys.exit(2)
if "true" in values:
    sys.exit(1)
sys.exit(0 if all(value == "false" for value in values) else 3)
PY
}

# v1_smoke_idem_key prints a fresh Idempotency-Key for one chat call. The key
# must differ on every invocation: the proxy's durable ledger replays the stored
# response for a repeated key, and Replay writes only the status, Content-Type
# and body (services/proxy/internal/http/chat/idempotency.go:318-322) — not the
# X-IBEX-Context-* headers the chat arm asserts — so a fixed key would answer a
# re-run from the ledger and fail the context check with no state change. uuid4
# comes from the python3 the script already uses to mint an org id (:467), so
# this adds no dependency.
v1_smoke_idem_key() {
  python3 -c 'import uuid; print(uuid.uuid4())'
}

# v1_smoke_api_error summarises the error envelope the proxy wrote to the body,
# as " (code=CODE)" or " (code=CODE, field=FIELD)". It exists because the CI
# failure this smoke reported was a bare status: a 400 with no code meant the
# full diagnosis had to be redone by hand from a response body nobody kept.
#
# Only those two fields are read. The response to a chat request can carry
# directive or memory content, and a CI log is not where that belongs; the
# bearer token is never in the body. Each value is filtered to the shape an
# error code or a field path actually has, so a body cannot inject a newline or
# a control sequence into the message. Anything that does not parse as the
# documented envelope prints nothing and the caller keeps its status-only
# message.
v1_smoke_api_error() {
  local body_file="$1"
  python3 - "$body_file" <<'PY'
import json
import re
import sys

SAFE = re.compile(r"[^A-Za-z0-9_.-]")


def safe(value, limit):
    text = value if isinstance(value, str) else ""
    return SAFE.sub("", text[:limit])


try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        payload = json.load(handle)
except (OSError, ValueError):
    sys.exit(0)
error = payload.get("error") if isinstance(payload, dict) else None
if not isinstance(error, dict):
    sys.exit(0)
code = safe(error.get("code"), 64)
if not code:
    sys.exit(0)
summary = f" (code={code}"
fields = error.get("field_errors")
if isinstance(fields, list) and fields and isinstance(fields[0], dict):
    field = safe(fields[0].get("field"), 128)
    if field:
        summary += f", field={field}"
sys.stdout.write(summary + ")")
PY
}

# v1_smoke_warmup_attempts prints the chat arm's warm-up attempt ceiling. It is
# validated the same way as IBEX_V1_SMOKE_ATTEMPTS: a zero or non-numeric value
# is a configuration error (the caller returns 5), not a silent default, because
# a broken budget would otherwise read as a probe result. Five attempts two
# seconds apart is a ten-second ceiling, proportionate to a profile whose first
# boot can take ten minutes (TEI downloads ~2.3 GB before it is healthy).
#
# `smoke_warmup_attempts_override` is how the self-test lowers the ceiling to two
# without exporting anything: it is read here, through the same numeric check, and
# is set nowhere else. The environment name is not shadowed with a local, so an arm
# that unsets or exports IBEX_V1_SMOKE_WARMUP_ATTEMPTS gets exactly what it asked
# for and no caller inherits a variable named like configuration.
v1_smoke_warmup_attempts() {
  local attempts="${smoke_warmup_attempts_override:-${IBEX_V1_SMOKE_WARMUP_ATTEMPTS:-5}}"
  if [[ ! "$attempts" =~ ^[0-9]+$ ]] || (( 10#$attempts < 1 )); then
    echo "IBEX_V1_SMOKE_WARMUP_ATTEMPTS must be a positive whole number (got '$attempts'); it bounds how many chat requests the smoke may make while the cold context path warms, so a non-positive budget can never reach the assertion: this is a configuration error, not a skip" >&2
    return 1
  fi
  printf '%s\n' "$((10#$attempts))"
}

# v1_smoke_backoff_millis prints the delay, in milliseconds, before the retry
# that follows warm-up attempt `n`: 400 ms doubling per attempt, capped at
# 4000 ms, plus up to 25% jitter drawn per call.
#
# Why not the fixed 2 s wait it replaces: AGENTS.md §8.3 requires exponential
# backoff with jitter for a retry, and a constant interval pays the same wait for
# the first, cheapest retry as for the last one, which is the retry most likely
# to outlast a cold TEI query. The jitter keeps a fleet of runners from retrying
# in lockstep after a shared stall.
#
# The attempt ceiling is unchanged (IBEX_V1_SMOKE_WARMUP_ATTEMPTS, default 5), so
# the worst case is 500 + 1000 + 2000 + 4000 = 7500 ms of sleeping -- below the
# 8000 ms the four fixed 2 s sleeps cost, and bounded because the schedule is
# capped rather than unbounded.
v1_smoke_backoff_millis() {
  local attempt="${1:-1}" delay ceiling
  if [[ ! "$attempt" =~ ^[0-9]+$ ]] || (( 10#$attempt < 1 )); then
    attempt=1
  fi
  attempt=$((10#$attempt))
  # 400 ms doubling already exceeds the cap by attempt 5; clamping the exponent
  # keeps the shift in range for any attempt number a caller passes.
  if (( attempt > 6 )); then
    attempt=6
  fi
  delay=$((400 << (attempt - 1)))
  if (( delay > 4000 )); then
    delay=4000
  fi
  ceiling=$((delay / 4))
  printf '%s\n' "$((delay + RANDOM % (ceiling + 1)))"
}

# v1_smoke_backoff_sleep waits out a delay from v1_smoke_backoff_millis. It is a
# function so the self-test can record the intervals instead of sleeping them.
v1_smoke_backoff_sleep() {
  local millis="${1:-0}"
  sleep "$(printf '%d.%03d' $((millis / 1000)) $((millis % 1000)))"
}

# v1_smoke_chat is the chat half of the smoke: the authenticated POST
# /v1/chat/completions whose response must prove context assembly ran and did
# not degrade. It is separate from v1_smoke_assert so that function stays within
# the repository's size limit.
#
# Why a bounded warm-up exists: v1_wait_healthy's required list includes
# `context`, and the container has a healthcheck
# (infra/compose/v1-single-node/compose.yml:630-637), so "services are healthy"
# is printed only when that check passes. But the check is grpc.health.v1
# SERVING, which services/context/app/server.py:521-523 sets as soon as the
# server accepts connections — not after the memory/TEI path behind an Assemble
# is proven. memory's `/ready` checks auth, Postgres and Redis, not the embedder
# (services/memory/app/probes.py:71-95), and the embedder/TEI healthchecks prove
# initialization and model load, not a warm first query. So the first chat
# request is the only readiness probe the assembly path has: "healthy" does not
# mean "ready to assemble". No healthcheck is added here on purpose — that would
# change the profile's boot behaviour and is a separate decision.
#
# What a degraded attempt actually was — this comment used to attribute every one
# of them to the 1800 ms assembly budget, and two fixes were made from that
# reading before the real cause was found. The proxy fail-opens
# (services/proxy/internal/http/chat_context_assemble.go:149-157) and logs
# `context assemble failed; fail-open` with grpc_code and elapsed_ms
# (packages/contextclient/client.go:155-172). That pair is the diagnosis:
#   Unavailable, elapsed_ms near 0 — the RPC never reached the peer: the channel
#     was connecting or between connect attempts. No budget expired, and the
#     context service may have been listening the whole time. (gRPC's default
#     MaxDelay is 120 s; ADR-0097 §4 bounds it to 2 s in this profile.)
#   DeadlineExceeded, elapsed_ms near 2000 — a genuine client timeout, at
#     IBEX_CONTEXT_ASSEMBLE_TIMEOUT
#     (infra/compose/v1-single-node/compose.yml:381).
#   DeadlineExceeded, elapsed_ms near 1800 — the server's own assembly wall
#     (IBEX_CONTEXT_TIMEOUT/IBEX_CONTEXT_DEADLINE_MS, compose.yml:624-625). A
#     third thing: it fires before the client budget, not at it.
# The warm-up retries a degraded assembly. It cannot repair a channel that has
# not connected.
#
# The warm-up distinguishes cold start from steady state without weakening the
# claim: the final attempt must still come back X-IBEX-Context-Fallback: false
# and pass the body assertion, and a profile whose assembly never succeeds
# still fails. Each attempt mints a fresh Idempotency-Key because the proxy's
# durable ledger replays a repeated key's stored response and a replay writes
# no X-IBEX-Context-* headers
# (services/proxy/internal/http/chat/idempotency.go:318-322), which would make
# the retry prove nothing. Only a degraded assembly (fallback `true`) is
# retried; a missing header, an unexpected value, a non-200 or a wrong body is
# not a transient assembly failure and fails on the attempt that produced it.
#
# On success the attempt count is recorded in V1_SMOKE_CHAT_ATTEMPTS so
# v1_smoke's PASS line can report it, and a retry is announced: a slowly
# degrading environment is then visible instead of hidden.
v1_smoke_chat() {
  local base="$1" agent="$2" pat="$3" body="$4"
  local attempts n status hrc=0 payload headers idem
  attempts="$(v1_smoke_warmup_attempts)" || return 5
  payload="$body.chat-request.json"
  headers="$body.chat-headers.txt"
  printf '%s' '{"model":"gpt-4o","messages":[{"role":"user","content":"hi"}]}' >"$payload"
  V1_SMOKE_CHAT_ATTEMPTS=0
  for ((n = 1; n <= attempts; n++)); do
    idem="$(v1_smoke_idem_key)"
    status="$(v1_smoke_http "$base/v1/chat/completions" "$pat" "$agent" "$body" "$payload" "$headers" "$idem" || true)"
    [[ "$status" == "200" ]] || {
      echo "chat completion with the bootstrap PAT returned $status, want 200$(v1_smoke_api_error "$body")" >&2
      return 1
    }
    v1_smoke_body_chat "$body" || { echo "chat completion body is not one assistant message (choices[0].message.role)" >&2; return 1; }
    hrc=0
    v1_smoke_context_fallback "$headers" || hrc=$?
    case "$hrc" in
      0)
        V1_SMOKE_CHAT_ATTEMPTS=$n
        if (( n > 1 )); then
          echo "chat completion needed $n warm-up attempt(s) before context assembly was clean" >&2
        fi
        return 0 ;;
      1)
        if (( n < attempts )); then
          echo "chat completion attempt $n of $attempts degraded context assembly (X-IBEX-Context-Fallback: true); retrying while the cold context path warms" >&2
          # Exponential backoff with jitter: the first retry is the cheapest and
          # the last is the one most likely to outlast a cold query.
          v1_smoke_backoff_sleep "$(v1_smoke_backoff_millis "$n")"
          continue
        fi ;;
      2)
        echo "chat response carried no X-IBEX-Context-Fallback header: context assembly was not attempted, so a 200 does not prove the assembly path ran" >&2
        return 1 ;;
      *)
        echo "chat response carries an unexpected X-IBEX-Context-Fallback value; want true or false" >&2
        return 1 ;;
    esac
  done
  echo "chat completion degraded context assembly after $attempts attempts: X-IBEX-Context-Fallback: true, so the proxy fail-opened to directive-only messages" >&2
  echo "the reason is the proxy's grpc_code and elapsed_ms for those attempts: the 'Profile service logs on failure (redacted)' step in .github/workflows/ci.yml dumps the proxy log; find 'context assemble failed; fail-open'" >&2
  echo "Unavailable near 0 ms = the channel never reached the peer, no budget expired; DeadlineExceeded near 2000 ms = a real client timeout (IBEX_CONTEXT_ASSEMBLE_TIMEOUT); DeadlineExceeded near 1800 ms = the context server's own assembly wall (IBEX_CONTEXT_TIMEOUT/IBEX_CONTEXT_DEADLINE_MS, infra/compose/v1-single-node/compose.yml), a third thing" >&2
  return 1
}

# v1_smoke_assert proves the profile serves an authenticated request on the chat
# path — not only the auth-probe — and that the two negative paths stay closed.
# The chat arm accepts a 200 only when the response reports a non-degraded
# context assembly, because the proxy is fail-open and a 200 alone would pass
# while assembly was skipped or degraded.
# It returns 1 instead of exiting so the self-test can assert a failure, and it
# propagates v1_smoke_chat's 5 for a malformed warm-up budget.
v1_smoke_assert() {
  local base="$1" org="$2" agent="$3" pat="$4" body="$5" status wrong_org
  status="$(v1_smoke_http "$base/v1/orgs/$org/auth-probe" "$pat" "$agent" "$body" || true)"
  [[ "$status" == "200" ]] || { echo "auth-probe with the bootstrap PAT returned $status, want 200" >&2; return 1; }
  v1_smoke_body_org "$body" "$org" || { echo "auth-probe body org_id does not match $org" >&2; return 1; }

  status="$(v1_smoke_http "$base/v1/orgs/$org/auth-probe" "" "$agent" "$body" || true)"
  [[ "$status" == "401" ]] || { echo "auth-probe without a token returned $status, want 401" >&2; return 1; }

  wrong_org="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  status="$(v1_smoke_http "$base/v1/orgs/$wrong_org/auth-probe" "$pat" "$agent" "$body" || true)"
  [[ "$status" == "403" ]] || { echo "auth-probe for a different org returned $status, want 403" >&2; return 1; }

  # The chat path, its cold-start warm-up, and the Idempotency-Key and
  # X-IBEX-Context-* rationale live in v1_smoke_chat. It returns 5 for a
  # malformed warm-up budget, which this function propagates unchanged.
  v1_smoke_chat "$base" "$agent" "$pat" "$body"
}

# v1_smoke is the O06 proof: an authenticated edge request through Caddy, not a
# static /_edge/health string. It reads the one-time bootstrap PAT (mode 600),
# resolves the org and agent ids from the profile database, then asserts the
# authenticated auth-probe, the 401/403 negatives, and an authenticated chat
# completion that did not degrade context assembly. The chat arm may retry
# within a bounded cold-start warm-up (IBEX_V1_SMOKE_WARMUP_ATTEMPTS, default 5);
# only its final attempt is the one asserted, and a profile whose assembly never
# succeeds still fails.
#
# A skip is exit 4, never 0: no readable bootstrap PAT means the authenticated
# half of the gate was not exercised, and a caller must not be able to read that
# as a pass. The code is distinct from 1 (a probe ran and failed) and from 2
# (usage). `make v1-smoke` fails on 4; `make v1-up` maps that one code to a
# printed warning so a re-run whose one-time PAT was already consumed still
# starts the profile, and propagates every other failure unchanged.
#
# A malformed retry budget is exit 5, never 4: a zero or non-numeric
# IBEX_V1_SMOKE_ATTEMPTS or IBEX_V1_SMOKE_WARMUP_ATTEMPTS means the gate was
# misconfigured, which is not the same thing as "no PAT was found". 5 is unused
# elsewhere in this script (1 is a probe failure, 2 usage, 3 is
# v1_bootstrap_pat_read's internal "absent", 4 the skip), and `make v1-up` does
# not map it, so a broken budget fails the start instead of warning past it.
v1_smoke() {
  local from_up=0
  if [[ "${1:-}" == "--from-up" ]]; then
    from_up=1
    shift
  fi
  local attempts="${IBEX_V1_SMOKE_ATTEMPTS:-15}" i rc=3 pat="" org="" agent="" port base bootstrap_dir
  # Validate the budget before either retry loop runs. With a zero budget
  # `for ((i = 1; i <= 0; i++))` never executes, rc keeps its 3 ("PAT absent")
  # initial value, and the function returned the skip code 4 even when a
  # readable PAT was sitting on disk: a broken configuration read as "no PAT".
  # A non-numeric value was worse — `set -u` made the arithmetic treat it as an
  # unset variable and bash exited 1, the code a real probe failure uses.
  if [[ ! "$attempts" =~ ^[0-9]+$ ]] || (( 10#$attempts < 1 )); then
    echo "IBEX_V1_SMOKE_ATTEMPTS must be a positive whole number (got '$attempts'); it is the retry budget for the bootstrap PAT and for the org/agent lookup, so a non-positive budget can never reach the checks: this is a configuration error, not a skip" >&2
    return 5
  fi
  # Same contract for the chat arm's warm-up budget, validated before the PAT
  # read so a broken value fails immediately instead of after the profile work.
  v1_smoke_warmup_attempts >/dev/null || return 5
  for ((i = 1; i <= attempts; i++)); do
    # The assignment inherits the function's status; `|| rc=$?` keeps `set -e`
    # from exiting on the expected "file absent" (3) result.
    pat="$(v1_bootstrap_pat_read 2>/dev/null)" && rc=0 || rc=$?
    if (( rc == 0 )); then
      break
    fi
    if (( rc != 3 )); then
      echo "bootstrap PAT is present but unreadable (mode check failed); fix its mode instead of retrying" >&2
      return 1
    fi
    sleep 2
  done
  if (( rc != 0 )); then
    if (( from_up )); then
      echo "SKIP: bootstrap PAT absent (the one-time credential was already consumed); authenticated v1 liveness is unproven on this run. Run 'make v1-smoke' with the PAT restored to prove it." >&2
    else
      bootstrap_dir="$(v1_bootstrap_dir_effective_value 2>/dev/null || v1_bootstrap_dir_profile_default)"
      echo "SKIP: cannot prove v1 liveness: no readable bootstrap PAT. Restore the one-time PAT under $bootstrap_dir/ (or re-provision it with 'make v1-provision') and re-run 'make v1-smoke'." >&2
    fi
    return 4
  fi
  # The org/agent lookup and the edge port default to the profile .env. An
  # explicit triple lets the smoke run without it, but a missing .env with any
  # default still needed is a setup error, not a probe failure.
  if [[ ! -f "$V1_ENV" && ( -z "${IBEX_V1_ORG_ID:-}" || -z "${IBEX_V1_AGENT_ID:-}" || -z "${IBEX_EDGE_PORT:-}" ) ]]; then
    echo "missing $V1_ENV; run: make v1-secrets (or set IBEX_V1_ORG_ID, IBEX_V1_AGENT_ID and IBEX_EDGE_PORT)" >&2
    return 1
  fi
  for ((i = 1; i <= attempts; i++)); do
    org="$(v1_smoke_org_id 2>/dev/null || true)"
    if [[ -n "$org" ]] && v1_is_uuid "$org"; then
      agent="$(v1_smoke_agent_id "$org" 2>/dev/null || true)"
      if [[ -n "$agent" ]] && v1_is_uuid "$agent"; then
        break
      fi
    fi
    org="" agent=""
    sleep 2
  done
  if [[ -z "$org" || -z "$agent" ]]; then
    echo "cannot resolve the bootstrap org/agent ids from the profile database; run 'make v1-ps' and 'make v1-logs'" >&2
    return 1
  fi
  port="$(v1_edge_port)"
  base="https://localhost:${port}"
  local tmp arc=0
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/ibex-v1-smoke.XXXXXX")"
  v1_smoke_assert "$base" "$org" "$agent" "$pat" "$tmp/body.json" || arc=$?
  rm -rf "$tmp"
  (( arc == 0 )) || return "$arc"
  echo "PASS: v1 auth-probe 200 through the edge with the bootstrap PAT (org_id matches $org)"
  echo "PASS: v1 auth-probe 401 without a token"
  echo "PASS: v1 auth-probe 403 for a different org path"
  echo "PASS: v1 chat completion 200 through the edge (choices[0].message.role is assistant, X-IBEX-Context-Fallback is false) after ${V1_SMOKE_CHAT_ATTEMPTS:-0} warm-up attempt(s)"
  return 0
}

# v1_smoke_selftest exercises v1_smoke_assert against a stub curl, so the
# parsing and status assertions are tested even when no profile is running. It
# is the only test of that parser, so every way the chat check can pass
# something the gate must reject has an arm here: a non-200, a 200 whose
# choices[0].message.role is not assistant, a 200 with an empty choices list, a
# 200 whose body is a JSON array rather than an object, a 200 whose body is not
# JSON, and the three assembly outcomes a 200 can carry. The last group is the
# point of the header assertion: a completion is not a pass when the proxy says
# assembly did not run (`true`) or says nothing at all (no header). The accepted
# completion body is the one the mock provider returns
# (packages/provider/mockllm/provider.go: mockJSONBody), so the parser is tested
# against what the profile serves in its current posture.
#
# Three arms cover the request the chat call must make rather than the response
# it gets back: the sent headers must carry a uuid4 Idempotency-Key, two calls
# must generate different keys, and a 400 must name its error code and the
# rejected field. The first two exist because the proxy requires the header once
# the durable ledger is wired and the stub answers either way, so without them
# the self-test passed while the real gate failed; the third is the message that
# would have said so in one line.
#
# Two further arms cover the retry budget that gates those checks: a zero and a
# non-numeric IBEX_V1_SMOKE_ATTEMPTS must both return the configuration-error
# code 5 rather than the skip code 4, with a readable PAT stubbed in place so
# the arm cannot pass by finding no PAT. The same two arms cover
# IBEX_V1_SMOKE_WARMUP_ATTEMPTS.
#
# Three arms cover the cold-start warm-up itself: a stub that degrades on the
# first attempt and is clean on the second must pass (and must have minted a
# fresh Idempotency-Key for each attempt, or the retry would replay a response
# with no context headers); a stub that degrades on every attempt must fail with
# the degraded-assembly message that names the header, the attempt count, the
# proxy's grpc_code/elapsed_ms and the log step that carries them; and a stub
# that never sends the header must still fail.
#
# The retry delay those arms wait out is asserted too, without sleeping: the
# intervals are recorded through v1_smoke_backoff_sleep and then checked for the
# 400 ms doubling plus 25% jitter bounds, for a non-decreasing schedule, for the
# cap, and for jitter itself (64 draws of one attempt must not all be identical).
# A fixed 2 s sleep fails the growth assertion, which is the finding that
# produced these arms.
v1_smoke_selftest() {
  local org="11111111-1111-4111-8111-111111111111"
  local agent="22222222-2222-4222-8222-222222222222"
  local pat="ibex_pat_selftest"
  local stub_chat="ok"
  local stub_chat_body='{"id":"mock","object":"chat.completion","choices":[{"index":0,"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}],"usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}}'
  V1_SMOKE_SELFTEST_TMP="$(mktemp -d "${TMPDIR:-/tmp}/ibex-v1-smoke-selftest.XXXXXX")"
  # The trap runs at script exit, after this function's locals are gone, so the
  # directory is held in a global and the expansion is guarded.
  trap 'rm -rf "${V1_SMOKE_SELFTEST_TMP:-}"' EXIT
  local tmp="$V1_SMOKE_SELFTEST_TMP"
  # Two attempts prove the loop; the default five would make every degrading arm
  # sleep through four intervals for no extra coverage.
  local smoke_warmup_attempts_override=2

  # One stub answers both probes. `stub_chat` selects the arm, so each negative
  # case differs from the accepted one by a single value rather than by a copied
  # curl replacement. The token is read from the 0600 config file, which is the
  # path v1_smoke_http actually uses. The chat request headers are written to
  # `$tmp/chat-request-headers.txt`, so the arm asserting that the chat call
  # carries an Idempotency-Key reads what curl was actually handed rather than
  # trusting the call site.
  #
  # The chat headers mirror what the proxy writes (chat_context_assemble.go:364-370):
  # the accepted arm carries all three X-IBEX-Context-* headers with fallback
  # `false`, which is what a healthy assembly on the profile produces.
  stub_chat_headers() {
    local status="$1"
    printf 'HTTP/1.1 %s X\r\n' "$status"
    case "$stub_chat" in
      fallback-absent) printf 'X-IBEX-Memories-Injected: 0\r\nX-IBEX-Context-Tokens: 12\r\n' ;;
      fallback-true) printf 'X-IBEX-Memories-Injected: 0\r\nX-IBEX-Context-Tokens: 0\r\nX-IBEX-Context-Fallback: true\r\n' ;;
      fallback-unexpected) printf 'X-IBEX-Context-Fallback: degraded\r\n' ;;
      fallback-then-clean)
        local n
        n="$(cat "$tmp/chat-attempt" 2>/dev/null || printf 0)"
        n=$((n + 1))
        printf '%s' "$n" >"$tmp/chat-attempt"
        if (( n == 1 )); then
          printf 'X-IBEX-Memories-Injected: 0\r\nX-IBEX-Context-Tokens: 0\r\nX-IBEX-Context-Fallback: true\r\n'
        else
          printf 'X-IBEX-Memories-Injected: 0\r\nX-IBEX-Context-Tokens: 12\r\nX-IBEX-Context-Fallback: false\r\n'
        fi ;;
      *) printf 'X-IBEX-Memories-Injected: 0\r\nX-IBEX-Context-Tokens: 12\r\nX-IBEX-Context-Fallback: false\r\n' ;;
    esac
    printf '\r\n'
  }

  stub_curl() {
    local out="" url="" token="" cfg="" hdr="" status=200 body="" h=""
    local -a sent=()
    while (( $# )); do
      case "$1" in
        -o) out="$2"; shift 2 ;;
        -D) hdr="$2"; shift 2 ;;
        --cacert|-w|--connect-timeout|--max-time) shift 2 ;;
        --config) cfg="$2"; shift 2 ;;
        -X|--data-binary) shift 2 ;;
        -H) sent+=("$2"); shift 2 ;;
        -sS) shift ;;
        *) url="$1"; shift ;;
      esac
    done
    if [[ -n "$cfg" ]]; then
      token="$(sed -n 's/^header = "Authorization: Bearer \(.*\)"$/\1/p' "$cfg")"
    fi
    if [[ "$url" == *"/v1/chat/completions" ]]; then
      if [[ ${#sent[@]} -gt 0 ]]; then
        printf '%s\n' "${sent[@]}" >"$tmp/chat-request-headers.txt"
      fi
      # Record the Idempotency-Key of every chat call, so the warm-up arm can
      # prove each attempt carried a fresh one rather than replaying the ledger.
      for h in "${sent[@]}"; do
        if [[ "$h" == Idempotency-Key:* ]]; then
          printf '%s\n' "${h#Idempotency-Key: }" >>"$tmp/chat-idem-keys.txt"
        fi
      done
      if [[ -z "$token" ]]; then
        status=401; body='{"error":{"code":"MISSING_TOKEN"}}'
      else
        case "$stub_chat" in
          non-200) status=500; body='{"error":{"code":"INTERNAL_ERROR"}}' ;;
          validation) status=400; body='{"error":{"code":"VALIDATION_ERROR","message":"Request validation failed","field_errors":[{"field":"header.Idempotency-Key","code":"REQUIRED","message":"Idempotency-Key is required for chat completions"}]}}' ;;
          wrong-role) body='{"id":"mock","object":"chat.completion","choices":[{"index":0,"message":{"role":"user","content":"ok"}}]}' ;;
          no-choices) body='{"id":"mock","object":"chat.completion","choices":[]}' ;;
          not-an-object) body='[]' ;;
          malformed) body='{"id":"mock","object":"chat.completion","choices":[' ;;
          *) body="$stub_chat_body" ;;
        esac
      fi
      [[ -n "$hdr" ]] && stub_chat_headers "$status" >"$hdr"
    else
      case "$stub_chat" in
        wrong-org) body='{"org_id":"33333333-3333-4333-8333-333333333333"}' ;;
        *) body="{\"org_id\":\"$org\"}" ;;
      esac
      if [[ "$url" != *"/orgs/$org/auth-probe" ]]; then
        status=403; body='{"error":"forbidden"}'
      elif [[ -z "$token" ]]; then
        status=401; body='{"error":"missing token"}'
      fi
    fi
    [[ -n "$out" ]] && printf '%s' "$body" >"$out"
    printf '%s' "$status"
  }

  if (
    curl() { stub_curl "$@"; }
    v1_smoke_assert "https://stub" "$org" "$agent" "$pat" "$tmp/body.json"
  ); then
    echo "PASS: v1-smoke self-test accepts a 200+matching-org auth-probe, its 401 and 403, and one assistant completion with X-IBEX-Context-Fallback: false"
  else
    echo "FAIL: v1-smoke self-test rejected a well-formed stub" >&2
    return 1
  fi

  # The accepted chat call must have carried an Idempotency-Key, and it must look
  # like the uuid4 v1_smoke_idem_key mints. Without this arm the header could be
  # dropped from the call site and the self-test would still pass, because the
  # stub answers a chat request whatever headers it is given — which is exactly
  # how the requirement reached CI unexercised.
  if ! grep -Eq '^Idempotency-Key: [0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$' \
    "$tmp/chat-request-headers.txt" 2>/dev/null; then
    echo "FAIL: v1-smoke self-test saw no uuid4 Idempotency-Key on the chat request (headers: $(cat "$tmp/chat-request-headers.txt" 2>/dev/null || echo none))" >&2
    return 1
  fi
  echo "PASS: v1-smoke self-test sends a uuid4 Idempotency-Key on the chat request"

  # A key that repeats would replay the stored response instead of running the
  # provider, and a replay carries no X-IBEX-Context-* headers, so the chat arm
  # would fail on every run after the first. Two calls must therefore differ, so
  # each key is minted into its own local and the two locals are compared: the
  # assertion is about two separate calls, which two inline substitutions cannot
  # say without reading as one expression compared with itself.
  local idem_first="" idem_second=""
  idem_first="$(v1_smoke_idem_key)"
  idem_second="$(v1_smoke_idem_key)"
  if [[ "$idem_first" == "$idem_second" ]]; then
    echo "FAIL: v1-smoke self-test generated the same Idempotency-Key twice; a repeated key replays the ledger and drops the context headers" >&2
    return 1
  fi
  echo "PASS: v1-smoke self-test generates a distinct Idempotency-Key per call"

  # A negative arm passes only when the assertion fails. An accepted stub here
  # is the defect: the parser would let the gate pass on something it must
  # reject. Optional arguments are substrings the failure message must name, so
  # the diagnostics that make a CI failure actionable are tested too.
  assert_rejected_mentions() {
    local label="$1"; shift
    local msg got=0 want
    msg="$(
      curl() { stub_curl "$@"; }
      v1_smoke_assert "https://stub" "$org" "$agent" "$pat" "$tmp/body.json" 2>&1
    )" || got=$?
    if (( got == 0 )); then
      echo "FAIL: v1-smoke self-test accepted $label" >&2
      return 1
    fi
    for want in "$@"; do
      if [[ "$msg" != *"$want"* ]]; then
        echo "FAIL: v1-smoke self-test failure message for $label does not mention '$want' (got: $msg)" >&2
        return 1
      fi
    done
    if (( $# > 0 )); then
      echo "PASS: v1-smoke self-test rejects $label and names $*"
    else
      echo "PASS: v1-smoke self-test rejects $label"
    fi
  }

  stub_chat="wrong-org"
  assert_rejected_mentions "a mismatched org_id body" || return 1
  stub_chat="non-200"
  assert_rejected_mentions "a chat completion whose status is not 200" || return 1
  stub_chat="wrong-role"
  assert_rejected_mentions "a 200 chat body whose choices[0].message.role is not assistant" || return 1
  stub_chat="no-choices"
  assert_rejected_mentions "a 200 chat body with an empty choices list" || return 1
  stub_chat="not-an-object"
  assert_rejected_mentions "a 200 chat body that is a JSON array, not an object" || return 1
  stub_chat="malformed"
  assert_rejected_mentions "a 200 chat body that is not valid JSON" || return 1
  # Degrading on every attempt is the defect the warm-up must not hide: the
  # final attempt is still degraded, so the gate fails with a message that names
  # the assertion that failed (the header and the attempt count) and where the
  # reason lives — the proxy's grpc_code/elapsed_ms in the failing job's redacted
  # log step — plus the three readings of that pair. The message must NOT name
  # the 1800 ms wall as "the deadline it was given": a degraded assembly reported
  # as Unavailable near 0 ms never reached a budget at all, and that attribution
  # sent two earlier rounds to the wrong place.
  stub_chat="fallback-true"
  assert_rejected_mentions "a 200 chat completion that reports X-IBEX-Context-Fallback: true on every attempt" \
    "degraded context assembly" "X-IBEX-Context-Fallback: true" "after 2 attempts" \
    "grpc_code" "elapsed_ms" "Profile service logs on failure (redacted)" \
    "Unavailable" "2000" "IBEX_CONTEXT_ASSEMBLE_TIMEOUT" "1800" || return 1
  stub_chat="fallback-absent"
  assert_rejected_mentions "a 200 chat completion that carries no X-IBEX-Context-Fallback header (assembly unproven)" \
    "no X-IBEX-Context-Fallback header" || return 1
  stub_chat="fallback-unexpected"
  assert_rejected_mentions "a 200 chat completion whose X-IBEX-Context-Fallback is neither true nor false" \
    "unexpected X-IBEX-Context-Fallback value" || return 1

  # A cold profile degrades the first assembly and serves the second cleanly.
  # The arm must pass, report that two attempts were needed, and show that each
  # attempt carried a distinct Idempotency-Key: a repeated key would replay the
  # stored response, which carries no X-IBEX-Context-* headers, so the retry
  # would prove nothing.
  stub_chat="fallback-then-clean"
  rm -f "$tmp/chat-attempt" "$tmp/chat-idem-keys.txt"
  local warmup_out warmup_rc=0
  warmup_out="$(
    curl() { stub_curl "$@"; }
    v1_smoke_assert "https://stub" "$org" "$agent" "$pat" "$tmp/body.json" 2>&1
  )" || warmup_rc=$?
  if (( warmup_rc != 0 )); then
    echo "FAIL: v1-smoke self-test rejected a degraded first attempt followed by a clean second" >&2
    return 1
  fi
  if [[ "$warmup_out" != *"needed 2 warm-up attempt"* ]]; then
    echo "FAIL: v1-smoke self-test did not report the two attempts a warm-up needed (got: $warmup_out)" >&2
    return 1
  fi
  echo "PASS: v1-smoke self-test accepts a degraded first attempt followed by a clean second, and reports 2 attempts"
  if [[ "$(wc -l <"$tmp/chat-idem-keys.txt" 2>/dev/null | tr -d ' ')" != "2" ]] ||
    [[ "$(sort -u "$tmp/chat-idem-keys.txt" 2>/dev/null | wc -l | tr -d ' ')" != "2" ]]; then
    echo "FAIL: v1-smoke self-test did not mint a fresh Idempotency-Key on each warm-up attempt" >&2
    return 1
  fi
  echo "PASS: v1-smoke self-test minted a distinct Idempotency-Key for each warm-up attempt"

  # A non-200 must say why, not only what. The v1 smoke failed in CI with a bare
  # "returned 400" and the diagnosis had to be redone by hand from a response
  # body no one kept; the message now names the proxy's own error code and the
  # field the proxy rejected.
  stub_chat="validation"
  assert_rejected_mentions "a 400 whose field_errors names header.Idempotency-Key" \
    "code=VALIDATION_ERROR" "field=header.Idempotency-Key" || return 1

  # The retry budget is validated before the first loop, so a zero or
  # non-numeric IBEX_V1_SMOKE_ATTEMPTS is a configuration error (exit 5), not
  # the skip code 4. Before that check existed, attempts=0 left rc at 3 and the
  # function returned 4, so `make v1-up` printed a warning for a broken
  # configuration; a non-numeric value exited 1 out of bash arithmetic, the code
  # a real probe failure uses.
  #
  # The same contract covers IBEX_V1_SMOKE_WARMUP_ATTEMPTS, which v1_smoke
  # validates before the PAT read. The PAT read is stubbed to succeed on purpose:
  # the arm proves the configuration error wins over a readable PAT, which is the
  # reported case (a zero budget skipped even when the PAT was present).
  assert_smoke_config_error() {
    local label="$1" name="$2" value="$3" got=0
    (
      v1_bootstrap_pat_read() { printf '%s\n' "$pat"; }
      unset IBEX_V1_SMOKE_ATTEMPTS IBEX_V1_SMOKE_WARMUP_ATTEMPTS \
        smoke_warmup_attempts_override
      export "$name=$value"
      v1_smoke
    ) >/dev/null 2>&1 || got=$?
    if (( got != 5 )); then
      echo "FAIL: v1-smoke self-test returned $got for $label, want 5 (configuration error)" >&2
      return 1
    fi
    echo "PASS: v1-smoke self-test returns 5 (configuration error) for $label"
  }
  assert_smoke_config_error "IBEX_V1_SMOKE_ATTEMPTS=0 with a readable PAT" IBEX_V1_SMOKE_ATTEMPTS 0 || return 1
  assert_smoke_config_error "a non-numeric IBEX_V1_SMOKE_ATTEMPTS (nope)" IBEX_V1_SMOKE_ATTEMPTS nope || return 1
  assert_smoke_config_error "IBEX_V1_SMOKE_WARMUP_ATTEMPTS=0 with a readable PAT" IBEX_V1_SMOKE_WARMUP_ATTEMPTS 0 || return 1
  assert_smoke_config_error "a non-numeric IBEX_V1_SMOKE_WARMUP_ATTEMPTS (nope)" IBEX_V1_SMOKE_WARMUP_ATTEMPTS nope || return 1

  # The warm-up retry must back off, and the backoff is observable without
  # sleeping: v1_smoke_backoff_sleep is overridden to record its argument, and
  # the same always-degraded stub drives four attempts, so three intervals are
  # recorded. A fixed delay records three identical values and fails the bounds
  # and growth assertions below; dropping the call entirely is caught by the
  # interval count. That is the regression these arms pin.
  local backoff_log backoff_rc=0 index want_min want_max previous=0
  local -a intervals=()
  backoff_log="$tmp/backoff-ms.txt"
  : >"$backoff_log"
  stub_chat="fallback-true"
  (
    curl() { stub_curl "$@"; }
    v1_smoke_backoff_sleep() { printf '%s\n' "$1" >>"$backoff_log"; }
    smoke_warmup_attempts_override=4
    v1_smoke_assert "https://stub" "$org" "$agent" "$pat" "$tmp/body.json"
  ) >/dev/null 2>&1 || backoff_rc=$?
  if (( backoff_rc == 0 )); then
    echo "FAIL: v1-smoke self-test accepted a chat that degraded on all 4 attempts" >&2
    return 1
  fi
  while IFS= read -r index; do
    intervals+=("$index")
  done <"$backoff_log"
  if (( ${#intervals[@]} != 3 )); then
    echo "FAIL: v1-smoke self-test recorded ${#intervals[@]} backoff interval(s) across 4 attempts, want 3" >&2
    return 1
  fi
  for index in 0 1 2; do
    want_min=$((400 << index))
    want_max=$((want_min + want_min / 4))
    if (( intervals[index] < want_min || intervals[index] > want_max )); then
      echo "FAIL: v1-smoke self-test backoff interval $((index + 1)) was ${intervals[index]} ms, want ${want_min}..${want_max} ms (400 ms doubling plus up to 25% jitter)" >&2
      return 1
    fi
    if (( intervals[index] < previous )); then
      echo "FAIL: v1-smoke self-test backoff shrank: interval $((index + 1)) is ${intervals[index]} ms after ${previous} ms" >&2
      return 1
    fi
    previous="${intervals[index]}"
  done
  echo "PASS: v1-smoke self-test backs off ${intervals[*]} ms across 3 retries, non-decreasing and inside the 400 ms doubling plus 25% jitter bounds"

  # Jitter, sampled rather than inferred: 64 draws of the second retry's delay
  # must produce more than one value. A constant delay produces exactly one. The
  # window holds 201 values, so 64 identical draws cannot be chance: this arm does
  # not flake, and it fails a fixed delay deterministically.
  local first_sample="" differing=0 sample
  for ((index = 0; index < 64; index++)); do
    sample="$(v1_smoke_backoff_millis 2)"
    if [[ -z "$first_sample" ]]; then
      first_sample="$sample"
    elif [[ "$sample" != "$first_sample" ]]; then
      differing=$((differing + 1))
    fi
  done
  if (( differing == 0 )); then
    echo "FAIL: v1-smoke self-test saw the same backoff value 64 times (${first_sample} ms); the delay carries no jitter" >&2
    return 1
  fi
  echo "PASS: v1-smoke self-test jitters the backoff ($differing of 64 draws of the second retry differed from ${first_sample} ms)"

  # The cap is what bounds the total. The default budget is five attempts, so
  # the worst case is 500 + 1000 + 2000 + 4000 = 7500 ms of sleeping.
  local capped
  capped="$(v1_smoke_backoff_millis 12)"
  if (( capped < 4000 || capped > 5000 )); then
    echo "FAIL: v1-smoke self-test backoff for attempt 12 was ${capped} ms, want 4000..5000 ms (4000 ms cap plus up to 25% jitter)" >&2
    return 1
  fi
  echo "PASS: v1-smoke self-test caps the backoff at 4000 ms plus jitter (${capped} ms for attempt 12)"
  return 0
}

# v1_canonical_path prints an absolute, directory-resolved spelling of a path
# without requiring the file itself to exist. readlink -f is not portable (macOS
# has no -f), so the directory is resolved with cd -P and the last component is
# kept as given.
v1_canonical_path() {
  local path="$1" dir
  if ! dir="$(cd "$(dirname "$path")" 2>/dev/null && pwd -P)"; then
    printf '%s\n' "$path"
    return 0
  fi
  printf '%s\n' "$dir/$(basename "$path")"
}

# v1_pgbackrest_conf resolves the repository config the platform scripts use and
# refuses the shipped .example. It is the same path resolution as
# pgbackrest-backup.sh, so the wrapper fails before a destructive restore can
# start.
#
# The .example rejection is by identity, not by file name: the path is resolved
# through its directory, so an absolute path, a relative path, and a symlinked
# parent all compare equal to the template. The template exists on disk, so the
# missing-file check alone would pass it through to pgBackRest with placeholder
# credentials.
v1_pgbackrest_conf() {
  local conf="${PGBACKREST_CONF:-$ROOT_DIR/infra/backup/pgbackrest/pgbackrest.conf}"
  local real="$ROOT_DIR/infra/backup/pgbackrest/pgbackrest.conf"
  local example="$real.example"
  if [[ "$(v1_canonical_path "$conf")" == "$(v1_canonical_path "$example")" ]]; then
    cat >&2 <<EOF
refusing the shipped pgBackRest template as the config: $conf
$example carries placeholder repository settings and no credentials, so a backup
or restore that started here would fail halfway through. Copy it to
$real, fill the credentials, and point PGBACKREST_CONF at that file (or leave
PGBACKREST_CONF unset to use that path by default).
EOF
    return 1
  fi
  if [[ ! -f "$conf" ]]; then
    cat >&2 <<EOF
missing pgBackRest config: $conf
The repository ships only infra/backup/pgbackrest/pgbackrest.conf.example.
Copy it to $real and fill the repository credentials; do not point
PGBACKREST_CONF at the example.
EOF
    return 1
  fi
  printf '%s\n' "$conf"
}

# v1_container_cli prints the engine invocation that owns the profile's
# containers, for the platform scripts and for `dev-tool.sh v1 engine`.
#
# It is resolved through the same path Compose uses: runtime() selects the
# front-end and podman_engine() owns the podman store, including the multi-word
# `sudo -n podman` a rootful install needs. The memory adapter's native exec
# resolves its engine the same way, so a documented preflight that reads the
# store with this value reads the store the profile runs in. A caller that runs
# plain `podman inspect`/`podman ps` under a rootful install reads the rootless
# store instead.
#
# IBEX_CONTAINER_CLI is deliberately not consulted here. It is a test-only
# override read by the platform scripts themselves (pgbackrest-backup.sh,
# pgbackrest-restore.sh) when they are invoked directly; it is not a
# profile-engine selector. Honouring it here would let
# `IBEX_CONTAINER_CLI='podman --remote'` make the preflight inspect one store
# while Compose and the memory adapter used another, and the same-store
# guarantee in engineering/DEPLOYMENT.md would be false.
#
# The platform scripts split the value into an argv array, so a multi-word
# engine is passed through consistently instead of being rejected here (that
# rejection made a rootful profile unable to arm archiving at all).
v1_container_cli() {
  case "$(runtime)" in
    docker)
      printf 'docker\n'
      return 0 ;;
    *)
      # podman / podman-compose: the podman engine resolution below owns both.
      ;;
  esac
  podman_engine
}

# v1_backup_env exports the repository credentials the restore container needs.
# They live in .env (0600) and are never placed on a command line; the backup
# path does not need them because it execs into the postgres container, which
# already carries them in its environment.
v1_backup_env() {
  PGBACKREST_REPO1_CIPHER_PASS="$(v1_env_value PGBACKREST_REPO1_CIPHER_PASS)"
  PGBACKREST_REPO1_S3_KEY="$(v1_env_value IBEX_OBJECTSTORE_ACCESS_KEY)"
  PGBACKREST_REPO1_S3_KEY_SECRET="$(v1_env_value IBEX_OBJECTSTORE_SECRET_KEY)"
  export PGBACKREST_REPO1_CIPHER_PASS PGBACKREST_REPO1_S3_KEY PGBACKREST_REPO1_S3_KEY_SECRET
}

# v1_backup_init arms WAL archiving. It runs inside the postgres container
# (the image carries pgBackRest and the stanza config), and stanza-create is
# idempotent, so this is safe on every start.
#
# --soft turns a failure into a warning: a repository outage must not stop the
# profile from serving, and the archive command will retry the WAL it could not
# push. The warning is loud because archiving is not armed until this succeeds.
v1_backup_init() {
  local soft=0 cid cli
  if [[ "${1:-}" == "--soft" ]]; then
    soft=1
    shift
  fi
  # Both hard guards sit inside the soft contract, not before it. `make v1-up`
  # has already built and started every service by the time this arm runs, and
  # its documented behaviour is that a failed arm is printed as a warning; a
  # `return 1` here would make a healthy profile exit non-zero at the last step.
  # The config guard can legitimately fail here (a missing repository config).
  # The engine guard accepts the multi-word `sudo -n podman` a rootful store
  # needs, so a healthy rootful profile is no longer turned into a warning.
  # Strict `make v1-backup-init` still fails loudly through the same guards.
  if ! v1_pgbackrest_conf >/dev/null; then
    if (( soft )); then
      echo "WARNING: pgBackRest config missing or refused; PITR is NOT armed." >&2
      echo "WARNING: fix the config, then run make v1-backup-init." >&2
      return 0
    fi
    return 1
  fi
  if ! cli="$(v1_container_cli)"; then
    if (( soft )); then
      echo "WARNING: pgBackRest container CLI could not be resolved; PITR is NOT armed." >&2
      return 0
    fi
    return 1
  fi
  cid="$(compose_with_mode v1 ps -q postgres 2>/dev/null | head -n1 || true)"
  if [[ -z "$cid" ]]; then
    if (( soft )); then
      echo "WARNING: postgres container not found; pgBackRest stanza not initialised" >&2
      return 0
    fi
    echo "postgres container not found; run make v1-up first" >&2
    return 1
  fi
  if IBEX_CONTAINER_CLI="$cli" PGBACKREST_EXEC_CONTAINER="$cid" \
    bash "$ROOT_DIR/infra/scripts/platform/pgbackrest-backup.sh" stanza-create; then
    return 0
  fi
  if (( soft )); then
    echo "WARNING: pgBackRest stanza-create failed; PITR is NOT armed." >&2
    echo "WARNING: WAL is retained in pg_wal until archiving succeeds. Fix the repository and run make v1-backup-init." >&2
    return 0
  fi
  return 1
}

v1_backup() {
  local type="${1:-full}" cid cli
  case "$type" in
    full|diff|incr|check|stanza-create) : ;;
    *) echo "usage: make v1-backup TYPE=full|diff|incr|check|stanza-create" >&2; return 2 ;;
  esac
  v1_pgbackrest_conf >/dev/null || return 1
  if ! cli="$(v1_container_cli)"; then
    return 1
  fi
  # The backup must run where the cluster is. The v1 postgres image carries
  # pgBackRest and the repository credentials, so the script execs into it
  # instead of talking to the cluster over the network.
  cid="$(compose_with_mode v1 ps -q postgres 2>/dev/null | head -n1 || true)"
  if [[ -z "$cid" ]]; then
    echo "postgres container not found; run make v1-up first" >&2
    return 1
  fi
  IBEX_CONTAINER_CLI="$cli" PGBACKREST_EXEC_CONTAINER="$cid" \
    bash "$ROOT_DIR/infra/scripts/platform/pgbackrest-backup.sh" "$type"
}

# Both restore paths pin the profile's own Compose file. pgbackrest-restore.sh
# defaults COMPOSE_FILE to infra/compose/dev/docker-compose.yml, so without this
# a v1 restore would stop the dev stack's Postgres and resolve the dev volume.
# The v1 file carries `name: ibex-v1-single-node`, and Compose loads .env from
# the Compose file's directory, which is exactly infra/compose/v1-single-node.
#
# The restore runs the profile's own postgres image as uid 999: a root-owned
# restore would leave a data directory the server cannot read, and the image
# already carries the matching pgBackRest version.
v1_restore_env() {
  v1_backup_env
  PGBACKREST_IMAGE="ibex-v1-postgres:local"
  PGBACKREST_RESTORE_USER="postgres"
  IBEX_CONTAINER_CLI="$(v1_container_cli)" || return 1
  COMPOSE_FILE="$V1_COMPOSE"
  export PGBACKREST_IMAGE PGBACKREST_RESTORE_USER IBEX_CONTAINER_CLI COMPOSE_FILE
}

v1_restore() {
  v1_pgbackrest_conf >/dev/null || return 1
  v1_restore_env || return 1
  bash "$ROOT_DIR/infra/scripts/platform/pgbackrest-restore.sh"
}

# v1_pitr_report_path resolves the report a PITR run must leave behind. It sits
# next to the drill's report directory but defaults to the per-user state dir,
# because a non-root operator cannot write /var/lib/ibex. IBEX_PITR_REPORT (or
# `make v1-pitr PITR_REPORT=...`) points it at an evidence directory instead.
v1_pitr_report_path() {
  if [[ -n "${IBEX_PITR_REPORT:-}" ]]; then
    printf '%s\n' "$IBEX_PITR_REPORT"
    return 0
  fi
  printf '%s/ibex/restore-drill/pitr-report.json\n' "${RESTORE_DRILL_REPORT_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}}"
}

# v1_pitr_blocked writes the honest artefact for a run that never reached the
# restore. A missing report is not a pass; a report that says "unavailable,
# blocked by X" is, and the writer refuses one without that reason.
v1_pitr_blocked() {
  local reason="$1" target="$2"
  echo "PITR unavailable: $reason" >&2
  PITR_REPORT="$(v1_pitr_report_path)" \
    PITR_STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    PITR_ENVIRONMENT_CLASS="${IBEX_DRILL_ENVIRONMENT_CLASS:-local-${IBEX_RUNTIME:-auto}-pitr}" \
    PITR_MECHANISM=unavailable \
    PITR_TARGET_TIMESTAMP="$target" \
    PITR_BLOCKED_BY="$reason" \
    bash "$ROOT_DIR/infra/scripts/platform/pitr_report.sh"
}

# v1_pitr_clear_previous_report moves a report left by an earlier run out of the
# way, so the only file at $report afterwards is the one this invocation wrote.
#
# The check it replaces compared the report's mtime against the run's start at
# whole-second precision. A retry that started in the same second as the previous
# run satisfied that check with the previous run's file and printed its path as
# though this run had written it. A timestamp cannot identify an invocation; the
# file's presence after this move can.
v1_pitr_clear_previous_report() {
  local report="$1" aside
  [[ -f "$report" ]] || return 0
  aside="$report.previous"
  if ! mv -f -- "$report" "$aside"; then
    echo "cannot move the previous report at $report aside, so this run's report could not be identified" >&2
    return 1
  fi
  echo "pitr report: moved the previous report to $aside" >&2
  return 0
}

# v1_pitr restores to a timestamp. The target is mandatory: without it the
# restore would recover to the end of WAL and could not be called PITR.
# IBEX_PITR_SCRATCH_VOLUME restores beside the live cluster instead of over it.
# Every outcome writes a report through the same writer the drill uses, so
# `make v1-pitr` cannot finish without an artefact that says what happened.
v1_pitr() {
  local target="${1:-}" scratch="${IBEX_PITR_SCRATCH_VOLUME:-}" report
  local status=0
  if [[ -z "$target" ]]; then
    echo "usage: make v1-pitr TARGET=2026-11-14T03:00:00Z" >&2
    echo "       make v1-pitr TARGET=... SCRATCH_VOLUME=<name> (restores beside the live cluster)" >&2
    return 2
  fi
  report="$(v1_pitr_report_path)"
  export IBEX_PITR_REPORT="$report"
  if ! v1_pitr_clear_previous_report "$report"; then
    echo "pitr report=NOT WRITTEN ($report)" >&2
    return 1
  fi
  if ! v1_pgbackrest_conf >/dev/null; then
    v1_pitr_blocked "the pgBackRest repository config is missing or refused (run make v1-secrets, or point PGBACKREST_CONF at a real file)" "$target"
    return 1
  fi
  if ! v1_restore_env; then
    v1_pitr_blocked "the container runtime or profile environment for the v1 profile could not be resolved" "$target"
    return 1
  fi
  PGBACKREST_RESTORE_TARGET="$target"
  PGBACKREST_RESTORE_SCRATCH_VOLUME="$scratch"
  PGBACKREST_RESTORE_REPORT="$report"
  export PGBACKREST_RESTORE_TARGET PGBACKREST_RESTORE_SCRATCH_VOLUME PGBACKREST_RESTORE_REPORT
  bash "$ROOT_DIR/infra/scripts/platform/pgbackrest-restore.sh" || status=$?
  # The path is printed only when this run actually wrote it. The previous
  # report was moved aside above, so a file at $report now belongs to this
  # invocation. A restore whose evidence could not be written has not produced a
  # report, and naming a file left by an earlier run would be worse than saying
  # it is missing.
  if [[ -f "$report" ]]; then
    echo "pitr report=$report"
  else
    echo "pitr report=NOT WRITTEN ($report)" >&2
    if (( status == 0 )); then
      status=1
    fi
  fi
  return "$status"
}

v1_up() {
  local do_build=1
  if [[ "${IBEX_V1_SKIP_BUILD:-0}" == 1 ]]; then
    do_build=0
  fi
  if [[ "${1:-}" == "--no-build" ]]; then
    do_build=0
    shift
  fi
  if (( do_build )); then
    compose_with_mode v1 build
  fi
  if (( do_build )); then
    compose_with_mode v1 up -d "$@"
    return
  fi
  compose_with_mode v1 up -d --no-build "$@"
}

v1_migrate() {
  local do_build=1
  if [[ "${IBEX_V1_SKIP_BUILD:-0}" == 1 ]]; then
    do_build=0
  fi
  if [[ "${1:-}" == "--no-build" ]]; then
    do_build=0
    shift
  fi
  if (( do_build )); then
    compose_with_mode v1 build migrate
  fi
  compose_with_mode v1 run --rm migrate "$@"
}

v1_provision() {
  local do_build=1
  if [[ "${IBEX_V1_SKIP_BUILD:-0}" == 1 ]]; then
    do_build=0
  fi
  if [[ "${1:-}" == "--no-build" ]]; then
    do_build=0
    shift
  fi
  if (( do_build )); then
    # Same Dockerfile as migrate: build both so `run` never hits a missing image.
    compose_with_mode v1 build migrate provision
  fi
  # `run` honours depends_on, so a cold profile runs migrate first and the repair
  # path works without a prior `up`.
  compose_with_mode v1 run --rm provision "$@"
}

# v1_exec runs a command inside a running profile service, with stdin attached
# and TTY disabled. It is a thin pass-through to `compose ... exec -T` so the
# journey orchestration reuses this file's runtime selection, project name,
# environment file and bootstrap-directory guard instead of re-implementing
# them. The `-T` is added here, so callers must not pass it. This is NOT a
# read-only helper: it executes the caller's argv in the container.
v1_exec() {
  compose_with_mode v1 exec -T "$@"
}

# v1_run runs a one-off service container. It is a thin pass-through to
# `compose ... run`; callers choose `--rm`, `--no-deps` and the service name.
# This is NOT a read-only helper: it executes the caller's argv.
v1_run() {
  compose_with_mode v1 run "$@"
}

# v1_compose_yaml_python prints an absolute interpreter that can import PyYAML
# for the Compose config fallback. Standalone podman-compose has no
# `config --format json` in any release (checked v1.0.6 through v1.6.0) and
# prints YAML instead; podman-compose itself imports PyYAML, so this uses the
# interpreter behind its shebang when the script is Python. Every answer is an
# absolute path so the caller never depends on a relative PATH entry.
v1_compose_yaml_python() {
  local bin first interp resolved
  local -a parts
  resolve_abs() {
    local candidate="$1" found
    [[ -n "$candidate" ]] || return 1
    if [[ "$candidate" != /* ]]; then
      found="$(command -v "$candidate" 2>/dev/null || true)"
      [[ -n "$found" ]] || return 1
      candidate="$found"
    fi
    [[ "$candidate" == /* ]] || return 1
    printf '%s\n' "$candidate"
  }
  bin="$(command -v podman-compose 2>/dev/null || true)"
  if [[ -n "$bin" && -r "$bin" ]]; then
    IFS= read -r first <"$bin" || true
    if [[ "$first" == '#!'*python* ]]; then
      interp="${first#\#\!}"
      interp="${interp# }"
      IFS=' ' read -r -a parts <<<"$interp"
      if [[ "${parts[0]:-}" == */env && ${#parts[@]} -ge 2 ]]; then
        interp="${parts[1]}"
      else
        interp="${parts[0]}"
      fi
      resolved="$(resolve_abs "$interp")" || resolved=""
      if [[ -n "$resolved" && -x "$resolved" ]] && "$resolved" -c 'import yaml' >/dev/null 2>&1; then
        printf '%s\n' "$resolved"
        return 0
      fi
    fi
  fi
  resolved="$(resolve_abs python3)" || resolved=""
  if [[ -n "$resolved" && -x "$resolved" ]] && "$resolved" -c 'import yaml' >/dev/null 2>&1; then
    printf '%s\n' "$resolved"
    return 0
  fi
  echo 'cannot convert podman-compose YAML to JSON: no absolute interpreter with PyYAML was found (podman-compose already depends on PyYAML; run dev-tool with the interpreter that provides it)' >&2
  return 1
}

v1_yaml_to_json() {
  local py
  py="$(v1_compose_yaml_python)" || return 1
  "$py" -c 'import json, sys, yaml; json.dump(yaml.safe_load(sys.stdin), sys.stdout, sort_keys=True)'
}

# v1_is_json accepts stdin only when it is a JSON document. `config --format
# json` is not universal: a provider that ignores the flag and prints YAML must
# fall through to the YAML conversion instead of being parsed as JSON.
v1_is_json() {
  python3 -c 'import json, sys; json.load(sys.stdin)' 2>/dev/null
}

# v1_compose_config_json renders the selected provider's effective config as
# JSON on stdout. Docker Compose and podman's Docker-Compose provider support
# `config --format json`; standalone podman-compose prints YAML, which is
# converted with the PyYAML it already requires. Provider capability, not the
# runtime name, decides: `podman compose` may itself delegate to either provider.
v1_compose_config_json() {
  local cfg
  if cfg="$(compose_with_mode v1 config --format json 2>/dev/null)" && [[ -n "$cfg" ]] \
    && printf '%s' "$cfg" | v1_is_json; then
    printf '%s' "$cfg"
    return 0
  fi
  cfg="$(compose_with_mode v1 config 2>/dev/null)" || return 1
  printf '%s' "$cfg" | v1_yaml_to_json
}

# v1_compose_rootful_transport succeeds when the selected compose provider runs
# through a rootful `sudo -n podman` boundary. The operator's process environment
# does not cross that boundary; only rendered/--env-file values do.
v1_compose_rootful_transport() {
  local -a engine_words=()
  case "$(runtime)" in
    podman | podman-compose)
      read -r -a engine_words <<<"$(podman_engine)"
      (( ${#engine_words[@]} > 1 ))
      ;;
    *) return 1 ;;
  esac
}

# v1_image_plan prints one line per compose service:
#   service<TAB>image-reference<TAB>1-if-the-service-defines-a-build
# It renders the config inside this process and emits only those three fields,
# so no environment value or secret is ever printed. Callers that need to know
# which project-prefixed images must exist use this instead of `v1 config`.
#
# Docker Compose names a build-only service's image <project>-<service>;
# standalone podman-compose uses its own separator (default '_', overridden by
# x-podman.name_separator_compat). The JSON fallback succeeds only for a
# Docker-Compose provider, so it also selects the naming convention. For
# standalone podman-compose the provider sees one merged env-file layer built in
# argument order (profile, optional default interpolation file, extra file;
# later wins), matching the merged temp file compose() passes. Docker and the
# podman compose provider still read only the last env file the invocation
# passes. The merged/last file's PODMAN_* keys overlay the rootless process
# environment, while a rootful sudo transport drops the operator env.
v1_image_plan() {
  local cfg native=1 rootful=0 rootful_arg env_file merge_files=0
  local -a env_files=() plan_args=()
  if ! cfg="$(compose_with_mode v1 config --format json 2>/dev/null)" || [[ -z "$cfg" ]] \
    || ! printf '%s' "$cfg" | v1_is_json; then
    native=0
    cfg="$(compose_with_mode v1 config 2>/dev/null)" || return 1
    cfg="$(printf '%s' "$cfg" | v1_yaml_to_json)" || return 1
  fi
  if v1_compose_rootful_transport; then
    rootful=1
  fi
  rootful_arg="$rootful"
  if [[ "$(runtime)" == "podman-compose" ]]; then
    merge_files=1
  fi
  # Read only the two naming variables, never print any value; the planner
  # receives the effective mapping instead of the full operator environment.
  for env_file in "$V1_ENV" "${V1_BOOTSTRAP_DEFAULT_ENV_FILE:-}" "${IBEX_COMPOSE_EXTRA_ENV_FILE:-}"; do
    [[ -n "$env_file" && -f "$env_file" ]] || continue
    env_files+=("$env_file")
  done
  plan_args=("$native" "$ROOT_DIR/infra/scripts/lib/compose_image_plan.py" "$rootful_arg")
  if (( merge_files )); then
    plan_args+=("${env_files[@]}")
  elif (( ${#env_files[@]} > 0 )); then
    plan_args+=("${env_files[${#env_files[@]} - 1]}")
  fi
  printf '%s' "$cfg" | python3 -c '
import json
import os
import sys

doc = json.load(sys.stdin)
native = sys.argv[1] == "1"
rootful = sys.argv[3] == "1"
project = os.environ.get("COMPOSE_PROJECT_NAME") or doc.get("name") or ""
sys.path.insert(0, os.path.dirname(sys.argv[2]))
from compose_image_plan import PROVIDER_ENV_KEYS, plan, provider_environ
from dotenv import read_values

file_lookup_env = {} if rootful else os.environ
file_layers = []
if len(sys.argv) > 4:
    lines = []
    for path in sys.argv[4:]:
        with open(path, encoding="utf-8") as handle:
            lines.extend(handle)
    file_layers.append(read_values(lines, environ=file_lookup_env))
process_env = {} if rootful else {
    key: os.environ[key] for key in PROVIDER_ENV_KEYS if key in os.environ
}
effective = provider_environ(file_layers, process_env, rootful)
for row in plan(doc, project, native, effective):
    name = row["name"]
    image = row["image"]
    build = 1 if row["build"] else 0
    print(f"{name}\t{image}\t{build}")
' "${plan_args[@]}"
}

# v1_network_plan prints the compose network key and its effective name:
#   key<TAB>name
# It renders the config inside this process and prints no environment or secret
# values. The journey uses it to name the profile's fixed network for the
# isolation guard.
v1_network_plan() {
  local cfg
  cfg="$(v1_compose_config_json)" || return 1
  printf '%s' "$cfg" | python3 -c '
import json
import sys

doc = json.load(sys.stdin)
for key, net in sorted(doc.get("networks", {}).items()):
    name = (net or {}).get("name") or key
    print(f"{key}\t{name}")
'
}

# v1_bootstrap_binds prints every bind mount whose target is /run/ibex:
#   target<TAB>source
# The journey asserts that the source is its own exported directory and never
# the profile bootstrap/ directory. Docker renders volumes as objects; standalone
# podman-compose keeps the short "source:target[:opts]" form, so both are read.
v1_bootstrap_binds() {
  local cfg
  cfg="$(v1_compose_config_json)" || return 1
  printf '%s' "$cfg" | python3 -c '
import json
import sys

doc = json.load(sys.stdin)
for name, svc in sorted((doc.get("services") or {}).items()):
    for mount in svc.get("volumes") or []:
        source = target = None
        if isinstance(mount, str):
            parts = mount.split(":")
            if len(parts) < 2:
                continue
            source, target = parts[0], parts[1]
        elif isinstance(mount, dict):
            source, target = mount.get("source"), mount.get("target")
        if target == "/run/ibex":
            print(f"{target}\t{source}")
'
}

# v1_ids prints the bootstrap organization and agent ids as one JSON object:
# {"org_id":"...","agent_id":"..."}. It reuses the smoke's resolvers so the
# slug lookup, the IBEX_V1_ORG_ID override and the tenant scoping stay in one
# place, and emits one document instead of a positional pair callers would have
# to keep in order.
v1_ids() {
  local org agent
  org="$(v1_smoke_org_id)" || return $?
  if ! v1_is_uuid "$org"; then
    echo "cannot resolve the bootstrap org id (got '${org:-<empty>}'); run make v1-ps and make v1-logs" >&2
    return 1
  fi
  agent="$(v1_smoke_agent_id "$org")" || return $?
  if ! v1_is_uuid "$agent"; then
    echo "cannot resolve the bootstrap agent id (got '${agent:-<empty>}'); run make v1-ps and make v1-logs" >&2
    return 1
  fi
  printf '{"org_id":"%s","agent_id":"%s"}\n' "$org" "$agent"
}

# v1_read_pat prints only the one-time bootstrap PAT on stdout, with no banner
# or other text. The banner belongs to v1_bootstrap_pat; a caller that needs the
# value (the journey hands it to a container on stdin) must be able to capture
# exactly the credential. Absence (3) and a non-0600 mode (1) are preserved.
v1_read_pat() {
  # CLI contract: `v1 read-pat [NAME]` reads a named credential from the
  # approved bootstrap directory. The directory is never a CLI argument, so a
  # caller cannot point the reader at another tree.
  v1_bootstrap_pat_read "" "${1:-bootstrap.pat}"
}

v1_down() {
  # A stop may not refuse: the override is passed through unvalidated so this
  # targets exactly the project it started. The relaxed mode is selected here, in
  # code, and cannot be reached from the environment.
  compose_with_mode v1 --relaxed-bootstrap down "$@" || {
    echo 'v1 down reported a runtime cleanup error; retrying' >&2
    compose_with_mode v1 --relaxed-bootstrap down "$@"
  }
}

v1_env_value() {
  local key="$1"
  python3 "$ROOT_DIR/infra/scripts/lib/dotenv.py" "$key" <"$V1_ENV"
}

v1_url() {
  local port="${IBEX_EDGE_PORT:-}" ca
  if [[ -z "$port" ]]; then
    port="$(v1_env_value IBEX_EDGE_PORT)"
  fi
  port="${port:-443}"
  ca="$ROOT_DIR/infra/compose/v1-single-node/secrets/ca.crt"
  for _ in $(seq 1 30); do
    if curl -fsS --cacert "$ca" "https://localhost:${port}/_edge/health" >/dev/null 2>&1; then
      printf 'v1-single-node is up: https://localhost:%s\n' "$port"
      printf '%s\n' 'bootstrap PAT (first install only): make v1-bootstrap-pat'
      return 0
    fi
    sleep 2
  done
  echo 'v1-single-node edge did not answer over the profile CA; run: make v1-logs' >&2
  return 1
}

version_ok() {
  local label="$1" actual="$2" expected="$3"
  if [[ "$actual" == "$expected" || "$actual" == "$expected".* || "$actual" == "$expected"-* ]]; then
    printf 'PASS  %-20s %s\n' "$label" "$actual"; return 0
  fi
  printf 'FAIL  %-20s found=%s expected=%s\n' "$label" "$actual" "$expected"
  return 1
}

check_tools() {
  local failures=0 actual
  actual="$(go version 2>/dev/null | sed -n 's/.*go\([0-9.]*\).*/\1/p')"; version_ok GO_VERSION "$actual" "$GO_VERSION" || failures=$((failures+1))
  actual="$(node --version 2>/dev/null | sed 's/^v//' | cut -d. -f1)"; version_ok NODE_MAJOR "$actual" "$NODE_MAJOR" || failures=$((failures+1))
  actual="$(pnpm --version 2>/dev/null || true)"; version_ok PNPM_VERSION "$actual" "$PNPM_VERSION" || failures=$((failures+1))
  actual="$(python3 --version 2>/dev/null | awk '{print $2}' | cut -d. -f1-2)"; version_ok PYTHON_VERSION "$actual" "$PYTHON_VERSION" || failures=$((failures+1))
  actual="$(uv --version 2>/dev/null | awk '{print $2}' || true)"; version_ok UV_VERSION "$actual" "$UV_VERSION" || failures=$((failures+1))
  actual="$(buf --version 2>/dev/null || true)"; version_ok BUF_VERSION "$actual" "$BUF_VERSION" || failures=$((failures+1))
  actual="$(gitleaks version 2>/dev/null | head -1 | tr -d '[:space:]')"; version_ok GITLEAKS_VERSION "$actual" "$GITLEAKS_VERSION" || failures=$((failures+1))
  actual="$(golangci-lint version 2>/dev/null | sed -n 's/.*version \([^ ]*\).*/\1/p' | head -1)"; version_ok GOLANGCI_LINT_VERSION "$actual" "$GOLANGCI_LINT_VERSION" || failures=$((failures+1))
  actual="$(gotestsum --version 2>/dev/null | sed -n 's/.*v\([0-9.]*\).*/\1/p')"; version_ok GOTESTSUM_VERSION "$actual" "$GOTESTSUM_VERSION" || failures=$((failures+1))
  if [[ "${IBEX_TEST_MODE:-0}" != 1 ]]; then
    if runtime >/dev/null 2>&1; then
      printf 'PASS  %-20s %s\n' CONTAINER_RUNTIME "$(runtime)"
    else
      echo 'FAIL  CONTAINER_RUNTIME no supported runtime'
      failures=$((failures+1))
    fi
  fi
  if (( failures )); then
    cat >&2 <<'EOF'
check-tools: one or more tools do not match infra/tool-versions.conf.
Remediation: follow the OS-specific installation recipes in engineering/TOOLCHAIN.md,
then rerun `make check-tools`. Do not silently upgrade lockfiles or go.mod.
EOF
    return 1
  fi
  echo 'check-tools: all required tools match the manifest'
}

unset_external_otel() {
  [[ "${IBEX_ALLOW_EXTERNAL_OTEL:-0}" == 1 ]] && return 0
  while IFS='=' read -r name _; do
    case "$name" in
      OTEL_*) unset "$name" ;;
      *) : ;;
    esac
  done < <(env)
}

# reproducibility_python prints the interpreter the reproducibility check runs on:
# the shared venv when it already imports jsonschema, otherwise a fresh one built
# from .github/requirements/jsonschema.txt with --require-hashes. Progress goes to
# stderr so the caller can use the stdout as a path.
reproducibility_python() {
  local python="$REPRO_VENV/bin/python"
  if [[ -x "$python" ]] && "$python" -c 'import jsonschema' >/dev/null 2>&1; then
    printf '%s\n' "$python"
    return 0
  fi
  require_tool python3 'python3 is required to provision the reproducibility venv'
  rm -rf "$REPRO_VENV"
  python3 -m venv "$REPRO_VENV" >&2
  "$REPRO_VENV/bin/python" -m pip install --quiet --disable-pip-version-check \
    --require-hashes --only-binary :all: -r "$REPRO_REQUIREMENTS" >&2
  printf '%s\n' "$python"
}

reproducibility_check() {
  local python
  python="$(reproducibility_python)"
  cd "$ROOT_DIR"
  "$python" benchmarks/scripts/check_reproducibility.py
}

case "${1:-help}" in
  help)
    printf '%s\n' 'IBEX Harness commands:' \
      '  setup                  Provision dependencies, stacks, migrations, and readiness' \
      '  check-tools            Verify installed versions against infra/tool-versions.conf' \
      '  env-doctor             Diagnose runtime, network, ports, DNS, and OTEL variables' \
      '  stack-init [dev|test]  Wait for a stack and create required object-store buckets' \
      '  readiness              Run stack-init readiness probes' \
      '  lint-docs              Run markdownlint' '  security-scan          Run gitleaks locally' \
      '  repo-guards            Run repository layout and hygiene guards (incl. alert routing, schema doc, contract registry, deprecations, SLO rules, status vocabulary, OSV waiver floors and waiver record, reproducibility, benchmark provenance audit)' '  proto-lint              Run Buf lint' \
      '  reproducibility-check  Fail when a published benchmark artifact cannot support its claim' \
      '                         Runs on .cache/reproducibility-venv, provisioned once from' \
      '                         .github/requirements/jsonschema.txt with pip --require-hashes' \
      '  slo-rules-check        Parse the Prometheus rules, check SLO alert severity/runbook coverage, and evaluate the synthetic burn' \
      '  proto-breaking         Run Buf breaking checks' '  api-breaking [base]     Diff the OpenAPI snapshot against a git baseline (default origin/main; a tag selects release mode)' \
      '  proto-gen               Generate protobuf stubs' \
      '  proto-test              Run protobuf contract tests' '  test-integration         Run Go integration tests' \
      '  test-integration-auth   Run AuthService-backed proxy integration tests' \
      '  compose-dev-up/down/reset/logs/ps  Manage development stack' \
      '  compose-test-up/down   Manage test stack' '  observability-up/down/smoke  Manage observability' '  alert-delivery-test   Prove alerts reach a real webhook receiver' \
      '  v1-secrets             Generate the v1-single-node .env and file secrets' \
      '  v1-up/down/migrate/provision/logs/ps  Manage the v1-single-node profile (use --no-build for rollback image reuse)' \
      '  v1 exec/run            Pass arbitrary argv to compose exec -T / compose run (not read-only)' \
      '  v1 ids/read-pat [NAME] Print the bootstrap org+agent ids (JSON) / a PAT file (default bootstrap.pat) from the bootstrap dir' \
      '  v1 bootstrap-dir       Print the resolved bootstrap bind directory (IBEX_V1_BOOTSTRAP_DIR; read-only; creates nothing)' \
      '  v1 bootstrap-dir-create  Create or tighten the resolved bootstrap bind directory at 0700 (an operator override refuses a missing parent; the profile default is created)' \
      '  v1 bootstrap-binds     Print the rendered /run/ibex bind target+source from the compose config' \
      '  v1-journey             Run the integrated write->search->chat->console journey (isolated project ibex-b2-journey)' \
      '  v1-smoke               Prove the profile with an authenticated edge request (O06)' \
      '  v1 bootstrap-bind-source  Print only the bind source Compose renders for the bootstrap mount' \
      '  v1 memory-http         Run the tracked C2B probe memory client inside the memory container (stdin JSON in, stdout JSON out)' \
      '  v1-backup/v1-restore/v1-pitr  pgBackRest backup/restore wrappers (W4.6; PITR needs script support)' \
      '  db-migrate/down/version/seed  Manage Postgres migrations' \
      '  clickhouse-migrate/down/version  Manage ClickHouse migrations' \
      '  test-embedder/test-memory/test-memory-integration/test-worker/test-worker-integration/test-mcp-memory' \
      '  test-clickhouse-migrate/test-clickhouse-migrate-integration' \
      '  dev-smoke/dev-smoke-live/e2e-wave2b-token-fks/verify-phase15/verify-phase25/e2e-phase25/e2e-smoke-p3-memory/mcp-conformance' ;;
  setup) bash "$ROOT_DIR/infra/scripts/setup.sh" "${2:-}" ;;
  check-tools) check_tools ;;
  env-doctor) bash "$ROOT_DIR/infra/scripts/env-doctor.sh" ;;
  stack-init|readiness) bash "$ROOT_DIR/infra/scripts/stack-init.sh" "${2:-dev}" ;;
  lint-docs)
    cd "$ROOT_DIR"
    markdownlint="$ROOT_DIR/.github/markdownlint/node_modules/.bin/markdownlint-cli2"
    if [[ ! -x "$markdownlint" ]]; then
      echo 'markdownlint-cli2 is not installed; run npm ci --prefix .github/markdownlint --ignore-scripts' >&2
      exit 1
    fi
    "$markdownlint" "**/*.md" "#node_modules"
    ;;
  security-scan) cd "$ROOT_DIR"; require_tool gitleaks 'gitleaks is required for security-scan'; gitleaks detect --source . --config .gitleaks.toml --redact --verbose ;;
  # The contract registry and deprecation record guards are the same two steps repo-guards
  # runs in CI. They are stdlib-only and path-independent, so a local edit to a record is
  # checked here instead of only in the python-gated unit suite.
  # osv-scanner's IgnoredVulns is advisory-scoped, so the Nuxt waivers would also
  # suppress the 3.x range. The floor guard and its self-test run with the other
  # static guards: the guard is only worth having if it is proven to bite.
  repo-guards) cd "$ROOT_DIR"; bash .github/scripts/check-repo-layout.sh; bash .github/scripts/check-landing-assets.sh; bash .github/scripts/validate-action-pins.sh; python3 infra/scripts/check-alert-routing.py; python3 infra/scripts/check-schema-doc.py; python3 services/api/scripts/check_contract_registry.py; python3 services/api/scripts/check_deprecations.py; python3 infra/scripts/check-dependency-pins.py; python3 infra/scripts/test_check_dependency_pins.py; python3 infra/scripts/check-go-toolchain-pin.py; python3 infra/scripts/test_check_go_toolchain_pin.py; bash infra/scripts/slo-rules-check.sh; V1_PY="$(v1_yaml_python)" || { echo 'v1 guard: PyYAML is required; install it for python3 or allow one network install' >&2; exit 1; }; "$V1_PY" .github/scripts/test-security-path-filter.py; PATH="$(dirname "$V1_PY"):$PATH" IBEX_TEST_REQUIRE_YAML=1 bash infra/scripts/test-v1-backup-credentials.sh; bash infra/scripts/test-v1-redis-rotation.sh; bash infra/scripts/test-journey-lock.sh; bash infra/scripts/test-journey-wiring.sh; bash infra/scripts/test-journey-preflight.sh; python3 -m unittest discover -s infra/tests/journey_rules -t infra/tests/journey_rules -q; python3 -m unittest discover -s infra/tests/compose_image_plan -t infra/tests/compose_image_plan -q; bash infra/scripts/test-db-seed-refusals.sh; python3 infra/scripts/check-tenant-pin.py; python3 infra/scripts/check-compose-capability-dsns.py; python3 infra/scripts/test_check_compose_capability_dsns.py; python3 infra/scripts/check-status-vocabulary.py; python3 infra/scripts/test_check_status_vocabulary.py; python3 infra/scripts/check-osv-waiver-floor.py; python3 infra/scripts/test_check_osv_waiver_floor.py; python3 infra/scripts/check-osv-waivers.py; python3 infra/scripts/test_check_osv_waivers.py; python3 infra/scripts/test_redact_container_logs.py; python3 infra/scripts/test_check_tenant_pin.py; bash infra/scripts/test-w85-tenancy-profile.sh; python3 benchmarks/scripts/audit_benchmark_provenance.py --check; PYTHONPATH=benchmarks/scripts python3 -m unittest benchmarks/scripts/test_audit_benchmark_provenance.py; reproducibility_check ;;
  reproducibility-check) reproducibility_check ;;
  slo-rules-check) cd "$ROOT_DIR"; bash infra/scripts/slo-rules-check.sh ;;
  proto-lint) require_tool buf 'buf is required'; cd "$PROTO_DIR"; buf lint ;;
  proto-breaking) require_tool buf 'buf is required'; cd "$PROTO_DIR"; buf breaking --against "$PROTO_BREAKING_AGAINST" ;;
  api-breaking) bash "$ROOT_DIR/infra/scripts/api-breaking.sh" "${2:-}" ;;
  proto-gen) require_tool buf 'buf is required'; cd "$PROTO_DIR"; buf generate ;;
  proto-test) cd "$ROOT_DIR"; go test ./packages/proto/... ;;
  proto-test-integration) cd "$PROTO_DIR"; buf generate; cd "$ROOT_DIR"; go test -tags=integration ./packages/proto/... ;;
  test-integration) cd "$ROOT_DIR"; unset_external_otel; export REDIS_URL="${REDIS_URL:-redis://127.0.0.1:6380/14}"; export POSTGRES_TEST_DSN="${POSTGRES_TEST_DSN:-postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable}"; export CLICKHOUSE_TEST_DSN="${CLICKHOUSE_TEST_DSN:-clickhouse://default:ibextest@127.0.0.1:8124/ibex}"; export CLICKHOUSE_TEST_NATIVE_DSN="${CLICKHOUSE_TEST_NATIVE_DSN:-clickhouse://default:ibextest@127.0.0.1:9000?database=ibex}"; export CLICKHOUSE_MIGRATE_DSN="${CLICKHOUSE_MIGRATE_DSN:-${CLICKHOUSE_TEST_NATIVE_DSN}}"; export CLICKHOUSE_HTTP_PORT="${CLICKHOUSE_HTTP_PORT:-8124}"; export CLICKHOUSE_DB="${CLICKHOUSE_DB:-ibex}"; export CLICKHOUSE_USER="${CLICKHOUSE_USER:-default}"; export CLICKHOUSE_PASSWORD="${CLICKHOUSE_PASSWORD:-ibextest}"; export IBEX_AUTH_VALIDATE_TIMEOUT="${IBEX_AUTH_VALIDATE_TIMEOUT:-2s}"; export IBEX_TEST_FAST_ARGON2="${IBEX_TEST_FAST_ARGON2:-1}"; bash "$CH_MIGRATE" up; go test -tags=integration -race -timeout=300s -p "${GO_TEST_P:-1}" -parallel "${GO_TEST_PARALLEL:-1}" ./... ;;
  test-integration-auth) cd "$ROOT_DIR"; unset_external_otel; export REDIS_URL="${REDIS_URL:-redis://127.0.0.1:6380/14}"; export POSTGRES_TEST_DSN="${POSTGRES_TEST_DSN:-postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable}"; export IBEX_AUTH_VALIDATE_TIMEOUT="${IBEX_AUTH_VALIDATE_TIMEOUT:-2s}"; export IBEX_TEST_FAST_ARGON2="${IBEX_TEST_FAST_ARGON2:-1}"; go test -tags=integration -race -timeout=120s -p 1 -parallel "${GO_TEST_PARALLEL:-1}" ./services/auth/... ./services/proxy/... ;;
  compose-dev-up) compose_with_mode dev up -d ;;
  compose-dev-down) compose_with_mode dev down ;;
  compose-dev-reset) compose_with_mode dev down -v; compose_with_mode dev up -d ;;
  compose-dev-logs) compose_with_mode dev logs -f ;;
  compose-dev-ps) compose_with_mode dev ps ;;
  compose-test-up) compose_with_mode test up -d; echo 'compose-test Redis: REDIS_URL=redis://127.0.0.1:6380/14' ;;
  compose-test-down) compose_with_mode test down ;;
  observability-up) compose_with_mode observability up -d ;;
  observability-down) compose_with_mode observability down ;;
  observability-smoke) bash "$ROOT_DIR/infra/scripts/observability-smoke.sh" ;;
  alert-delivery-test) bash "$ROOT_DIR/infra/scripts/alert-delivery-test.sh" ;;
  db-migrate) bash "$DB_MIGRATE" up ;;
  db-migrate-down) bash "$DB_MIGRATE" down ;;
  db-version) bash "$DB_MIGRATE" version ;;
  db-seed) bash "$ROOT_DIR/infra/scripts/db-seed.sh" ;;
  db-repair-token-fks) bash "$ROOT_DIR/infra/scripts/db-repair-token-fks.sh" ;;
  clickhouse-migrate) bash "$CH_MIGRATE" up ;;
  clickhouse-migrate-down) bash "$CH_MIGRATE" down ;;
  clickhouse-version) bash "$CH_MIGRATE" version ;;
  test-clickhouse-migrate) bash "$ROOT_DIR/infra/scripts/clickhouse-migrate-test-ci.sh" ;;
  test-clickhouse-migrate-integration) unset_external_otel; bash "$ROOT_DIR/infra/scripts/clickhouse-migrate-test-integration-ci.sh" ;;
  test-embedder) unset_external_otel; bash "$ROOT_DIR/infra/scripts/embedder-test-ci.sh" ;;
  test-memory) unset_external_otel; bash "$ROOT_DIR/infra/scripts/memory-test-ci.sh" ;;
  test-memory-integration) unset_external_otel; bash "$ROOT_DIR/infra/scripts/memory-integration-test-ci.sh" ;;
  test-worker) unset_external_otel; bash "$ROOT_DIR/infra/scripts/worker-test-ci.sh" ;;
  test-worker-integration) unset_external_otel; bash "$ROOT_DIR/infra/scripts/worker-integration-test-ci.sh" ;;
  dev-smoke) bash "$ROOT_DIR/infra/scripts/smoke_local.sh" ;;
  dev-smoke-live) bash "$ROOT_DIR/infra/scripts/smoke_live_openrouter.sh" ;;
  e2e-wave2b-token-fks) bash "$ROOT_DIR/infra/scripts/e2e_compose_dev_wave2b.sh" ;;
  verify-phase15) bash "$ROOT_DIR/infra/scripts/verify_phase15.sh" ;;
  verify-phase25) bash "$ROOT_DIR/infra/scripts/verify_phase25.sh" ;;
  e2e-phase25) bash "$ROOT_DIR/infra/scripts/e2e_phase25.sh" ;;
  e2e-smoke-p3-memory) bash "$ROOT_DIR/infra/scripts/verify_phase3_memory_e2e.sh" ;;
  mcp-conformance) bash "$ROOT_DIR/infra/scripts/mcp-conformance.sh" ;;
  v1-up) shift; v1_up "$@" ;;
  v1-down) shift; v1_down "$@" ;;
  v1-migrate) shift; v1_migrate "$@" ;;
  v1-provision) shift; v1_provision "$@" ;;
  v1-logs) compose_with_mode v1 logs -f ;;
  v1-ps) compose_with_mode v1 ps ;;
  v1-secrets) bash "$ROOT_DIR/infra/scripts/gen-v1-secrets.sh" ;;
  v1)
    sub="${2:-}"
    if [[ -n "$sub" ]]; then shift 2; fi
    case "$sub" in
      build) compose_with_mode v1 build "$@" ;;
      up) v1_up "$@" ;;
      down) v1_down "$@" ;;
      stop)
        # Same rule as `down`: a stop must never be blocked by an override.
        compose_with_mode v1 --relaxed-bootstrap stop "$@"
        ;;
      wait) v1_wait_healthy ;;
      url) v1_url ;;
      secrets) bash "$ROOT_DIR/infra/scripts/gen-v1-secrets.sh" ;;
      bootstrap-pat) v1_bootstrap_pat ;;
      memory-http) v1_memory_http ;;
      bootstrap-dir) v1_bootstrap_dir_plan ;;
      bootstrap-dir-create) v1_bootstrap_dir ;;
      bootstrap-bind-source) v1_bootstrap_bind_source_command ;;
      # The store the profile runs in, resolved through the same path Compose
      # and the memory adapter use. IBEX_CONTAINER_CLI is a test-only override
      # for the platform scripts and does not select the profile engine here.
      engine) v1_container_cli ;;
      migrate) v1_migrate "$@" ;;
      provision) v1_provision "$@" ;;
      exec) v1_exec "$@" ;;
      run) v1_run "$@" ;;
      image-plan) v1_image_plan ;;
      network-plan) v1_network_plan ;;
      bootstrap-binds) v1_bootstrap_binds ;;
      ids) v1_ids ;;
      pg-env) v1_pg_env ;;
      pg-exec) v1_pg_exec "$@" ;;
      pg-exec-rows) v1_pg_exec_rows "$@" ;;
      read-pat) v1_read_pat "$@" ;;
      logs) compose_with_mode v1 logs -f "$@" ;;
      ps) compose_with_mode v1 ps "$@" ;;
      smoke) v1_smoke "$@" ;;
      smoke-selftest) v1_smoke_selftest ;;
      backup) v1_backup "${1:-full}" ;;
      backup-init) v1_backup_init "$@" ;;
      restore) v1_restore ;;
      pitr) v1_pitr "${1:-}" ;;
      *) echo "unknown v1 command: ${sub:-<missing>}" >&2; echo 'use: v1-up|v1-down|v1-migrate|v1-provision|v1-logs|v1-ps|v1-bootstrap-pat|v1-smoke|v1-backup|v1-backup-init|v1-restore|v1-pitr or v1 build|up|down|stop|wait|url|secrets|bootstrap-pat|bootstrap-dir|bootstrap-dir-create|bootstrap-bind-source|engine|memory-http|migrate|provision|logs|ps|pg-env|pg-exec|pg-exec-rows|smoke|smoke-selftest|backup|backup-init|restore|pitr' >&2; exit 2 ;;
    esac ;;
  *) echo "unknown command: $1" >&2; echo 'run: make help' >&2; exit 2 ;;
esac
