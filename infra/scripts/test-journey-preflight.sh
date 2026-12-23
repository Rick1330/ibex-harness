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
EMPTY_TEARDOWN_STATE='{"teardown":{},"chunks":[]}'
DOWN_CALL_REGEX='^down$'
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-journey-preflight.XXXXXX")"
export WORK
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
export CALL_LOG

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
    inspect)
      if [[ "${FAKE_SNAPSHOT_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      if [[ "${FAKE_INSPECT_EMPTY:-0}" == 1 ]]; then
        return 0
      fi
      if [[ -n "${FAKE_SNAPSHOT_ROWS:-}" ]]; then
        printf '%s\n' "$FAKE_SNAPSHOT_ROWS"
        return 0
      fi
      printf '%s\n' "${FAKE_INSPECT_IP:-internal=10.0.0.5}"
      ;;
    image)
      if [[ "${FAKE_IMAGE_INSPECT_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      printf '%s\n' "${FAKE_IMAGE_DETAIL:-}"
      ;;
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
    "v1 ps -q")
      if [[ "${FAKE_PS_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      printf '%s\n' "${FAKE_RUNNING_IDS:-}"
      ;;
    "v1 ps -q postgres") printf '%s\n' "${FAKE_PG_CID:-cid-1}" ;;
    v1\ exec\ tei\ curl*)
      if [[ "${FAKE_TEI_SLEEP:-0}" == 1 ]]; then
        sleep 30
        return 0
      fi
      return "${FAKE_TEI_STATUS:-0}"
      ;;
    v1\ exec\ postgres\ sh\ -c*)
      if [[ "${FAKE_PG_RESOLVE_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      printf '%s\n' "${FAKE_PG_RESOLVED:-10.0.0.5}"
      ;;
    v1\ exec\ redis\ sh\ -c*)
      return "${FAKE_REDIS_STATUS:-0}"
      ;;
    "v1 bootstrap-dir")
      if [[ ! -d "$(dirname "$JOURNEY_BOOTSTRAP_DIR")" ]]; then
        echo 'bootstrap-dir planned before the parent existed' >&2
        return 1
      fi
      printf '%s\n' "$JOURNEY_BOOTSTRAP_DIR"
      ;;
    "v1 down")
      printf 'down\n' >>"$WORK/down-calls.log"
      return "${FAKE_DOWN_STATUS:-0}"
      ;;
    "v1 bootstrap-dir-create")
      if [[ "${FAKE_CREATE_FAIL:-0}" == 1 ]]; then
        return 1
      fi
      mkdir -p -- "$JOURNEY_BOOTSTRAP_DIR" || return 1
      chmod 0700 -- "$JOURNEY_BOOTSTRAP_DIR" || return 1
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

# Fresh state: the parent does not exist yet and must be created at 0700 before
# the first dev-tool command that renders the Compose config (wired in
# test-journey-wiring.sh) can resolve the journey's private bind override.
rm -rf "$(dirname "$JOURNEY_BOOTSTRAP_DIR")"
journey_bootstrap_parent
if [[ -d "$(dirname "$JOURNEY_BOOTSTRAP_DIR")" ]] \
  && [[ "$(stat -c %a -- "$(dirname "$JOURNEY_BOOTSTRAP_DIR")")" == "700" ]]; then
  pass '#19: fresh state creates the journey bootstrap parent at 0700 before any config render'
else
  failing "#19: fresh state did not create the journey bootstrap parent at 0700"
fi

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

# --- PAT ownership guard: both credential files and the owner marker ---------

own_leaf_setup() {
  rm -rf "$(dirname "$JOURNEY_BOOTSTRAP_DIR")"
  mkdir -p "$(dirname "$JOURNEY_BOOTSTRAP_DIR")"
  chmod 0700 "$(dirname "$JOURNEY_BOOTSTRAP_DIR")"
  mkdir -p "$JOURNEY_BOOTSTRAP_DIR"
  chmod 0700 "$JOURNEY_BOOTSTRAP_DIR"
}

for cred in bootstrap.pat org-b.pat; do
  # Stale credential with no owner marker: refused, and no marker is written.
  own_leaf_setup
  printf 'stale-%s\n' "$cred" >"$JOURNEY_BOOTSTRAP_DIR/$cred"
  chmod 0600 "$JOURNEY_BOOTSTRAP_DIR/$cred"
  ( journey_bootstrap_own ) >/dev/null 2>"$WORK/err"
  rc=$?
  if (( rc != 0 )) && grep -q 'bootstrap-pat-owner' "$WORK/err" \
    && [[ ! -e "$JOURNEY_BOOTSTRAP_DIR/owner" ]] \
    && [[ "$(cat "$JOURNEY_BOOTSTRAP_DIR/$cred")" == "stale-$cred" ]]; then
    pass "PAT ownership: an unowned stale $cred is refused and writes no marker"
  else
    failing "PAT ownership: an unowned stale $cred was not refused cleanly (rc=$rc): $(cat "$WORK/err")"
  fi

  # Stale credential with a different owner marker: refused, file and marker untouched.
  own_leaf_setup
  printf 'other-project\n' >"$JOURNEY_BOOTSTRAP_DIR/owner"
  chmod 0600 "$JOURNEY_BOOTSTRAP_DIR/owner"
  printf 'stale-%s\n' "$cred" >"$JOURNEY_BOOTSTRAP_DIR/$cred"
  chmod 0600 "$JOURNEY_BOOTSTRAP_DIR/$cred"
  ( journey_bootstrap_own ) >/dev/null 2>"$WORK/err"
  rc=$?
  if (( rc != 0 )) && grep -q 'bootstrap-pat-owner' "$WORK/err" \
    && [[ "$(cat "$JOURNEY_BOOTSTRAP_DIR/owner")" == "other-project" ]] \
    && [[ "$(cat "$JOURNEY_BOOTSTRAP_DIR/$cred")" == "stale-$cred" ]]; then
    pass "PAT ownership: a differently-owned stale $cred is refused and leaves file and marker unchanged"
  else
    failing "PAT ownership: a differently-owned stale $cred was not refused cleanly (rc=$rc): $(cat "$WORK/err")"
  fi

  # Matching owner marker: succeeds and leaves the existing credential intact.
  own_leaf_setup
  printf '%s\n' "$JOURNEY_PROJECT" >"$JOURNEY_BOOTSTRAP_DIR/owner"
  chmod 0600 "$JOURNEY_BOOTSTRAP_DIR/owner"
  printf 'stale-%s\n' "$cred" >"$JOURNEY_BOOTSTRAP_DIR/$cred"
  chmod 0600 "$JOURNEY_BOOTSTRAP_DIR/$cred"
  ( journey_bootstrap_own ) >/dev/null 2>"$WORK/err"
  rc=$?
  if (( rc == 0 )) && [[ "$(cat "$JOURNEY_BOOTSTRAP_DIR/owner")" == "$JOURNEY_PROJECT" ]] \
    && [[ "$(cat "$JOURNEY_BOOTSTRAP_DIR/$cred")" == "stale-$cred" ]]; then
    pass "PAT ownership: a $cred with the matching owner marker succeeds"
  else
    failing "PAT ownership: a matching-owner $cred failed (rc=$rc): $(cat "$WORK/err")"
  fi
done

# No-token fresh leaf: succeeds and writes the owner marker at 0600.
rm -rf "$(dirname "$JOURNEY_BOOTSTRAP_DIR")"
( journey_bootstrap_parent; journey_bootstrap_plan; journey_bootstrap_own ) >/dev/null 2>"$WORK/err"
rc=$?
if (( rc == 0 )) && [[ -f "$JOURNEY_BOOTSTRAP_DIR/owner" ]] \
  && [[ "$(cat "$JOURNEY_BOOTSTRAP_DIR/owner")" == "$JOURNEY_PROJECT" ]] \
  && [[ "$(stat -c %a -- "$JOURNEY_BOOTSTRAP_DIR/owner")" == "600" ]] \
  && [[ ! -e "$JOURNEY_BOOTSTRAP_DIR/bootstrap.pat" && ! -e "$JOURNEY_BOOTSTRAP_DIR/org-b.pat" ]]; then
  pass "PAT ownership: a fresh leaf with no token succeeds and writes the owner marker"
else
  failing "PAT ownership: a fresh no-token leaf did not write the owner marker (rc=$rc): $(cat "$WORK/err")"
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
saved_state="$STATE_FILE"
STATE_FILE=""
( # shellcheck disable=SC2034  # read by finish
  SECRET_ENV_FILE="$finish_secret"
  false
  finish ) >/dev/null 2>&1
