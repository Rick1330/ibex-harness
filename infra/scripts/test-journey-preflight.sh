#!/usr/bin/env bash
# test-journey-preflight.sh — behaviour tests for the C2b journey preflight.
#
# The journey already exposes V1_B2_JOURNEY_LIB_ONLY, so these cases run the
# real functions (not source-text assertions) with a fake engine, a fake
# dev-tool and a temporary state root. No stack, container or network is
# created.
#
# Findings covered:
#   #8  the org-B token is written to a private 0600 env file and removed;
#   #19 the bootstrap directory is materialised before the owner write;
#   #30 a foreign network / wrong postgres identity blocks before a one-shot;
#   #32 a project with only stopped containers is refused as not fresh.
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
JOURNEY="$ROOT_DIR/infra/scripts/v1-b2-journey.sh"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-journey-preflight.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

PASSED=0
FAILED=0
pass() { printf 'PASS  %s\n' "$1"; PASSED=$((PASSED + 1)); }
failing() { printf 'FAIL  %s\n' "$1" >&2; FAILED=$((FAILED + 1)); }

# A fake docker keeps `dev_tool v1 engine` from touching the host while the
# journey is sourced. The test replaces dev_tool with a function immediately
# afterwards, so no other provider call is possible.
mkdir -p "$WORK/bin" "$WORK/home" "$WORK/state" "$WORK/tmp"
cat >"$WORK/bin/docker" <<'SH'
#!/usr/bin/env bash
if [[ "${1:-}" == compose && "${2:-}" == version ]]; then
  echo 'Docker Compose version v2.0.0'
  exit 0
fi
echo 'fake docker: unavailable' >&2
exit 1
SH
chmod +x "$WORK/bin/docker"

export V1_B2_JOURNEY_LIB_ONLY=1
export IBEX_RUNTIME=docker
export IBEX_JOURNEY_PROJECT=test-project
export HOME="$WORK/home"
export XDG_STATE_HOME="$WORK/state"
export TMPDIR="$WORK/tmp"
export PATH="$WORK/bin:$PATH"

# shellcheck source=v1-b2-journey.sh
source "$JOURNEY"
set +e

# shellcheck disable=SC2034  # read by the sourced journey functions
STATE_FILE="$WORK/state.json"
# shellcheck disable=SC2034  # read by the sourced journey functions
LOG_FILE="$WORK/journey.log"
# shellcheck disable=SC2034  # read by the sourced journey functions
NETWORK_NAME="ibex-test-net"
printf '{}' >"$STATE_FILE"
CALL_LOG="$WORK/calls.log"
RUN_LOG="$WORK/runs.log"
: >"$CALL_LOG"
: >"$RUN_LOG"

# fake_engine answers the two direct engine reads the journey makes: the network
# attachment rows and one container inspect.
fake_engine() {
  case "${1:-}" in
    ps)
      if [[ "${FAKE_ENGINE_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      printf '%s\n' "${FAKE_NETWORK_ROWS:-}"
      ;;
    inspect) printf '%s\n' "${FAKE_INSPECT_IP:-internal=10.0.0.5}" ;;
    *) return 1 ;;
  esac
}
# shellcheck disable=SC2034  # read by the sourced journey functions
ENGINE=(fake_engine)