rc=$?
STATE_FILE="$saved_state"
if (( rc == 1 )) && [[ ! -e "$finish_secret" ]]; then
  pass '#8: finish removes the token env file on a failure exit'
else
  failing "#8: finish left the token env file behind (rc=$rc)"
fi


# --- #24: hung/slow probes are bounded; a timely 200 still passes -----------

cat >"$WORK/bounded-hung.sh" <<'SH'
#!/usr/bin/env bash
touch "$1"
sleep 30
SH
chmod +x "$WORK/bounded-hung.sh"
hung_marker="$WORK/bounded-started"
rm -f "$hung_marker"
start=$SECONDS
timeout 20 bash -c 'journey=$1; script=$2; marker=$3; shift 3; source "$journey"; bounded_exec 1 "$script" "$marker"' _ "$JOURNEY" "$WORK/bounded-hung.sh" "$hung_marker" >/dev/null 2>&1
rc=$?
elapsed=$((SECONDS - start))
if (( rc == 124 && elapsed < 10 )) && [[ -e "$hung_marker" ]]; then
  pass '#24: bounded_exec kills a command that started and exceeds the deadline with timeout status 124'
else
  failing "#24: bounded_exec returned rc=$rc after ${elapsed}s for a hung command (started marker: $([[ -e "$hung_marker" ]] && echo present || echo missing))"
fi
if bounded_exec 5 true; then
  pass '#24: bounded_exec lets a timely command through'
else
  failing '#24: bounded_exec rejected a timely command'
fi

export FAKE_TEI_SLEEP FAKE_TEI_STATUS
export -f dev_tool
FAKE_TEI_SLEEP=1
PROBE_TIMEOUT=1
start=$SECONDS
( service_ready tei )
rc=$?
elapsed=$((SECONDS - start))
FAKE_TEI_SLEEP=0
# shellcheck disable=SC2034  # read by service_ready
PROBE_TIMEOUT=15
if (( rc == 124 && elapsed < 10 )); then
  pass '#24: a stalled TEI readiness probe fails with timeout status 124 within the probe deadline'
else
  failing "#24: the TEI probe returned rc=$rc after ${elapsed}s, want timeout status 124"
fi
FAKE_TEI_STATUS=0
if ( service_ready tei ); then
  pass '#24: a timely TEI 200 still passes the readiness probe'
else
  failing '#24: a timely TEI 200 failed the readiness probe'
fi

# --- redis readiness uses the in-container authenticated probe ----------------
export FAKE_REDIS_STATUS
: >"$CALL_LOG"
FAKE_REDIS_STATUS=0
if service_ready redis; then
  if grep -q 'v1 exec redis sh -c' "$CALL_LOG" \
    && grep -q 'requirepass' "$CALL_LOG" \
    && grep -q '/run/secrets/redis.conf' "$CALL_LOG" \
    && grep -q 'AUTH' "$CALL_LOG" \
    && grep -q 'redis-cli' "$CALL_LOG" \
    && ! grep -q 'redis-cli ping' "$CALL_LOG"; then
    pass '#24: the redis readiness probe reads requirepass in-container and uses the authenticated command'
  else
    failing "#24: the redis readiness probe did not use the authenticated command: $(cat "$CALL_LOG")"
  fi
else
  failing '#24: a healthy redis readiness probe failed'
fi
FAKE_REDIS_STATUS=1
if service_ready redis; then
  failing '#24: a failing redis readiness probe reported ready'
else
  pass '#24: a failing redis readiness probe fails the readiness check'
fi
FAKE_REDIS_STATUS=0

# wait_healthy caps each probe deadline by the remaining overall wait time: with
# timeout=2 and PROBE_TIMEOUT=15 the probe receives 2; with timeout=120 it gets
# the per-probe 15. The probe stub records the deadline it was passed.
wait_probe_args="$WORK/wait-probe-args"
: >"$wait_probe_args"
if ( service_ready() { printf '%s|%s\n' "$1" "$2" >>"$wait_probe_args"; return 0; }
     PROBE_TIMEOUT=15 wait_healthy fake 2 ) && [[ "$(cat -- "$wait_probe_args")" == "fake|2" ]]; then
  pass '#24: wait_healthy caps the probe deadline at the remaining overall wait time'
else
  failing "#24: wait_healthy did not cap the probe deadline by remaining time: $(cat -- "$wait_probe_args")"
fi
: >"$wait_probe_args"
if ( service_ready() { printf '%s|%s\n' "$1" "$2" >>"$wait_probe_args"; return 0; }
     PROBE_TIMEOUT=15 wait_healthy fake 120 ) && [[ "$(cat -- "$wait_probe_args")" == "fake|15" ]]; then
  pass '#24: wait_healthy uses the per-probe timeout when it is shorter than remaining time'
else
  failing "#24: wait_healthy did not pass the per-probe timeout: $(cat -- "$wait_probe_args")"
fi

start=$SECONDS
captured="$(timeout 20 bash -c 'journey=$1; shift; source "$journey"; bounded_exec 3 printf 200' _ "$JOURNEY")"
rc=$?
elapsed=$((SECONDS - start))
if (( rc == 0 )) && [[ "$captured" == 200 ]] && (( elapsed <= 2 )); then
  pass '#24: a captured bounded_exec returns promptly on success'
else
  failing "#24: captured bounded_exec rc=$rc out='$captured' elapsed=${elapsed}s"
fi

slow_child() { ( sleep 2; touch "$WORK/orphan-sentinel" ) & wait; }
bounded_exec 1 slow_child
sleep 3
if [[ ! -e "$WORK/orphan-sentinel" ]]; then
  pass '#24: a timed-out command has its child process killed'
else
  failing '#24: a timed-out command left a child running'
fi

# The bounded probe must not leak a timer that holds the project lock.
lock_root="$WORK/lock-root"
mkdir -m 0700 "$lock_root"
if journey_lock_acquire "$lock_root" "test-project" >/dev/null 2>&1; then
  bounded_exec 1 true
  exec {JOURNEY_LOCK_FD}>&-
  if flock -n "$JOURNEY_LOCK_PATH" true; then
    pass '#24: a bounded probe leaves no child holding the journey lock'
  else
    failing '#24: the journey lock is still held after a successful bounded probe'
  fi
else
  failing '#24: could not acquire the journey lock for the leak test'
fi

# --- #25: an incomplete cgroup sample cannot look complete ------------------

FAKE_RUNNING_IDS="cid1 cid2"
FAKE_SNAPSHOT_ROWS="good|$$"$'\n'"bad|9999999"
rss_file="$WORK/rss.json"
snapshot_rss >"$rss_file"
rss="$(cat -- "$rss_file")"
if [[ "$SNAPSHOT_RSS_COMPLETE" == 0 ]] \
  && printf '%s\n' "${SNAPSHOT_RSS_MISSING[@]}" | grep -qx bad \
  && printf '%s' "$rss" | grep -q '"good"'; then
  pass '#25: a service whose cgroup read fails marks the sample incomplete and names it'
else
  failing "#25: the partial sample was reported complete (complete=$SNAPSHOT_RSS_COMPLETE, missing=${SNAPSHOT_RSS_MISSING[*]:-}, rss=$rss)"
fi

FAKE_SNAPSHOT_FAIL=1
snapshot_rss >/dev/null
if [[ "$SNAPSHOT_RSS_COMPLETE" == 0 ]] \
  && printf '%s\n' "${SNAPSHOT_RSS_MISSING[@]}" | grep -qx '<inspect-failed>'; then
  pass '#25: a failed container inspect marks the sample incomplete'
else
  failing "#25: a failed inspect was reported as complete (complete=$SNAPSHOT_RSS_COMPLETE)"
fi
FAKE_SNAPSHOT_FAIL=0

FAKE_PS_FAIL=1
snapshot_rss >/dev/null
if [[ "$SNAPSHOT_RSS_COMPLETE" == 0 ]] \
  && printf '%s\n' "${SNAPSHOT_RSS_MISSING[@]}" | grep -qx '<ps-failed>'; then
  pass '#25: a failed v1 ps -q probe marks the sample incomplete'
else
  failing "#25: a failed ps probe read as complete (complete=$SNAPSHOT_RSS_COMPLETE)"
fi
FAKE_PS_FAIL=0

FAKE_RUNNING_IDS="cid1 cid2"
FAKE_SNAPSHOT_ROWS="|$$"$'\n'"svc2|$$"
snapshot_rss >/dev/null
if [[ "$SNAPSHOT_RSS_COMPLETE" == 0 ]] \
  && printf '%s\n' "${SNAPSHOT_RSS_MISSING[@]}" | grep -qx '<unlabeled>'; then
  pass '#25: an empty compose-service label marks the sample incomplete'
else
  failing "#25: an unlabelled container was silently dropped (complete=$SNAPSHOT_RSS_COMPLETE)"
fi
FAKE_SNAPSHOT_ROWS="good|$$"$'\n'"bad|9999999"

chunk_state="$WORK/chunk-state.json"
printf '{"chunks":[]}' >"$chunk_state"
saved_state="$STATE_FILE"
STATE_FILE="$chunk_state"
record_chunk "F" "good,bad" 0
STATE_FILE="$saved_state"
if python3 - "$chunk_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
c = d["chunks"][0]
assert c["services_rss_complete"] is False, c
assert "bad" in c["services_rss_missing"], c
PY
then
  pass '#25: record_chunk persists services_rss_complete=false and the missing service'
else
  failing '#25: record_chunk did not persist the incomplete marker'
fi

# At chunk F every expected application-plane service (TEI excluded) must be in
# the sample. Sampling every expected service except worker must mark the chunk
# incomplete, name worker, and preserve the partial measurements.
expected_services=(postgres redis objectstore auth embedder memory api context edge proxy console)
FAKE_RUNNING_IDS="cid1 cid2 cid3 cid4 cid5 cid6 cid7 cid8 cid9 cid10 cid11"
sample_rows=""
for svc in "${expected_services[@]}"; do
  sample_rows+="${sample_rows:+$'\n'}${svc}|$$"
done
FAKE_SNAPSHOT_ROWS="$sample_rows"
chunk_f_state="$WORK/chunk-f-state.json"
printf '{"chunks":[]}' >"$chunk_f_state"
saved_state="$STATE_FILE"
STATE_FILE="$chunk_f_state"
record_chunk "F" "edge,proxy,console" 0
STATE_FILE="$saved_state"
if python3 - "$chunk_f_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
c = d["chunks"][0]
assert c["services_rss_complete"] is False, c
assert "worker" in c["services_rss_missing"], c
assert set(c["services_rss_missing"]) == {"worker"}, c
assert "worker" not in c["services_rss_bytes"], c
assert set(c["services_rss_bytes"]) == {
    "postgres", "redis", "objectstore", "auth", "embedder", "memory",
    "api", "context", "edge", "proxy", "console",
}, c
PY
then
  pass '#25: chunk F marks the sample incomplete and names an unsampled expected service'
else
  failing '#25: chunk F did not compare the measured services with the expected application-plane set'
fi

# A complete expected application-plane sample must stay complete and ignore
# TEI both for completeness and for the measured application-plane total.
complete_sample=""
for svc in "${expected_services[@]}" worker; do
  complete_sample+="${complete_sample:+,}\"${svc}\": 1000"
done
complete_sample="{${complete_sample},\"tei\": 99999}"
plane_state="$(journey_plane_completeness 1 '[]' "$complete_sample")"
if [[ "$plane_state" == "1"$'\t'"[]" ]]; then
  pass '#25: a complete chunk F plane sample stays complete and ignores TEI'
else
  failing "#25: a complete chunk F plane sample was reported as '$plane_state'"
fi
if python3 - "$ROOT_DIR/infra/scripts/lib/journey_rules.py" "$complete_sample" <<'PY'
import importlib.util
import json
import sys