# dev_tool replaces the real pass-through. It records every call so the tests
# can prove which subcommand ran, and it never touches a provider.
dev_tool() {
  printf '%s\n' "$*" >>"$CALL_LOG"
  case "$*" in
    "v1 ps --all -q")
      if [[ "${FAKE_ALL_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      printf '%s\n' "${FAKE_ALL_IDS:-}"
      ;;
    "v1 ps -q") printf '%s\n' "${FAKE_RUNNING_IDS:-}" ;;
    "v1 ps -q postgres") printf '%s\n' "${FAKE_PG_CID:-cid-1}" ;;
    v1\ exec\ postgres\ sh\ -c*)
      if [[ "${FAKE_PG_RESOLVE_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      printf '%s\n' "${FAKE_PG_RESOLVED:-10.0.0.5}"
      ;;
    "v1 bootstrap-dir")
      if [[ ! -d "$(dirname "$JOURNEY_BOOTSTRAP_DIR")" ]]; then
        echo 'bootstrap-dir planned before the parent existed' >&2
        return 1
      fi
      printf '%s\n' "$JOURNEY_BOOTSTRAP_DIR"
      ;;
    "v1 bootstrap-dir-create")
      if [[ "${FAKE_CREATE_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      mkdir "$JOURNEY_BOOTSTRAP_DIR" || return 1
      chmod 0700 "$JOURNEY_BOOTSTRAP_DIR" || return 1
      printf '%s\n' "$JOURNEY_BOOTSTRAP_DIR"
      ;;
    *) printf 'unexpected dev_tool call: %s\n' "$*" >&2; return 99 ;;
  esac
}

run_v1() {
  printf 'run_v1 %s\n' "$*" >>"$RUN_LOG"
  return 0
}

# --- project handoff --------------------------------------------------------

if [[ "${COMPOSE_PROJECT_NAME:-}" == "$JOURNEY_PROJECT" ]]; then
  pass 'the journey exports its project as COMPOSE_PROJECT_NAME for dev-tool'
else
  failing "the journey exported COMPOSE_PROJECT_NAME='${COMPOSE_PROJECT_NAME:-}' for project '$JOURNEY_PROJECT'"
fi

# --- #32: stopped containers are not a fresh project ------------------------

FAKE_ALL_IDS="stopped-objectstore-1"
FAKE_RUNNING_IDS=""
: >"$CALL_LOG"
( journey_probe_ownership ) >/dev/null 2>"$WORK/err"
rc=$?
if (( rc != 0 )) && grep -q 'running or stopped' "$WORK/err" \
  && grep -qx 'v1 ps --all -q' "$CALL_LOG"; then
  pass '#32: a project with only stopped containers is refused, and the probe includes stopped containers'
else
  failing "#32: a stopped-only project was not refused correctly (rc=$rc): $(cat "$WORK/err")"
fi

FAKE_ALL_IDS=""
journey_probe_ownership
rc=$?
if (( rc == 0 )) && [[ "${PRE_EXISTING:-1}" == 0 ]]; then
  pass '#32: a project with no containers is still treated as fresh'
else
  failing "#32: a container-free project was not treated as fresh (rc=$rc, PRE_EXISTING=${PRE_EXISTING:-unset})"
fi

FAKE_ALL_FAIL=1
( journey_probe_ownership ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_ALL_FAIL=0
if (( rc != 0 )) && grep -q 'probe failed' "$WORK/err"; then
  pass '#32: a failed ownership probe blocks instead of reading as a fresh project'
else
  failing "#32: a failed ownership probe did not block (rc=$rc): $(cat "$WORK/err")"
fi

# --- #30: foreign network / identity is rejected before any one-shot --------

FAKE_NETWORK_ROWS="foreign-container|other-project"
FAKE_PG_CID="cid-1"
FAKE_INSPECT_IP="internal=10.0.0.5"
FAKE_PG_RESOLVED="10.0.0.5"
: >"$RUN_LOG"
( journey_one_shot run --rm migrate ) >/dev/null 2>"$WORK/err"
rc=$?
if (( rc != 0 )) && grep -q 'other-project' "$WORK/err" && [[ ! -s "$RUN_LOG" ]]; then
  pass '#30: a foreign project on the fixed network blocks before the migrate one-shot runs'
else
  failing "#30: the foreign-network case did not block before the one-shot (rc=$rc, runs=$(cat "$RUN_LOG")): $(cat "$WORK/err")"
fi

FAKE_NETWORK_ROWS="postgres-container|test-project"
: >"$RUN_LOG"
( journey_one_shot run --rm migrate ) >/dev/null 2>"$WORK/err"
rc=$?
if (( rc == 0 )) && grep -qx 'run_v1 run --rm migrate' "$RUN_LOG"; then
  pass '#30: the journey commands own network and own postgres identity runs the one-shot'
else
  failing "#30: the own-network case did not run the one-shot (rc=$rc): $(cat "$WORK/err")"
fi

FAKE_NETWORK_ROWS="postgres-container|test-project"
FAKE_PG_RESOLVED=$'10.0.0.5\n10.0.0.9'
: >"$RUN_LOG"
( journey_one_shot run --rm migrate ) >/dev/null 2>"$WORK/err"
rc=$?
if (( rc != 0 )) && grep -q 'mis-resolved hostname' "$WORK/err" && [[ ! -s "$RUN_LOG" ]]; then
  pass '#30: a postgres name that resolves to a second address blocks before the one-shot runs'
else
  failing "#30: the identity-mismatch case did not block before the one-shot (rc=$rc): $(cat "$WORK/err")"
fi

FAKE_NETWORK_ROWS=$'postgres-container|test-project\nrogue|test-project-2'
: >"$RUN_LOG"
( journey_one_shot run --rm migrate ) >/dev/null 2>"$WORK/err"
rc=$?
if (( rc != 0 )) && grep -q 'test-project-2' "$WORK/err" && [[ ! -s "$RUN_LOG" ]]; then
  pass '#30: a prefix-similar project is foreign, not this journey, and blocks'
else
  failing "#30: a prefix-similar project was accepted (rc=$rc): $(cat "$WORK/err")"
fi

FAKE_NETWORK_ROWS=$'postgres-container|test-project\nrogue|'
: >"$RUN_LOG"
( journey_one_shot run --rm migrate ) >/dev/null 2>"$WORK/err"
rc=$?
if (( rc != 0 )) && grep -q '<no-compose-project>' "$WORK/err" && [[ ! -s "$RUN_LOG" ]]; then
  pass '#30: an unlabelled container on the fixed network blocks before the one-shot runs'
else
  failing "#30: an unlabelled container was ignored (rc=$rc): $(cat "$WORK/err")"
fi

# A failing resolver under `set -e` must still print the db-identity failure and
# exit non-zero, rather than aborting silently before the message.
FAKE_PG_RESOLVE_FAIL=1
( set -e; journey_assert_postgres_identity "$NETWORK_NAME" ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_PG_RESOLVE_FAIL=0
if (( rc != 0 )) && grep -q 'could not resolve' "$WORK/err"; then
  pass '#30: a failed postgres resolver under set -e reports db-identity and exits non-zero'
else
  failing "#30: a failed postgres resolver exited without the db-identity message (rc=$rc): $(cat "$WORK/err")"
fi

FAKE_ENGINE_FAIL=1
: >"$RUN_LOG"
( journey_one_shot run --rm migrate ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_ENGINE_FAIL=0
if (( rc != 0 )) && grep -q 'inconclusive' "$WORK/err" && [[ ! -s "$RUN_LOG" ]]; then
  pass '#30: a failed network probe blocks instead of reading as no foreign project'
else
  failing "#30: a failed network probe did not block (rc=$rc): $(cat "$WORK/err")"
fi

# --- #19: the bootstrap leaf exists before the owner marker is written ------

rm -rf "$(dirname "$JOURNEY_BOOTSTRAP_DIR")"
: >"$CALL_LOG"
journey_bootstrap_parent
journey_bootstrap_plan
journey_bootstrap_own
rc=$?
plan_line="$(grep -n 'v1 bootstrap-dir$' "$CALL_LOG" | cut -d: -f1)"
create_line="$(grep -n 'v1 bootstrap-dir-create$' "$CALL_LOG" | cut -d: -f1)"
if (( rc == 0 )) && [[ -d "$JOURNEY_BOOTSTRAP_DIR" ]] \
  && [[ "$(stat -c %a -- "$(dirname "$JOURNEY_BOOTSTRAP_DIR")")" == "700" ]] \
  && [[ "$(stat -c %a -- "$JOURNEY_BOOTSTRAP_DIR")" == "700" ]] \
  && [[ -n "$plan_line" && -n "$create_line" && "$plan_line" -lt "$create_line" ]] \
  && [[ -f "$JOURNEY_BOOTSTRAP_DIR/owner" ]] \
  && [[ "$(cat "$JOURNEY_BOOTSTRAP_DIR/owner")" == "$JOURNEY_PROJECT" ]]; then
  pass '#19: the journey plans, then creates its own parent and leaf at 0700, then writes the owner marker'
else
  failing "#19: the leaf/owner was not materialised in order (rc=$rc, plan='${plan_line:-}', create='${create_line:-}', parent=$([[ -d "$(dirname "$JOURNEY_BOOTSTRAP_DIR")" ]] && stat -c %a -- "$(dirname "$JOURNEY_BOOTSTRAP_DIR")" || echo absent), dir=$([[ -d "$JOURNEY_BOOTSTRAP_DIR" ]] && echo present || echo absent))"
fi

rm -rf "$(dirname "$JOURNEY_BOOTSTRAP_DIR")"
FAKE_CREATE_FAIL=1
( journey_bootstrap_parent; journey_bootstrap_plan; journey_bootstrap_own ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_CREATE_FAIL=0
if (( rc != 0 )) && grep -q 'bootstrap-dir-create' "$WORK/err" \
  && [[ ! -e "$JOURNEY_BOOTSTRAP_DIR/owner" ]]; then
  pass '#19: a failed materialisation blocks and writes no owner marker'
else
  failing "#19: a failed materialisation did not block or wrote an owner marker (rc=$rc): $(cat "$WORK/err")"
fi

# --- #8: the token env file is private, complete and removable --------------

secret="$WORK/org-b-secret.env"
out="$(journey_secret_env_file "$secret" \
  IBEX_V1_BOOTSTRAP_DIR "$WORK/boot" \
  IBEX_MEMORY_API_TOKEN "secret-token-value")"
rc=$?
if (( rc == 0 )) && [[ -z "$out" ]] && [[ "$(stat -c %a -- "$secret")" == "600" ]] \
  && grep -qx 'IBEX_V1_BOOTSTRAP_DIR='"$WORK"'/boot' "$secret" \
  && grep -qx 'IBEX_MEMORY_API_TOKEN=secret-token-value' "$secret"; then
  pass '#8: the private env file is 0600, complete, and writes nothing to stdout'
else
  failing "#8: the private env file is wrong (rc=$rc, mode=$(stat -c %a -- "$secret" 2>/dev/null || echo missing))"
fi
# shellcheck disable=SC2034  # read by journey_discard_secrets
SECRET_ENV_FILE="$secret"
export IBEX_COMPOSE_EXTRA_ENV_FILE="$secret"
journey_discard_secrets
if [[ ! -e "$secret" ]] && [[ -z "${IBEX_COMPOSE_EXTRA_ENV_FILE:-}" ]]; then
  pass '#8: the token env file is removed and the extra-env variable is unset'
else
  failing '#8: the token env file or its variable survived cleanup'
fi

# --- #8: finish removes the token file on a failure exit --------------------

finish_secret="$WORK/finish-secret.env"
journey_secret_env_file "$finish_secret" IBEX_V1_BOOTSTRAP_DIR "$WORK/boot" \
  IBEX_MEMORY_API_TOKEN tok
( # shellcheck disable=SC2034  # read by finish
  SECRET_ENV_FILE="$finish_secret"
  STATE_FILE=""
  false
  finish ) >/dev/null 2>&1
rc=$?
if (( rc == 1 )) && [[ ! -e "$finish_secret" ]]; then
  pass '#8: finish removes the token env file on a failure exit'
else
  failing "#8: finish left the token env file behind (rc=$rc)"
fi

echo "journey preflight tests: $PASSED passed, $FAILED failed"
(( FAILED == 0 ))