spec = importlib.util.spec_from_file_location("journey_rules", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
measured = json.loads(sys.argv[2])
total = module.application_plane_bytes(measured, True)
assert total == 12000, total
PY
then
  pass '#25: the application-plane total excludes TEI (12 x 1000 = 12000)'
else
  failing '#25: application_plane_bytes did not exclude TEI from the plane total'
fi

# record_chunk must persist a complete chunk F sample with an empty missing list.
complete_rows=""
for svc in "${expected_services[@]}" worker; do
  complete_rows+="${complete_rows:+$'\n'}${svc}|$$"
done
FAKE_RUNNING_IDS="cid1 cid2 cid3 cid4 cid5 cid6 cid7 cid8 cid9 cid10 cid11 cid12"
FAKE_SNAPSHOT_ROWS="$complete_rows"
chunk_f_complete_state="$WORK/chunk-f-complete-state.json"
printf '{"chunks":[]}' >"$chunk_f_complete_state"
saved_state="$STATE_FILE"
STATE_FILE="$chunk_f_complete_state"
record_chunk "F" "edge,proxy,console" 0
STATE_FILE="$saved_state"
if python3 - "$chunk_f_complete_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
c = d["chunks"][0]
assert c["services_rss_complete"] is True, c
assert c["services_rss_missing"] == [], c
assert set(c["services_rss_bytes"]) == {
    "postgres", "redis", "objectstore", "auth", "embedder", "memory",
    "api", "context", "worker", "edge", "proxy", "console",
}, c
PY
then
  pass '#25: chunk F persists a complete application-plane sample with no missing services'
else
  failing '#25: chunk F did not persist the complete application-plane sample'
fi
FAKE_SNAPSHOT_ROWS=""
FAKE_RUNNING_IDS=""

# --- record_images failure guards and success table -------------------------

images_state="$WORK/images-state.json"
printf '{}' >"$images_state"
FAKE_PS_FAIL=1
( STATE_FILE="$images_state"; LOG_FILE="$WORK/journey.log"; record_images ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_PS_FAIL=0
if (( rc != 0 )) && grep -q "cannot list the project's containers" "$WORK/err" \
  && python3 - "$images_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("failing_step") == "images", d
assert "images" not in d, d
PY
then
  pass 'record_images: a failed v1 ps -q fails loudly and records no image table'
else
  failing "record_images: a failed ps was not rejected cleanly (rc=$rc): $(cat "$WORK/err")"
fi

printf '{}' >"$images_state"
FAKE_RUNNING_IDS="cid-1"
FAKE_SNAPSHOT_FAIL=1
( STATE_FILE="$images_state"; LOG_FILE="$WORK/journey.log"; record_images ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_SNAPSHOT_FAIL=0
if (( rc != 0 )) && grep -q 'cannot inspect the running containers' "$WORK/err" \
  && python3 - "$images_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("failing_step") == "images", d
assert "images" not in d, d
PY
then
  pass 'record_images: a failed container inspect fails loudly and records no image table'
else
  failing "record_images: a failed inspect was not rejected cleanly (rc=$rc): $(cat "$WORK/err")"
fi

printf '{}' >"$images_state"
FAKE_RUNNING_IDS="cid-1"
FAKE_INSPECT_EMPTY=1
( STATE_FILE="$images_state"; LOG_FILE="$WORK/journey.log"; record_images ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_INSPECT_EMPTY=0
if (( rc != 0 )) && grep -q 'returned no rows' "$WORK/err" \
  && python3 - "$images_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("failing_step") == "images", d
assert "images" not in d, d
PY
then
  pass 'record_images: an empty inspect output fails loudly and records no image table'
else
  failing "record_images: empty inspect output was not rejected cleanly (rc=$rc): $(cat "$WORK/err")"
fi

printf '{}' >"$images_state"
FAKE_RUNNING_IDS="cid-1 cid-2"
FAKE_SNAPSHOT_ROWS="bootstrap|busybox:1.36|sha256:abc"
( STATE_FILE="$images_state"; LOG_FILE="$WORK/journey.log"; record_images ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_SNAPSHOT_ROWS=""
FAKE_RUNNING_IDS=""
if (( rc != 0 )) && grep -q 'returned 1 row(s) for 2 container(s)' "$WORK/err" \
  && python3 - "$images_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("failing_step") == "images", d
assert "images" not in d, d
PY
then
  pass 'record_images: a missing inspect row fails closed and records no image table'
else
  failing "record_images: a missing row was silently dropped (rc=$rc): $(cat "$WORK/err")"
fi

printf '{}' >"$images_state"
FAKE_RUNNING_IDS="cid-1"
FAKE_SNAPSHOT_ROWS="|busybox:1.36|sha256:abc"
( STATE_FILE="$images_state"; LOG_FILE="$WORK/journey.log"; record_images ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_SNAPSHOT_ROWS=""
FAKE_RUNNING_IDS=""
if (( rc != 0 )) && grep -q 'missing its compose service or image reference' "$WORK/err" \
  && python3 - "$images_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("failing_step") == "images", d
assert "images" not in d, d
PY
then
  pass 'record_images: a blank service in an inspect row fails closed and records no image table'
else
  failing "record_images: a blank inspect row was silently dropped (rc=$rc): $(cat "$WORK/err")"
fi

printf '{}' >"$images_state"
FAKE_RUNNING_IDS="cid-1"
FAKE_SNAPSHOT_ROWS="||"
( STATE_FILE="$images_state"; LOG_FILE="$WORK/journey.log"; record_images ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_SNAPSHOT_ROWS=""
FAKE_RUNNING_IDS=""
if (( rc != 0 )) && grep -q 'missing its compose service or image reference' "$WORK/err" \
  && python3 - "$images_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("failing_step") == "images", d
assert "images" not in d, d
PY
then
  pass 'record_images: an all-empty pipe row fails closed and records no image table'
else
  failing "record_images: an all-empty pipe row was silently dropped (rc=$rc): $(cat "$WORK/err")"
fi

printf '{}' >"$images_state"
FAKE_RUNNING_IDS="cid-1"
FAKE_SNAPSHOT_ROWS="bootstrap|busybox:1.36|"
( STATE_FILE="$images_state"; LOG_FILE="$WORK/journey.log"; record_images ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_SNAPSHOT_ROWS=""
FAKE_RUNNING_IDS=""
if (( rc != 0 )) && grep -q 'missing its container id' "$WORK/err" \
  && python3 - "$images_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("failing_step") == "images", d
assert "images" not in d, d
PY
then
  pass 'record_images: an empty container id fails closed and records no image table'
else
  failing "record_images: an empty container id was accepted (rc=$rc): $(cat "$WORK/err")"
fi

printf '{}' >"$images_state"
FAKE_RUNNING_IDS="cid-1"
FAKE_SNAPSHOT_ROWS="bootstrap|busybox:1.36|sha256:abc"
FAKE_IMAGE_DETAIL="sha256:abc|2026-01-01T00:00:00Z"
( STATE_FILE="$images_state"; LOG_FILE="$WORK/journey.log"; record_images ) >/dev/null 2>"$WORK/err"
rc=$?
FAKE_SNAPSHOT_ROWS=""
FAKE_IMAGE_DETAIL=""
FAKE_RUNNING_IDS=""
if (( rc == 0 )) && python3 - "$images_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
row = d["images"]["bootstrap"]
assert row["reference"] == "busybox:1.36", row
assert row["container_image_id"] == "sha256:abc", row
assert row["image_id"] == "sha256:abc", row
assert row["image_created"] == "2026-01-01T00:00:00Z", row
assert row["matches"] is True, row
PY
then
  pass 'record_images: a successful inspect records the running image table with matching ids'
else
  failing "record_images: the success table was wrong (rc=$rc): $(cat "$WORK/err")"
fi

final_state="$WORK/final-state.json"
printf '{"posture":{"llm_mode":"mock"},"reserve_mb":2048,"legs":{},"chunks":[{"name":"F","services_rss_bytes":{"proxy":1000},"services_rss_complete":false,"services_rss_missing":["console"]}]}' >"$final_state"
# shellcheck disable=SC2031  # STATE_FILE is set in intentional per-case subshells above and restored here
saved_state="$STATE_FILE"
saved_out="$OUT_DIR"
saved_final="$ARTIFACT_FINALIZED"
STATE_FILE="$final_state"
OUT_DIR="$WORK/final-out"
mkdir -p "$OUT_DIR"
ARTIFACT_FINALIZED=0
finalize_artifact
rc=$?
ARTIFACT_FINALIZED="$saved_final"
STATE_FILE="$saved_state"
OUT_DIR="$saved_out"
if (( rc == 0 )) && python3 - "$WORK/final-out/run.json" "$WORK/final-out/run.md" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
r = doc["reserve_reconciliation"]
assert r["measured_application_plane_bytes"] is None, r
assert r["sample_complete"] is False, r
assert r["headroom_bytes"] is None, r
scope = doc["scope"]
assert scope["establishes"] == [], scope
assert scope["statement"] == (
    "This run did not reach any journey leg; it establishes none of the "
    "planned journey capabilities."
), scope
assert any("model quality" in item for item in scope["does_not_establish"]), scope
md = open(sys.argv[2], encoding="utf-8").read()
assert "incomplete" in md and "console" in md, md
assert "| chunk | MemAvailable (kB) | services memory.current (bytes) |" in md, md
assert "services RSS" not in md, md
assert "| F |" in md and "proxy=1000 (incomplete: missing console)" in md, md
assert "did not reach any journey leg" in md, md
PY
then
  pass '#25: finalization publishes an unknown plane total and the render marks the sample incomplete'
else
  failing "#25: finalization/render did not leave the plane unknown (rc=$rc)"
fi
FAKE_SNAPSHOT_ROWS=""
FAKE_RUNNING_IDS=""

completed_state="$WORK/completed-state.json"
printf '{"posture":{"llm_mode":"mock"},"reserve_mb":2048,"legs":{"chat":{"status":200}},"chunks":[]}' >"$completed_state"
saved_state="$STATE_FILE"
saved_out="$OUT_DIR"
saved_final="$ARTIFACT_FINALIZED"
STATE_FILE="$completed_state"
OUT_DIR="$WORK/completed-out"
mkdir -p "$OUT_DIR"
ARTIFACT_FINALIZED=0
finalize_artifact
rc=$?
ARTIFACT_FINALIZED="$saved_final"
STATE_FILE="$saved_state"
OUT_DIR="$saved_out"
if (( rc == 0 )) && python3 - "$WORK/completed-out/run.json" <<'PY'
import json, sys
scope = json.load(open(sys.argv[1], encoding="utf-8"))["scope"]
assert "proves transport and pipeline plumbing" in scope["statement"], scope
assert "edge TLS termination and path routing" in scope["establishes"], scope
assert any("chat transport" in item for item in scope["establishes"]), scope
assert any("mock provider" in item for item in scope["does_not_establish"]), scope
PY
then
  pass 'finalization keeps the mock-run statement and baseline claims when a leg completed'
else
  failing "finalization lost the completed mock-run statement or base claims (rc=$rc)"
fi

mkfail_state="$WORK/mkfail-state.json"
printf '{"chunks":[]}' >"$mkfail_state"
saved_state="$STATE_FILE"
saved_tmp="${TMP_DIR:-}"
STATE_FILE="$mkfail_state"
TMP_DIR="/nonexistent/ibex"
( record_chunk "F" "a" 0 ) >/dev/null 2>&1
rc=$?
STATE_FILE="$saved_state"
TMP_DIR="$saved_tmp"
if (( rc != 0 )) && python3 - "$mkfail_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("failing_step") == "chunk-F", d
assert d.get("outcome") == "fail", d
PY
then
  pass '#25: a failed temp-file creation records failing_step=chunk-F'
else
  failing "#25: a failed temp-file creation aborted without naming the step (rc=$rc)"
fi

# --- #27: concurrent invocations reserve distinct evidence directories ------

evidence_root="$WORK/evidence-root"
d1="$(journey_reserve_evidence_dir "$evidence_root" "20261211T000000Z-deadbeef")"
d2="$(journey_reserve_evidence_dir "$evidence_root" "20261211T000000Z-deadbeef")"
printf 'first\n' >"$d1/run.json"
d3="$(journey_reserve_evidence_dir "$evidence_root" "20261211T000000Z-deadbeef")"
if [[ -n "$d1" && -n "$d2" && -n "$d3" && "$d1" != "$d2" && "$d2" != "$d3" ]] \
  && [[ "$(cat "$d1/run.json")" == first ]] && [[ -z "$(ls -A "$d2")" ]]; then
  pass '#27: the same base reserves distinct empty directories and cannot overwrite a prior record'
else
  failing "#27: evidence directories collided or the prior record changed (d1=$d1 d2=$d2 d3=$d3)"
fi

rm -f "$WORK"/par-*
for i in $(seq 8); do
  journey_reserve_evidence_dir "$evidence_root" "20261211T000000Z-cafebabe" >"$WORK/par-$i" &
done
wait
if [[ "$(cat "$WORK"/par-* | sort -u | wc -l)" -eq 8 ]]; then
  pass '#27: eight concurrent reservations at the same base produce eight distinct directories'
else
  failing '#27: concurrent reservations produced a duplicate directory'
fi

# --- #28: the dirty digest hashes symlink text, never its target -------------

repo="$WORK/digest-repo"
mkdir -p "$repo"
git -C "$repo" init -q
git -C "$repo" config user.email test@example.invalid
git -C "$repo" config user.name test
printf 'tracked\n' >"$repo/tracked"
git -C "$repo" add tracked
git -C "$repo" commit -qm init
printf 'regular\n' >"$repo/untracked.txt"
ln -s /dev/zero "$repo/zero-link"
d1="$(timeout 15 bash -c 'journey=$1; repo=$2; shift 2; source "$journey"; journey_dirty_digest "$repo"' _ "$JOURNEY" "$repo")"
rc=$?
ln -sfn /dev/null "$repo/zero-link"
d2="$(journey_dirty_digest "$repo")"
printf 'changed\n' >"$repo/untracked.txt"
d3="$(journey_dirty_digest "$repo")"
if (( rc == 0 )) && [[ "$d1" =~ ^[0-9a-f]{64}$ && "$d2" =~ ^[0-9a-f]{64}$ && "$d3" =~ ^[0-9a-f]{64}$ ]] \
  && [[ "$d1" != "$d2" && "$d2" != "$d3" ]]; then
  pass '#28: the dirty digest completes with a /dev/zero symlink and changes with the link text and file bytes'
else
  failing "#28: the dirty digest hung or did not track the symlink/file (rc=$rc d1=$d1 d2=$d2 d3=$d3)"
fi
printf 'target-A\n' >"$WORK/digest-target"
ln -sfn "$WORK/digest-target" "$repo/regular-link"
d4="$(journey_dirty_digest "$repo")"
printf 'target-B\n' >"$WORK/digest-target"
d5="$(journey_dirty_digest "$repo")"
if [[ "$d4" == "$d5" ]]; then
  pass '#28: a symlink to a regular file is hashed as link text, not followed'
else
  failing '#28: the digest followed a symlink to a regular file'
fi

# --- #29: one effective port for evidence, probe and URL --------------------

if [[ "$(journey_effective_port "" "" 443)" == 443 ]] \
  && [[ "$(journey_effective_port "8443" "" 443)" == 8443 ]] \
  && [[ "$(journey_effective_port "8443" "9443" 443)" == 9443 ]] \
  && [[ "$(journey_effective_port "" "9443" 443)" == 9443 ]]; then
  pass '#29: the effective port prefers the process value, then .env, then the fallback'
else
  failing "#29: journey_effective_port did not follow Compose precedence"
fi

# --- #33: startup ownership is recorded only after the port preflight -------

mark_state="$WORK/mark-state.json"
printf '{"teardown":{"started_by_run":false,"performed":false,"preserved_volumes":true}}' >"$mark_state"
saved_state="$STATE_FILE"
STATE_FILE="$mark_state"
STARTED_BY_US=0
journey_mark_started
STATE_FILE="$saved_state"
if [[ "$STARTED_BY_US" == 1 ]] && python3 - "$mark_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["teardown"]["started_by_run"] is True, d
PY
then
  pass '#33: journey_mark_started records ownership in the teardown artifact'
else
  failing "#33: journey_mark_started did not record ownership (STARTED_BY_US=$STARTED_BY_US)"
fi

blocked_state="$WORK/blocked-state.json"
printf '{"teardown":{"started_by_run":false,"performed":false,"preserved_volumes":true}}' >"$blocked_state"
( STATE_FILE="$blocked_state"; STARTED_BY_US=0; block_precondition "preflight-port" "port busy" ) >/dev/null 2>&1
if python3 - "$blocked_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["teardown"]["started_by_run"] is False, d
PY
then
  pass '#33: a blocked port preflight leaves started_by_run=false'
else
  failing '#33: a blocked port preflight changed started_by_run'
fi
( STATE_FILE="$blocked_state"; STARTED_BY_US=0; journey_mark_started )
if python3 - "$blocked_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["teardown"]["started_by_run"] is True, d
PY
then
  pass '#33: a started run leaves started_by_run=true for teardown'
else
  failing '#33: a started run did not leave started_by_run=true'
fi


# --- #21/#22/#23: teardown is ownership-driven; credentials never survive ----

finish_fixture() {
  local dir="$1"
  mkdir -p "$dir"
  printf 'secret\n' >"$dir/write.env.json"
  printf 'secret\n' >"$dir/search.env.json"
  printf 'secret\n' >"$dir/orgb-write.env.json"
  printf 'csrf\n' >"$dir/login.body"
  printf 'csrf\n' >"$dir/orga-login.body"
  printf 'csrf\n' >"$dir/orgb-login.body"
  printf 'cookie\n' >"$dir/cookies"
  printf 'cookie\n' >"$dir/cookies-a"
  printf 'cookie\n' >"$dir/cookies-b"
  printf 'cookie\n' >"$dir/curl-chat.cfg"
  printf 'diag\n' >"$dir/journey.log"
  printf 'keep\n' >"$dir/keep.txt"
  printf 'token\n' >"$dir/org-b-bootstrap.env"
}
assert_scrubbed() {
  local dir="$1" f
  [[ -d "$dir" ]] || return 1
  for f in write.env.json search.env.json orgb-write.env.json org-b-bootstrap.env cookies cookies-a cookies-b login.body orga-login.body orgb-login.body curl-chat.cfg; do
    [[ ! -e "$dir/$f" ]] || return 1
  done
  [[ -e "$dir/journey.log" && -e "$dir/keep.txt" ]]
}

# A: missing state file, ownership says teardown must still run exactly once.
missing_dir="$WORK/finish-missing"
finish_fixture "$missing_dir"
: >"$WORK/down-calls.log"
(
  STATE_FILE="$WORK/does-not-exist.json"
  TMP_DIR="$missing_dir"
  LOG_FILE="$missing_dir/journey.log"
  OUT_DIR="$WORK/finish-missing-out"
  # shellcheck disable=SC2034  # read by finish/journey_discard_secrets
  SECRET_ENV_FILE="$missing_dir/org-b-bootstrap.env"
  STARTED_BY_US=1
  false
  finish
) >/dev/null 2>&1
rc=$?
down_calls="$(grep -c "$DOWN_CALL_REGEX" "$WORK/down-calls.log" 2>/dev/null || true)"
if (( rc == 1 )) && [[ "$down_calls" == 1 ]] && assert_scrubbed "$missing_dir" \
  && [[ ! -e "$WORK/finish-missing-out/run.json" ]]; then
  pass '#21/#23: a missing state file still tears down once, scrubs credentials and skips publication'
else
  failing "#21/#23: missing-state teardown failed (rc=$rc down=$down_calls)"
fi

# A2: a missing state file with a successful incoming status is an evidence
# failure: nonzero exit, teardown still once, and diagnostics preserved.
missing_success_dir="$WORK/finish-missing-success"
finish_fixture "$missing_success_dir"
: >"$WORK/down-calls.log"
(
  STATE_FILE="$WORK/does-not-exist-success.json"
  TMP_DIR="$missing_success_dir"
  LOG_FILE="$missing_success_dir/journey.log"
  OUT_DIR="$WORK/finish-missing-success-out"
  # shellcheck disable=SC2034  # read by finish/journey_discard_secrets
  SECRET_ENV_FILE="$missing_success_dir/org-b-bootstrap.env"
  STARTED_BY_US=1
  true
  finish
) >/dev/null 2>"$WORK/missing-success.err"
rc=$?
down_calls="$(grep -c "$DOWN_CALL_REGEX" "$WORK/down-calls.log" 2>/dev/null || true)"
if (( rc != 0 )) && [[ "$down_calls" == 1 ]] && assert_scrubbed "$missing_success_dir" \
  && [[ ! -e "$WORK/finish-missing-success-out/run.json" ]] \
  && grep -q 'state metadata missing' "$WORK/missing-success.err" \
  && grep -qF "$missing_success_dir" "$WORK/missing-success.err"; then
  pass '#21/#23: missing state with a successful incoming status exits nonzero, tears down once and preserves diagnostics'
else
  failing "#21/#23: missing-state success was treated as pass or lost diagnostics (rc=$rc down=$down_calls err=$(cat "$WORK/missing-success.err"))"
fi

# B: an unwritable log must not suppress the teardown.
logdir_case="$WORK/finish-log"
finish_fixture "$logdir_case"
printf '%s' "$EMPTY_TEARDOWN_STATE" >"$WORK/finish-state.json"
mkdir -p "$WORK/finish-out" "$WORK/log-dir"
: >"$WORK/down-calls.log"
(
  STATE_FILE="$WORK/finish-state.json"
  TMP_DIR="$logdir_case"
  LOG_FILE="$WORK/log-dir"
  OUT_DIR="$WORK/finish-out"
  ARTIFACT_FINALIZED=0
  STARTED_BY_US=1
  FAKE_DOWN_STATUS=1
  true
  finish
) >/dev/null 2>&1
rc=$?
down_calls="$(grep -c "$DOWN_CALL_REGEX" "$WORK/down-calls.log" 2>/dev/null || true)"
if (( rc == 1 )) && [[ "$down_calls" == 1 ]] && assert_scrubbed "$logdir_case" \
  && python3 -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert "unwritable" in d["teardown"]["failure"], d' "$WORK/finish-state.json" \
  && python3 -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["teardown"]["down_clean"] is False and d["teardown"]["failure"] and d["exit_status"] == 1, d' "$WORK/finish-out/run.json"
then
  pass '#22/#23: an unwritable log cannot suppress teardown, names stderr, and scrubs credentials'
else
  failing "#22: log-open failure suppressed teardown or hid the fallback (rc=$rc down=$down_calls)"
fi

# C: a failed teardown preserves the sanitized diagnostics, not the credentials.
failed_dir="$WORK/finish-failed"
finish_fixture "$failed_dir"
printf '%s' "$EMPTY_TEARDOWN_STATE" >"$WORK/finish-failed-state.json"
mkdir -p "$WORK/finish-failed-out"
: >"$WORK/down-calls.log"
(
  STATE_FILE="$WORK/finish-failed-state.json"
  TMP_DIR="$failed_dir"
  # shellcheck disable=SC2034  # read by finish/journey_down_with_log
  LOG_FILE="$failed_dir/journey.log"
  OUT_DIR="$WORK/finish-failed-out"
  ARTIFACT_FINALIZED=0
  STARTED_BY_US=1
  FAKE_DOWN_STATUS=1
  true
  finish
) >/dev/null 2>&1
rc=$?
down_calls="$(grep -c "$DOWN_CALL_REGEX" "$WORK/down-calls.log" 2>/dev/null || true)"
if (( rc == 1 )) && [[ "$down_calls" == 1 ]] && assert_scrubbed "$failed_dir" \
  && python3 -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["teardown"]["down_clean"] is False and d["teardown"]["failure"] and d["exit_status"] == 1, d' "$WORK/finish-failed-out/run.json"
then
  pass '#22/#23: a failed teardown keeps sanitized diagnostics, scrubs credentials and exits non-zero'
else
  failing "#22/#23: failed-teardown preservation was wrong (rc=$rc down=$down_calls)"
fi


# D: a successful teardown removes the temp tree and records the clean result.
success_dir="$WORK/finish-success"
finish_fixture "$success_dir"
printf '%s' "$EMPTY_TEARDOWN_STATE" >"$WORK/finish-success-state.json"
mkdir -p "$WORK/finish-success-out"
: >"$WORK/down-calls.log"
(
  STATE_FILE="$WORK/finish-success-state.json"
  TMP_DIR="$success_dir"
  LOG_FILE="$success_dir/journey.log"
  OUT_DIR="$WORK/finish-success-out"
  ARTIFACT_FINALIZED=0
  STARTED_BY_US=1
  true
  finish
) >/dev/null 2>&1
rc=$?
down_calls="$(grep -c "$DOWN_CALL_REGEX" "$WORK/down-calls.log" 2>/dev/null || true)"
if (( rc == 0 )) && [[ "$down_calls" == 1 ]] && [[ ! -e "$success_dir" ]] \
  && python3 -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["teardown"]["performed"] is True and d["teardown"]["down_clean"] is True and d["exit_status"] == 0 and d.get("finished_at"), d' "$WORK/finish-success-out/run.json"
then
  pass '#21/#23: a successful teardown removes the temp tree and records a clean result'
else
  failing "#21/#23: successful teardown/finalization was wrong (rc=$rc down=$down_calls)"
fi

# E: STARTED_BY_US=0 must not tear anything down.
noown_dir="$WORK/finish-noown"
finish_fixture "$noown_dir"
printf '%s' "$EMPTY_TEARDOWN_STATE" >"$WORK/finish-noown-state.json"
mkdir -p "$WORK/finish-noown-out"
: >"$WORK/down-calls.log"
(
  STATE_FILE="$WORK/finish-noown-state.json"
  TMP_DIR="$noown_dir"
  LOG_FILE="$noown_dir/journey.log"
  OUT_DIR="$WORK/finish-noown-out"
  ARTIFACT_FINALIZED=0
  STARTED_BY_US=0
  true
  finish
) >/dev/null 2>&1
rc=$?
down_calls="$(grep -c "$DOWN_CALL_REGEX" "$WORK/down-calls.log" 2>/dev/null || true)"
if (( rc == 0 )) && [[ "$down_calls" == 0 ]] \
  && python3 -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["teardown"]["performed"] is False and d["teardown"]["preserved_volumes"] is True and d["exit_status"] == 0, d' "$WORK/finish-noown-out/run.json"
then
  pass '#21/#26: a run that did not start the stack records no teardown and calls down zero times'
else
  failing "#21/#26: no-ownership finish torn down anyway (rc=$rc down=$down_calls)"
fi

# F: an early failure with no credentials still tears down once.
early_dir="$WORK/finish-early"
mkdir -p "$early_dir"
printf 'diag\n' >"$early_dir/journey.log"
printf 'keep\n' >"$early_dir/keep.txt"
printf '%s' "$EMPTY_TEARDOWN_STATE" >"$WORK/finish-early-state.json"
mkdir -p "$WORK/finish-early-out"
: >"$WORK/down-calls.log"
(
  STATE_FILE="$WORK/finish-early-state.json"
  TMP_DIR="$early_dir"
  # shellcheck disable=SC2034  # read by finish/journey_down_with_log
  LOG_FILE="$early_dir/journey.log"
  OUT_DIR="$WORK/finish-early-out"
  ARTIFACT_FINALIZED=0
  STARTED_BY_US=1
  false
  finish
) >/dev/null 2>&1
rc=$?
down_calls="$(grep -c "$DOWN_CALL_REGEX" "$WORK/down-calls.log" 2>/dev/null || true)"
if (( rc == 1 )) && [[ "$down_calls" == 1 ]] \
  && { [[ ! -e "$early_dir" ]] || { [[ ! -e "$early_dir/write.env.json" && ! -e "$early_dir/orgb-write.env.json" ]]; }; }; then
  pass '#21/#26: an early failure with no credentials still tears down once and leaves no credential file'
else
  failing "#21/#26: early-failure finish was wrong (rc=$rc down=$down_calls)"
fi


# --- #35: memory control identity, not just JSON -----------------------------
control_body="$WORK/mem-control.json"
printf '{"id":"m1","agent_id":"a1"}' >"$control_body"
if journey_memory_body_matches "$control_body" m1 a1; then
  pass '#35: a memory body with the intended id and agent matches'
else
  failing '#35: a matching memory body did not match'
fi
printf '{"id":"m2","agent_id":"a1"}' >"$control_body"
if ! journey_memory_body_matches "$control_body" m1 a1; then
  pass '#35: a wrong memory id is rejected'
else
  failing '#35: a wrong memory id was accepted'
fi
printf '{"id":"m1","agent_id":"a2"}' >"$control_body"
if ! journey_memory_body_matches "$control_body" m1 a1; then
  pass '#35: a wrong agent id is rejected'
else
  failing '#35: a wrong agent id was accepted'
fi
printf 'not json' >"$control_body"
if ! journey_memory_body_matches "$control_body" m1 a1; then
  pass '#35: a non-JSON control body is rejected'
else
  failing '#35: a non-JSON control body was accepted'
fi
printf '{"id":"m1","agent_id":"a1"}' >"$control_body"
if ! journey_memory_body_matches "$control_body" "" a1; then
  pass '#35: an empty expected memory id fails closed'
else
  failing '#35: an empty expected memory id matched'
fi
if ! journey_memory_body_matches "$control_body" m1 ""; then
  pass '#35: an empty expected agent id fails closed'
else
  failing '#35: an empty expected agent id matched'
fi

# --- #35: per-field match flags feed the second-org artifact -----------------
printf '{"id":"m1","agent_id":"a1"}' >"$control_body"
if [[ "$(journey_memory_match_flags "$control_body" m1 a1)" == "true|true" ]] \
  && [[ "$(journey_memory_match_flags "$control_body" m2 a1)" == "false|true" ]] \
  && [[ "$(journey_memory_match_flags "$control_body" m1 a2)" == "true|false" ]] \
  && [[ "$(journey_memory_match_flags "$control_body" m2 a2)" == "false|false" ]] \
  && [[ "$(journey_memory_match_flags "$control_body" "" a1)" == "false|false" ]]; then
  pass '#35: journey_memory_match_flags reports id and agent matches independently and fails closed'
else
  failing "#35: journey_memory_match_flags returned wrong flags: $(journey_memory_match_flags "$control_body" m2 a1) / $(journey_memory_match_flags "$control_body" m1 a2)"
fi
printf 'not json' >"$control_body"
if [[ "$(journey_memory_match_flags "$control_body" m1 a1)" == "false|false" ]]; then
  pass '#35: journey_memory_match_flags fails closed on a non-JSON body'
else
  failing '#35: journey_memory_match_flags matched a non-JSON body'
fi

# --- #36: the own-agent chat control requires an assistant completion --------
assistant_body="$WORK/chat-assistant.json"
printf '{"choices":[{"message":{"role":"assistant","content":"ok"}}]}' >"$assistant_body"
if chat_body_ok "$assistant_body"; then
  pass '#36: an assistant completion passes the chat-body check'
else
  failing '#36: an assistant completion failed the chat-body check'
fi
error_body="$WORK/chat-error.json"
printf '{"error":{"code":"provider_error"}}' >"$error_body"
if ! chat_body_ok "$error_body"; then
  pass '#36: an HTTP-200 error object is rejected by the chat-body check'
else
  failing '#36: an error object was accepted as a completion'
fi
user_body="$WORK/chat-user.json"
printf '{"choices":[{"message":{"role":"user","content":"ok"}}]}' >"$user_body"
if ! chat_body_ok "$user_body"; then
  pass '#36: a non-assistant message is rejected by the chat-body check'
else
  failing '#36: a non-assistant message was accepted'
fi
empty_body="$WORK/chat-empty.json"
printf '{"choices":[{"message":{"role":"assistant","content":""}}]}' >"$empty_body"
if ! chat_body_ok "$empty_body"; then
  pass '#36: an assistant message with empty content is rejected'
else
  failing '#36: an empty assistant message was accepted as a completion'
fi
nochoice_body="$WORK/chat-nochoice.json"
printf '{"choices":[]}' >"$nochoice_body"
if ! chat_body_ok "$nochoice_body"; then
  pass '#36: an empty choices array is rejected without a traceback'
else
  failing '#36: an empty choices array was accepted'
fi

# --- #34: only a stable transient fallback reason is retryable --------------
failures_before=$FAILED
for reason in DeadlineExceeded Unavailable Canceled; do
  journey_fallback_retryable "$reason" || failing "#34: transient reason '$reason' was not retryable"
done
for reason in PermissionDenied Unauthenticated principal_missing empty nil_response Unknown ""; do
  if journey_fallback_retryable "$reason"; then
    failing "#34: permanent/unclassified reason '$reason' was retryable"
  fi
done
journey_chat_should_retry 1 5 true DeadlineExceeded ||
  failing '#34: a transient fallback with budget left should retry'
if journey_chat_should_retry 5 5 true DeadlineExceeded; then
  failing '#34: the last permitted attempt must not retry'
fi
if journey_chat_should_retry 1 5 false DeadlineExceeded; then
  failing '#34: a non-fallback response must not retry'
fi
if journey_chat_should_retry 1 5 true ""; then
  failing '#34: an unclassified fallback must not retry'
fi
if journey_chat_should_retry 1 5 true PermissionDenied; then
  failing '#34: a permanent fallback must not retry'
fi
if (( FAILED == failures_before )); then
  pass '#34: only a transient fallback with budget left is retryable'
fi

# --- #38: both search similarities are numeric and paraphrase < exact ------
if journey_search_scores_ok 0.75 0.80 \
  && journey_search_scores_ok 0.75 1.0 \
  && journey_search_scores_ok 0.60 0.99; then
  pass '#38: search score helper accepts numeric paraphrase < exact including exact 1.0'
else
  failing '#38: search score helper rejected a valid paraphrase/exact pair'
fi
scores_invalid=0
for pair in '0.75 0.60' '0.75 0.75' '0.999 1.0' '0.5 1.0' '0.75 abc' 'abc 0.8' '0.75 ' '0.75 inf' '0.75 nan'; do
  # shellcheck disable=SC2086  # intentional word split of the pair fixture
  if journey_search_scores_ok $pair; then
    failing "#38: search score helper accepted invalid pair '$pair'"
    scores_invalid=1
  fi
done
(( scores_invalid == 0 )) &&
  pass '#38: search score helper rejects exact <= sem, out-of-band paraphrase and non-numeric scores'

# --- #18: render refuses to dirty an existing artifact ----------------------
render_dir="$WORK/render"
mkdir -p "$render_dir"
printf '{"schema":"ibex.c2b.b2-journey.v1","chunks":[]}' >"$render_dir/run.json"
printf 'stale bytes\n' >"$render_dir/run.md"
if ! render_evidence_dir "$render_dir" >/dev/null 2>&1; then
  pass '#18: render refuses to overwrite a differing committed artifact'
else
  failing '#18: render overwrote a differing artifact without consent'
fi
if [[ "$(cat "$render_dir/run.md")" == "stale bytes" ]]; then
  pass '#18: a refused render leaves the artifact byte-identical'
else
  failing '#18: a refused render modified the artifact'
fi
if IBEX_EVIDENCE_REWRITE=1 render_evidence_dir "$render_dir" >/dev/null 2>&1 \
  && grep -qF 'services memory.current (bytes)' "$render_dir/run.md"; then
  pass '#18: the explicit override regenerates the artifact with the new label'
else
  failing '#18: the explicit override did not regenerate the artifact'
fi
render_md_dir="$WORK/render-md-dir"
mkdir -p "$render_md_dir/run.md"
printf '{"schema":"ibex.c2b.b2-journey.v1","chunks":[]}' >"$render_md_dir/run.json"
render_tmp="$WORK/render-tmp"
mkdir -p "$render_tmp"
render_out="$(TMPDIR="$render_tmp" render_evidence_dir "$render_md_dir" 2>&1)"; render_rc=$?
if (( render_rc != 0 )) && [[ "$render_out" == *'is a directory'* ]] \
  && [[ "$render_out" != *"rendered $render_md_dir/run.md"* ]] && [[ -d "$render_md_dir/run.md" ]] \
  && [[ -z "$(ls -A "$render_tmp")" ]]; then
  pass '#18: render rejects a directory at run.md, reports it on stderr and removes the temp file'
else
  failing "#18: render did not fail cleanly when run.md is a directory (rc=$render_rc out=$render_out)"
fi
render_bytes="$(sha256sum "$render_dir/run.json" | cut -d' ' -f1)"
render_evidence_dir "$render_dir" >/dev/null 2>&1 || true
if [[ "$(sha256sum "$render_dir/run.json" | cut -d' ' -f1)" == "$render_bytes" ]]; then
  pass '#18: rendering never rewrites run.json'
else
  failing '#18: rendering modified run.json'
fi

# --- #18: the committed legacy C2b evidence is never rewritten ----------------
# Work on a byte-identical copy so a guard regression can never corrupt the
# committed artifact; the source is compared with HEAD separately.
legacy_src="$ROOT_DIR/engineering/evidence/c2b/20261208T033335Z-8acb84d5f870"
legacy_dir="$WORK/legacy-evidence"
mkdir -p "$legacy_dir"
cp "$legacy_src/run.json" "$legacy_src/run.md" "$legacy_dir/"
if [[ -f "$legacy_dir/run.json" && -f "$legacy_dir/run.md" ]] \
  && cmp -s "$legacy_src/run.json" "$legacy_dir/run.json" \
  && cmp -s "$legacy_src/run.md" "$legacy_dir/run.md"; then
  pass '#18: the legacy evidence copy is byte-identical to the committed artifact'
else
  failing '#18: the legacy evidence copy is missing or differs from the source'
fi
legacy_json_before="$(sha256sum "$legacy_dir/run.json" | cut -d' ' -f1)"
legacy_md_before="$(sha256sum "$legacy_dir/run.md" | cut -d' ' -f1)"
legacy_err="$(render_evidence_dir "$legacy_dir" 2>&1)"; legacy_rc=$?
expected_refusal="render: $legacy_dir/run.md differs from the current renderer; refusing to overwrite committed evidence (set IBEX_EVIDENCE_REWRITE=1 to rewrite)"
if (( legacy_rc == 3 )) && [[ "$legacy_err" == "$expected_refusal" ]]; then
  pass '#18: rendering the committed legacy evidence refuses explicitly'
else
  failing "#18: rendering the committed legacy evidence did not refuse as expected (rc=$legacy_rc, stderr=$legacy_err)"
fi
if [[ "$(sha256sum "$legacy_dir/run.json" | cut -d' ' -f1)" == "$legacy_json_before" \
  && "$(sha256sum "$legacy_dir/run.md" | cut -d' ' -f1)" == "$legacy_md_before" ]]; then
  pass '#18: a refused legacy render leaves both files byte-identical'
else
  failing '#18: a refused legacy render modified the legacy bytes'
fi
if grep -qF 'services RSS (bytes)' "$legacy_dir/run.md" \
  && ! grep -qF 'services memory.current (bytes)' "$legacy_dir/run.md"; then
  pass '#18: the historical artifact keeps its original label'
else
  failing '#18: the historical artifact label changed'
fi
if cmp -s "$legacy_src/run.md" <(git -C "$ROOT_DIR" show HEAD:engineering/evidence/c2b/20261208T033335Z-8acb84d5f870/run.md) \
  && cmp -s "$legacy_src/run.json" <(git -C "$ROOT_DIR" show HEAD:engineering/evidence/c2b/20261208T033335Z-8acb84d5f870/run.json); then
  pass '#18: the committed evidence is byte-identical to HEAD'
else
  failing '#18: the committed evidence differs from HEAD'
fi

# --- pre-start host capacity gate -------------------------------------------
# The gate must block before env/engine/lock work with measured numbers and no
# stack ownership. The default is the recorded TEI peak (8,869,998,592 bytes =
# 8,459.09 MiB, rounded up to 8,460 MiB) plus the 2,048 MiB reserve = 10,508 MiB.
cap_state="$WORK/capacity-state.json"
printf '{"chunks":[],"legs":{},"reserve_mb":2048}' >"$cap_state"
( STATE_FILE="$cap_state"; block_capacity "preflight-memory" "test capacity block" 1000 ) >/dev/null 2>&1
cap_rc=$?
if (( cap_rc == 1 )) && python3 - "$cap_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["outcome"] == "blocked-capacity", d
assert d["failing_step"] == "preflight-memory", d
c = d["capacity_blocked"]
assert c["mem_available_kb"] == 1000, c
assert c["required_kb"] == 10760192, c
assert c["reserve_kb"] == 2097152, c
assert c["tei_required_mib"] == 8460, c
assert c["shortfall_bytes"] == (10760192 - 1000) * 1024, c
PY
then
  pass 'capacity gate: a short host writes blocked-capacity with measured, required and shortfall numbers'
else
  failing "#capacity: block_capacity did not record blocked-capacity (rc=$cap_rc)"
fi

cap_override="$(IBEX_JOURNEY_MIN_AVAILABLE_MB=12000 bash -c 'journey="$1"; shift; source "$journey"; printf "%s|%s|%s|%s" "$CAPACITY_REQUIRED_MB" "$CAPACITY_REQUIRED_DEFAULT_MB" "$CAPACITY_REQUIRED_KB" "$CAPACITY_TEI_MIB"' _ "$JOURNEY" 2>/dev/null)"
if [[ "$cap_override" == "12000|10508|12288000|8460" ]]; then
  pass 'capacity gate: IBEX_JOURNEY_MIN_AVAILABLE_MB overrides the requirement and records the default'
else
  failing "#capacity: the capacity override did not resolve as expected: $cap_override"
fi
cap_chunka="$(bash -c 'journey="$1"; shift; source "$journey" --through chunk-A; printf "%s|%s|%s|%s" "$CAPACITY_REQUIRED_MB" "$CAPACITY_REQUIRED_DEFAULT_MB" "$CAPACITY_REQUIRED_KB" "$CAPACITY_TEI_MIB"' _ "$JOURNEY" 2>/dev/null)"
if [[ "$cap_chunka" == "2048|2048|2097152|0" ]]; then
  pass 'capacity gate: --through chunk-A requires only the application-plane reserve, not the TEI peak'
else
  failing "#capacity: the chunk-A capacity default did not exclude TEI: $cap_chunka"
fi
for bad_setting in 'IBEX_JOURNEY_MIN_AVAILABLE_MB=not-a-number' 'IBEX_JOURNEY_MIN_AVAILABLE_MB=08' 'IBEX_JOURNEY_RESERVE_MB=08' 'IBEX_V1_JOURNEY_TEI_MAX_MB=0'; do
  cap_invalid_err="$(env "$bad_setting" bash -c 'journey="$1"; shift; source "$journey"' _ "$JOURNEY" 2>&1 >/dev/null)"
  cap_invalid_rc=$?
  if (( cap_invalid_rc == 2 )) && [[ "$cap_invalid_err" == *'invalid IBEX_'* ]]; then
    pass "capacity gate: invalid $bad_setting is refused with exit 2"
  else
    failing "#capacity: invalid $bad_setting was not refused (rc=$cap_invalid_rc err=$cap_invalid_err)"
  fi
done

probe_state="$WORK/memory-probe-state.json"
printf '{}' >"$probe_state"
( STATE_FILE="$probe_state"; journey_check_memory_probe 15322296 "" 0 ) >/dev/null 2>&1
probe_rc=$?
if (( probe_rc == 1 )) && python3 - "$probe_state" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["outcome"] == "blocked-memory-probe", d
assert d["failing_step"] == "memory-probe", d
PY
then
  pass 'capacity gate: an unreadable MemAvailable writes blocked-memory-probe'
else
  failing "#capacity: an unreadable MemAvailable did not write blocked-memory-probe (rc=$probe_rc)"
fi
( STATE_FILE="$probe_state"; journey_check_memory_probe "" 100 0 ) >/dev/null 2>&1
probe2_rc=$?
if (( probe2_rc == 1 )) && python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["outcome"] == "blocked-memory-probe"' "$probe_state"; then
  pass 'capacity gate: an unreadable MemTotal also writes blocked-memory-probe'
else
  failing "#capacity: an unreadable MemTotal was not rejected as blocked-memory-probe (rc=$probe2_rc)"
fi
( STATE_FILE="$probe_state"; journey_check_memory_probe 15322296 5059696 4077196 )
probe_ok_rc=$?
if (( probe_ok_rc == 0 )); then
  pass 'capacity gate: numeric memory readings pass the probe validation'
else
  failing "#capacity: numeric memory readings did not pass validation (rc=$probe_ok_rc)"
fi

cap_render_state="$WORK/capacity-render-state.json"
printf '{"outcome":"blocked-capacity","reserve_mb":2048,"teardown":{"started_by_run":false,"performed":false,"preserved_volumes":true},"capacity_requirement":{"required_mb":10508,"default_mb":10508,"tei_required_mib":8460,"reserve_mb":2048,"override":false},"capacity_blocked":{"mem_available_kb":5059696,"required_kb":10760192,"reserve_kb":2097152,"tei_required_mib":8460,"shortfall_bytes":5837307904},"chunks":[],"legs":{}}' >"$cap_render_state"
# shellcheck disable=SC2031  # STATE_FILE is set in intentional per-case subshells above and restored for this render fixture
saved_state="$STATE_FILE"
# shellcheck disable=SC2031  # OUT_DIR is set in intentional per-case subshells above and restored for this render fixture
saved_out="$OUT_DIR"
# shellcheck disable=SC2031  # ARTIFACT_FINALIZED is exercised by the per-case finalize fixture and restored here
saved_final="$ARTIFACT_FINALIZED"
STATE_FILE="$cap_render_state"
OUT_DIR="$WORK/capacity-render-out"
mkdir -p "$OUT_DIR"
ARTIFACT_FINALIZED=0
finalize_artifact
cap_render_rc=$?
ARTIFACT_FINALIZED="$saved_final"
STATE_FILE="$saved_state"
OUT_DIR="$saved_out"
if (( cap_render_rc == 0 )) && python3 - "$WORK/capacity-render-out/run.md" <<'PY'
import sys
md = open(sys.argv[1], encoding="utf-8").read()
assert "**blocked-capacity**" in md, md
assert "- host memory required before start: 10508 MiB (TEI 8460 MiB + reserve 2048 MiB)" in md, md
assert "- capacity block before start: MemAvailable 5059696 kB vs required 10760192 kB (shortfall 5837307904 bytes); no stack was started" in md, md
assert "|---|---|---|\n\n- capacity block before start:" in md, md
assert "TEI peak" not in md, md
assert "No journey leg was reached; no leg observations are recorded." in md, md
assert "match=True" not in md, md
assert "started by this run: False" in md, md
assert "started by this run: None" not in md, md
PY
then
  pass 'capacity gate: the rendered run.md states the requirement, ownership and blocked-capacity shortfall without a TEI claim'
else
  failing "#capacity: rendering a blocked-capacity record did not include the capacity fields (rc=$cap_render_rc)"
fi

echo "journey preflight tests: $PASSED passed, $FAILED failed"
(( FAILED == 0 ))
