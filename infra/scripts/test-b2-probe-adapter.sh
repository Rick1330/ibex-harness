#!/usr/bin/env bash
# Prove the probe's memory adapter reaches only the fixed, read-only dev-tool
# path using native `podman exec`, with a stub container CLI on PATH.
#
# A static AST scan cannot prove which verbs the shell adapter invokes. This test
# intercepts every selectable engine (docker, podman, podman-compose), sudo and
# the compose fallback, parses the exact argv the adapter builds, and rejects
# anything else. It also proves:
#
#   * the project comes from COMPOSE_PROJECT_NAME, so a non-default project
#     resolves its own memory container while a default-project sentinel in the
#     same store is never executed;
#   * a wrong project, a wrong store, zero, one and two matching ids, and a
#     failed `podman ps` (including one that already wrote partial stdout) are
#     refused, and the message names the failure;
#   * the shared internal network is read before any exec: a membership that
#     holds only this project proceeds, one holding a foreign project is refused
#     before the exec and names the network and both projects, and a membership
#     or label that cannot be read is refused;
#   * a container attached to more than one network, a resolved container missing
#     from its own network's listing, and a member with no compose project label
#     are each refused with their own message, exit non-zero, issue no exec or
#     other mutating verb and leak no credential; each of those guards is proved
#     load-bearing by removing it from a private copy, which then executes;
#   * a deliberately forbidden mutation (an `exec -e` environment injection, or
#     a compose exec) is still intercepted when the guard is regressed;
#   * a sentinel credential travels only on stdin and never appears in argv, the
#     environment or any log.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/b2-adapter.XXXXXX")"
TMP="$(realpath "$TMP")"

cleanup() {
  rm -rf "$TMP"
}
trap cleanup EXIT

mkdir -p "$TMP/bin" "$TMP/work"
BOOTSTRAP="$(realpath "$TMP/work")"
ARGV_LOG="$TMP/argv.log"
ENV_LOG="$TMP/env.log"
EXEC_LOG="$TMP/exec.log"
FORBIDDEN_LOG="$TMP/forbidden.log"
SENTINEL_LOG="$TMP/sentinel.log"
STDOUT_LOG="$TMP/stdout.log"
STDERR_LOG="$TMP/stderr.log"
SENTINEL_FILE="$TMP/sentinel"
DEFAULT_CID="fixture-memory-container"
for log in "$ARGV_LOG" "$ENV_LOG" "$EXEC_LOG" "$FORBIDDEN_LOG" "$SENTINEL_LOG"; do
  : >"$log"
done
python3 -c 'import secrets; print("sentinel-" + secrets.token_hex(16))' >"$SENTINEL_FILE"
chmod 600 "$SENTINEL_FILE"
SENTINEL="$(cat "$SENTINEL_FILE")"
REQUEST="$(printf '{"method":"POST","path":"/v1/memories","headers":{"Authorization":"Bearer %s","Content-Type":"application/json"},"body":{"agent_id":"00000000-0000-4000-8000-000000000000","content":"x"}}' "$SENTINEL")"
export ARGV_LOG ENV_LOG EXEC_LOG FORBIDDEN_LOG SENTINEL_LOG SENTINEL_FILE DEFAULT_CID

cat >"$TMP/bin/podman" <<'STUB'
#!/usr/bin/env bash
# Record argv and environment, then accept only the exact adapter commands.
set -euo pipefail
env | sort >>"${ENV_LOG:?}"

reject() {
  printf 'REJECTED %s\n' "$*" >>"${FORBIDDEN_LOG:?}"
  exit 64
}

project_ids() {
  local project="$1"
  if [[ "$project" == "ibex-v1-single-node" ]]; then
    printf '%s\n' "$DEFAULT_CID"
  elif [[ "$project" == "${FAKE_PROJECT:-ibex-v1-single-node}" ]]; then
    printf '%s\n' "${FAKE_CID:-$DEFAULT_CID}"
  fi
}

# The selected project and its memory container, as the adapter sees them.
sel_project() {
  printf '%s\n' "${COMPOSE_PROJECT_NAME:-ibex-v1-single-node}"
}

memory_cid() {
  if [[ "$(sel_project)" == "ibex-v1-single-node" ]]; then
    printf '%s\n' "$DEFAULT_CID"
  else
    printf '%s\n' "${FAKE_CID:-$DEFAULT_CID}"
  fi
}

# cid=project pairs. The default membership is this project only; a case adds a
# foreign container with MEMBERS_MODE=foreign.
label_map() {
  local sel mem
  sel="$(sel_project)"
  mem="$(memory_cid)"
  printf '%s=%s\n%s=%s\nforeign-memory-container=%s\n' \
    "$mem" "$sel" "${mem}-postgres" "$sel" "${FOREIGN_PROJECT:-other-install-project}"
}

label_of() {
  local cid="$1" line
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    if [[ "${line%%=*}" == "$cid" ]]; then
      printf '%s\n' "${line#*=}"
      return 0
    fi
  done <<<"$(label_map)"
  printf '\n'
}

case "${1:-}" in
  info)
    [[ "$#" -eq 3 && "$2" == "--format" && "$3" == '{{.Host.Security.Rootless}}' ]] || reject "$@"
    printf 'info --format {{.Host.Security.Rootless}}\n' >>"${ARGV_LOG:?}"
    printf 'false\n'
    ;;
  ps)
    if [[ "${2:-}" == "-a" ]]; then
      # Exactly: ps -a --filter network=<net> --format {{.ID}}. The shared-network
      # membership read; it stays read-only.
      [[ "$#" -eq 6 ]] || reject "$@"
      [[ "$3" == "--filter" && "$4" == network=* ]] || reject "$@"
      [[ "$5" == "--format" && "$6" == "{{.ID}}" ]] || reject "$@"
      printf 'ps -a --filter network=%s --format {{.ID}}\n' "${4#network=}" >>"${ARGV_LOG:?}"
      case "${MEMBERS_MODE:-own}" in
        own) printf '%s\n%s\n' "$(memory_cid)" "$(memory_cid)-postgres" ;;
        absent) printf '%s\n' "$(memory_cid)-postgres" ;;
        foreign)
          printf '%s\n%s\n%s\n' "$(memory_cid)" "$(memory_cid)-postgres" foreign-memory-container
          ;;
        fail) printf 'Error: unable to connect to the Podman store\n' >&2; exit 1 ;;
        *) reject "$@" ;;
      esac
      exit 0
    fi
    [[ "$#" -eq 7 ]] || reject "$@"
    [[ "$2" == "--filter" && "$3" == label=com.docker.compose.project=* ]] || reject "$@"
    project="${3#label=com.docker.compose.project=}"
    [[ "$4" == "--filter" && "$5" == "label=com.docker.compose.service=memory" ]] || reject "$@"
    [[ "$6" == "--format" && "$7" == "{{.ID}}" ]] || reject "$@"
    printf 'ps --filter label=com.docker.compose.project=%s --filter label=com.docker.compose.service=memory --format {{.ID}}\n' "$project" >>"${ARGV_LOG:?}"
    mapfile -t ids < <(project_ids "$project")
    case "${PS_MODE:-single}" in
      single)
        if (( ${#ids[@]} > 0 )); then
          printf '%s\n' "${ids[@]}"
        fi
        ;;
      zero) : ;;
      two) printf '%s\n%s\n' "${ids[0]:-$DEFAULT_CID}" "${ids[1]:-second-${FAKE_CID:-$DEFAULT_CID}}" ;;
      fail-empty) printf 'Error: unable to connect to the Podman store\n' >&2; exit 1 ;;
      fail-partial)
        printf '%s\n' "${ids[0]:-${FAKE_CID:-$DEFAULT_CID}}"
        printf 'Error: truncated read from the store\n' >&2
        exit 1
        ;;
      *) reject "$@" ;;
    esac
    ;;
  inspect)
    # Two exact read-only forms: the container's network names, and one
    # container's com.docker.compose.project label.
    [[ "$#" -eq 4 && "$2" == "--format" ]] || reject "$@"
    case "$3" in
      '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{"\n"}}{{end}}')
        case "${NETWORK_MODE:-ok}" in
          ok | two) : ;;
          empty)
            printf 'inspect network %s\n' "$4" >>"${ARGV_LOG:?}"
            exit 0
            ;;
          fail) printf 'Error: no such container\n' >&2; exit 125 ;;
          *) reject "$@" ;;
        esac
        printf 'inspect network %s\n' "$4" >>"${ARGV_LOG:?}"
        if [[ "${NETWORK_MODE:-ok}" == two ]]; then
          # The container carries a second network as well; the adapter resolves
          # exactly one, so this reaches that refusal.
          printf '%s\n%s\n' "${NETWORK:-ibex-v1-single-node-internal}" secondary-network
        else
          printf '%s\n' "${NETWORK:-ibex-v1-single-node-internal}"
        fi
        ;;
      '{{index .Config.Labels "com.docker.compose.project"}}')
        case "${LABEL_MODE:-ok}" in
          ok) : ;;
          empty)
            # A container with no compose project label in its Config.Labels.
            printf 'inspect project-label %s\n' "$4" >>"${ARGV_LOG:?}"
            exit 0
            ;;
          fail) printf 'Error: no such container\n' >&2; exit 125 ;;
          *) reject "$@" ;;
        esac
        printf 'inspect project-label %s\n' "$4" >>"${ARGV_LOG:?}"
        label_of "$4"
        ;;
      *) reject "$@" ;;
    esac
    ;;
  exec)
    # Exactly: exec -i <cid> python -c <fixed-client>. Any -e/--env flag shifts
    # the argv and is rejected, so a service environment cannot enter the call.
    [[ "$#" -eq 6 ]] || reject "$@"
    [[ "$2" == "-i" && "$4" == "python" && "$5" == "-c" ]] || reject "$@"
    cid="$3"
    if [[ "$cid" == -* ]]; then
      reject "$@"
    fi
    if [[ "$cid" == "$DEFAULT_CID" ]]; then
      printf 'default-sentinel-exec\n' >>"${SENTINEL_LOG:?}"
    fi
    printf 'exec %s python -c <fixed-client>\n' "$cid" >>"${ARGV_LOG:?}"
    request="$(cat)"
    if printf '%s' "$request" | grep -q '"Authorization"'; then
      printf '<auth-header-on-stdin>\n' >>"${EXEC_LOG:?}"
    fi
    printf '{"status":200,"headers":{},"json":{"data":{"ok":true}}}\n'
    ;;
  network)
    # The pre-exec existence check for the resolved network. `ok` is a live
    # network; `absent` is Podman's authoritative not-found diagnostic; `fail`
    # is any other store failure, which is not absence.
    [[ "$#" -eq 3 && "$2" == "inspect" ]] || reject "$@"
    printf 'network inspect %s\n' "$3" >>"${ARGV_LOG:?}"
    case "${NETWORK_INSPECT_MODE:-ok}" in
      ok) printf '{"name":"%s"}\n' "$3" ;;
      absent)
        printf 'Error: network %s: unable to find network with name or ID %s: network not found\n' "$3" "$3" >&2
        exit 125 ;;
      fail) printf 'Error: unable to connect to the Podman store\n' >&2; exit 1 ;;
      *) reject "$@" ;;
    esac
    ;;
  compose)
    # `runtime()` probes `podman compose version` to pick the front-end. Answer
    # that one form successfully and silently; any other compose call is a
    # forbidden path.
    if [[ "$#" -eq 2 && "$2" == "version" ]]; then
      exit 0
    fi
    reject "$@"
    ;;
  *)
    reject "$@"
    ;;
esac
STUB
chmod +x "$TMP/bin/podman"

cat >"$TMP/bin/docker" <<'STUB'
#!/usr/bin/env bash
# `runtime()` may resolve Docker when IBEX_RUNTIME selects it. Only
# `compose version` is answered, and silently, so the adapter reaches its own
# refusal. Every other Docker invocation remains a forbidden path.
if [[ "${1:-}" == "compose" && "${2:-}" == "version" ]]; then
  exit 0
fi
printf 'REJECTED %s %s\n' "$(basename "$0")" "$*" >>"${FORBIDDEN_LOG:?}"
exit 64
STUB
chmod +x "$TMP/bin/docker"

cat >"$TMP/bin/podman-compose" <<'STUB'
#!/usr/bin/env bash
printf 'REJECTED %s %s\n' "$(basename "$0")" "$*" >>"${FORBIDDEN_LOG:?}"
exit 64
STUB
chmod +x "$TMP/bin/podman-compose"

cat >"$TMP/bin/sudo" <<'STUB'
#!/usr/bin/env bash
printf 'REJECTED sudo %s\n' "$*" >>"${FORBIDDEN_LOG:?}"
exit 64
STUB
chmod +x "$TMP/bin/sudo"

fail() {
  printf '%s\n' "$*" >&2
  exit 1
}

reset_logs() {
  for log in "$ARGV_LOG" "$ENV_LOG" "$EXEC_LOG" "$FORBIDDEN_LOG" "$SENTINEL_LOG" "$STDOUT_LOG" "$STDERR_LOG"; do
    : >"$log"
  done
}

assert_line() {
  grep -qxF "$2" "$1" || fail "missing [$2] in $1: $(cat "$1")"
}

assert_no_exec() {
  if grep -q '^exec ' "$ARGV_LOG"; then
    fail "the adapter executed a container after the container resolution failed: $(cat "$ARGV_LOG")"
  fi
}

# The refusal branches must not mutate anything either: a refusal that already
# ran a verb would be a different bug than the one each case names.
assert_no_mutation() {
  if grep -Eq '^(run|start|stop|rm|kill|create|exec) ' "$ARGV_LOG"; then
    fail "a refusal issued a mutating verb: $(cat "$ARGV_LOG")"
  fi
}

# A mutating verb is rejected by the stub before it can be logged as argv, so it
# lands in the forbidden log instead. Without this check a refusal that tried one
# would leave the argv log clean and pass.
assert_no_forbidden_engine() {
  if [[ -s "$FORBIDDEN_LOG" ]]; then
    fail "the adapter reached a forbidden engine, sudo or compose path: $(cat "$FORBIDDEN_LOG")"
  fi
}

# The membership is read before anything is executed, so a refusal can never sit
# behind an exec in the log.
assert_exec_after_membership() {
  local members_line exec_line
  members_line="$(grep -n '^ps -a --filter network=' "$ARGV_LOG" | head -n1 | cut -d: -f1)"
  exec_line="$(grep -n '^exec ' "$ARGV_LOG" | head -n1 | cut -d: -f1)"
  [[ -n "$members_line" && -n "$exec_line" ]] ||
    fail "the membership read or the exec is missing: $(cat "$ARGV_LOG")"
  (( members_line < exec_line )) ||
    fail "the adapter exec'd before reading the network membership: $(cat "$ARGV_LOG")"
}

assert_rejected_message() {
  grep -Fq "$1" "$STDERR_LOG" || fail "expected [$1] in the refusal message: $(cat "$STDERR_LOG")"
}

assert_no_secret() {
  local log
  for log in "$ARGV_LOG" "$ENV_LOG" "$EXEC_LOG" "$FORBIDDEN_LOG" "$STDOUT_LOG" "$STDERR_LOG"; do
    if grep -Fq "$SENTINEL" "$log"; then
      fail "the sentinel credential leaked into $log"
    fi
  done
}

run_adapter() {
  local _name="$1"
  shift
  reset_logs
  set +e
  env -u COMPOSE_PROJECT_NAME IBEX_RUNTIME=podman "$@" \
    PATH="$TMP/bin:$PATH" TMPDIR="$TMP" IBEX_PODMAN_SUDO=0 \
    IBEX_V1_BOOTSTRAP_DIR="$BOOTSTRAP" \
    bash "$ROOT/infra/scripts/dev-tool.sh" v1 memory-http \
    <<<"$REQUEST" >"$STDOUT_LOG" 2>"$STDERR_LOG"
  RC=$?
  set -e
}

# negative_control NAME BEFORE AFTER [ASSIGNMENT...] runs the same scenario as
# run_adapter against a private copy of the adapter with one guard replaced. The
# copy gets a minimal checkout of its own: its own root, the manifest, the
# bootstrap library and the fixed client, so the copy's ROOT_DIR resolves inside
# $TMP and every engine is still the stub on PATH. A case that refuses because
# of something other than the guard under test would still refuse here; a case
# that executes proves the guard is what stopped it. BEFORE must occur exactly
# once, so a renamed or duplicated guard fails the control instead of silently
# removing nothing.
negative_control() {
  local name="$1" before="$2" after="$3"
  shift 3
  local copy_root="$TMP/negative-$name"
  local copy="$copy_root/infra/scripts/dev-tool.sh"
  mkdir -p "$copy_root/infra/scripts/lib" "$copy_root/infra/scripts/probes"
  python3 - "$ROOT/infra/scripts/dev-tool.sh" "$copy" "$before" "$after" <<'PY'
import sys

source, target, before, after = sys.argv[1:5]
with open(source, encoding="utf-8") as handle:
    text = handle.read()
found = text.count(before)
if found != 1:
    sys.stderr.write(f"expected exactly one occurrence of {before!r}, found {found}\n")
    sys.exit(1)
with open(target, "w", encoding="utf-8") as handle:
    handle.write(text.replace(before, after, 1))
PY
  cp "$ROOT/infra/tool-versions.conf" "$copy_root/infra/tool-versions.conf"
  cp "$ROOT/infra/scripts/lib/v1-bootstrap-dir.sh" "$copy_root/infra/scripts/lib/v1-bootstrap-dir.sh"
  cp "$ROOT/infra/scripts/probes/b2_memory_client.py" "$copy_root/infra/scripts/probes/b2_memory_client.py"
  reset_logs
  set +e
  env -u COMPOSE_PROJECT_NAME IBEX_RUNTIME=podman "$@" \
    PATH="$TMP/bin:$PATH" TMPDIR="$TMP" IBEX_PODMAN_SUDO=0 \
    IBEX_V1_BOOTSTRAP_DIR="$BOOTSTRAP" \
    bash "$copy" v1 memory-http \
    <<<"$REQUEST" >"$STDOUT_LOG" 2>"$STDERR_LOG"
  RC=$?
  set -e
  (( RC == 0 )) ||
    fail "the $name negative control still refused with its guard removed: $(cat "$STDERR_LOG")"
  grep -q '"status":200' "$STDOUT_LOG" ||
    fail "the $name negative control produced no envelope with its guard removed"
  assert_line "$ARGV_LOG" 'exec alt-memory python -c <fixed-client>'
  assert_line "$EXEC_LOG" '<auth-header-on-stdin>'
  assert_no_secret
}

# 1. The legitimate path through the tracked client: default project, native
#    podman exec, request (with its bearer header) on stdin.
reset_logs
set +e
env -u COMPOSE_PROJECT_NAME \
  ARGV_LOG="$ARGV_LOG" ENV_LOG="$ENV_LOG" EXEC_LOG="$EXEC_LOG" \
  FORBIDDEN_LOG="$FORBIDDEN_LOG" SENTINEL_LOG="$SENTINEL_LOG" \
  SENTINEL_FILE="$SENTINEL_FILE" DEFAULT_CID="$DEFAULT_CID" \
  FAKE_PROJECT=ibex-v1-single-node FAKE_CID="$DEFAULT_CID" PS_MODE=single \
  PATH="$TMP/bin:$PATH" TMPDIR="$TMP" \
  IBEX_PODMAN_SUDO=0 IBEX_RUNTIME=podman IBEX_V1_BOOTSTRAP_DIR="$BOOTSTRAP" \
  PYTHONPATH="$ROOT/infra/scripts/probes" \
  python3 - <<'PY'
import os
import sys

from b2_probe import MemoryTransport

with open(os.environ["SENTINEL_FILE"], encoding="utf-8") as handle:
    sentinel = handle.read().strip()

try:
    transport = MemoryTransport(timeout_seconds=5.0)
    response = transport.call(
        "POST",
        "/v1/memories",
        headers={"Authorization": f"Bearer {sentinel}", "Content-Type": "application/json"},
        body={"agent_id": "00000000-0000-4000-8000-000000000000", "content": "x"},
    )
except Exception as exc:  # noqa: BLE001 - report the failure, do not hide it
    print(f"adapter call failed: {type(exc).__name__}: {exc}", file=sys.stderr)
    sys.exit(1)
if response.status != 200:
    print(f"unexpected adapter status: {response.status}", file=sys.stderr)
    sys.exit(1)
print("ADAPTER_OK")
PY
rc=$?
set -e
(( rc == 0 )) || fail "the tracked client could not reach the adapter"
if [[ -s "$FORBIDDEN_LOG" ]]; then
  fail "the adapter reached a forbidden engine, sudo or compose path: $(cat "$FORBIDDEN_LOG")"
fi
assert_line "$ARGV_LOG" 'ps --filter label=com.docker.compose.project=ibex-v1-single-node --filter label=com.docker.compose.service=memory --format {{.ID}}'
assert_line "$ARGV_LOG" 'exec fixture-memory-container python -c <fixed-client>'
assert_line "$EXEC_LOG" '<auth-header-on-stdin>'
assert_exec_after_membership
if grep -Eq '(^| )compose( |$)|--env|(^| )-e( |$)|(^| )docker( |$)' "$ARGV_LOG"; then
  fail "argv carried a forbidden compose/env/docker token: $(cat "$ARGV_LOG")"
fi
assert_no_secret

# 2. A non-default project resolves its own container. The default-project
#    sentinel exists in the same store but must never be executed.
run_adapter "non-default project" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=single
(( RC == 0 )) || fail "the non-default project did not resolve its memory container: $(cat "$STDERR_LOG")"
grep -q '"status":200' "$STDOUT_LOG" || fail "the non-default project produced no envelope"
assert_line "$ARGV_LOG" 'ps --filter label=com.docker.compose.project=c2b-alt-project --filter label=com.docker.compose.service=memory --format {{.ID}}'
assert_line "$ARGV_LOG" 'exec alt-memory python -c <fixed-client>'
if [[ -s "$SENTINEL_LOG" ]]; then
  fail "the default-project sentinel container was executed by a non-default project"
fi
if grep -q 'project=ibex-v1-single-node' "$ARGV_LOG"; then
  fail "a non-default project run queried the default project"
fi
assert_no_secret

# 3. A wrong project is refused: the label is never broadened and the default
#    project is never tried as a fallback.
run_adapter "wrong project" \
  COMPOSE_PROJECT_NAME=c2b-wrong-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=single
(( RC != 0 )) || fail "a wrong project was not refused"
assert_rejected_message 'cannot resolve exactly one memory container in project c2b-wrong-project (found 0)'
assert_no_exec
assert_no_secret

# 4. A wrong store is refused: the project exists only in the other store, so the
#    selected store sees no container and the adapter does not fall back.
run_adapter "wrong store" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=zero
(( RC != 0 )) || fail "a wrong store was not refused"
assert_rejected_message 'cannot resolve exactly one memory container in project c2b-alt-project (found 0)'
assert_no_exec
assert_no_secret

# 5. Exactly zero newline-separated ids is refused.
run_adapter "zero ids" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=zero
(( RC != 0 )) || fail "zero ids was not refused"
assert_rejected_message '(found 0)'
assert_no_exec

# 6. Two newline-separated ids are refused, even though the first line alone
#    would have satisfied a single-line read.
run_adapter "two ids" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=two
(( RC != 0 )) || fail "two ids was not refused"
assert_rejected_message '(found 2)'
assert_no_exec
assert_no_secret

# 7. A failed `podman ps` with empty stdout is an inspection failure, not an
#    absence, and the message names the failure.
run_adapter "failed ps, empty stdout" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=fail-empty
(( RC != 0 )) || fail "a failed podman ps with empty stdout was not refused"
assert_rejected_message 'podman ps failed (exit 1)'
assert_no_exec
assert_no_secret

# 8. A failed `podman ps` that already wrote partial stdout is still an
#    inspection failure: the partial id is never executed.
run_adapter "failed ps, partial stdout" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=fail-partial
(( RC != 0 )) || fail "a failed podman ps with partial stdout was not refused"
assert_rejected_message 'podman ps failed (exit 1)'
assert_no_exec
assert_no_secret

# 9. The guard cannot be the only defence: every mutating engine verb, the sudo
#    path and the compose fallback is intercepted by the stub even when an
#    "allow" switch is set, as if the guard in the adapter had regressed.
forbidden_probe() {
  local label="$1"
  shift
  if PATH="$TMP/bin:$PATH" IBEX_ALLOW_SERVICE_ENV=1 "$@" >/dev/null 2>&1; then
    fail "a forbidden $label invocation was not intercepted: $*"
  fi
}

forbidden_probe "exec -e" "$TMP/bin/podman" exec -i fixture-memory-container -e IBEX_SECRET=leak python -c x
forbidden_probe "compose exec" "$TMP/bin/podman" compose exec -T memory python -c x
forbidden_probe "run" "$TMP/bin/podman" run --rm image
forbidden_probe "start" "$TMP/bin/podman" start fixture-memory-container
forbidden_probe "stop" "$TMP/bin/podman" stop fixture-memory-container
forbidden_probe "rm" "$TMP/bin/podman" rm -f fixture-memory-container
forbidden_probe "docker fallback" "$TMP/bin/docker" run image
forbidden_probe "podman-compose fallback" "$TMP/bin/podman-compose" up
forbidden_probe "sudo path" "$TMP/bin/sudo" -n podman ps
if ! grep -q '^REJECTED ' "$FORBIDDEN_LOG"; then
  fail "the forbidden-mutation probe left no rejection record"
fi

# 10. The shared internal network carries only this project's containers, so the
#     read proves isolation and the adapter proceeds to the single exec, after
#     the membership reads.
run_adapter "own network membership" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=single
(( RC == 0 )) || fail "an own-project network membership was not accepted: $(cat "$STDERR_LOG")"
grep -q '"status":200' "$STDOUT_LOG" || fail "the own-project membership run produced no envelope"
assert_line "$ARGV_LOG" 'inspect network alt-memory'
assert_line "$ARGV_LOG" 'ps -a --filter network=ibex-v1-single-node-internal --format {{.ID}}'
assert_line "$ARGV_LOG" 'inspect project-label alt-memory'
assert_line "$ARGV_LOG" 'inspect project-label alt-memory-postgres'
assert_line "$ARGV_LOG" 'exec alt-memory python -c <fixed-client>'
assert_exec_after_membership
assert_no_secret

# 11. A foreign project is attached to the same shared network: the adapter
#     refuses before any exec, names the network and both projects, and issues no
#     mutating verb. An exec here could read or write that installation's data.
run_adapter "foreign project on the shared network" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single MEMBERS_MODE=foreign
(( RC != 0 )) || fail "a foreign project on the shared network was not refused"
assert_rejected_message 'network ibex-v1-single-node-internal'
assert_rejected_message 'other-install-project'
assert_rejected_message 'refusing to exec in project c2b-alt-project'
assert_no_exec
assert_no_mutation
if [[ -s "$FORBIDDEN_LOG" ]]; then
  fail "the foreign-membership refusal reached a forbidden engine, sudo or compose path: $(cat "$FORBIDDEN_LOG")"
fi
assert_no_secret
printf 'refused (foreign project): %s\n' "$(cat "$STDERR_LOG")"

# 12. Membership that cannot be read is not proof of isolation: a failed or empty
#     network read, a failed membership read and a failed label read all refuse
#     before any exec.
run_adapter "unreadable network" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single NETWORK_MODE=fail
(( RC != 0 )) || fail "an unreadable container network was not refused"
assert_rejected_message 'cannot read the network of the memory container alt-memory in project c2b-alt-project: podman inspect failed (exit 125)'
assert_no_exec
assert_no_secret

run_adapter "network listed no name" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single NETWORK_MODE=empty
(( RC != 0 )) || fail "a container with no readable network was not refused"
assert_rejected_message 'cannot resolve exactly one network for the memory container alt-memory in project c2b-alt-project (found 0)'
assert_no_exec
assert_no_secret

run_adapter "unreadable membership" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single MEMBERS_MODE=fail
(( RC != 0 )) || fail "an unreadable network membership was not refused"
assert_rejected_message 'cannot list the containers attached to network ibex-v1-single-node-internal for project c2b-alt-project: podman ps failed (exit 1)'
assert_no_exec
assert_no_secret

run_adapter "unreadable label" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single LABEL_MODE=fail
(( RC != 0 )) || fail "an unreadable project label was not refused"
assert_rejected_message 'cannot read the project label of container alt-memory on network ibex-v1-single-node-internal: podman inspect failed (exit 125)'
assert_no_exec
assert_no_secret

# 12a. The resolved network is authoritatively absent: nothing can be attached
#      to it, so the membership read is skipped and the single exec proceeds.
run_adapter "absent network" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single NETWORK_INSPECT_MODE=absent
(( RC == 0 )) || fail "an authoritatively absent network did not proceed: $(cat "$STDERR_LOG")"
grep -q '"status":200' "$STDOUT_LOG" || fail "the absent-network run produced no envelope"
assert_line "$ARGV_LOG" 'network inspect ibex-v1-single-node-internal'
assert_line "$ARGV_LOG" 'exec alt-memory python -c <fixed-client>'
if grep -q '^ps -a --filter network=' "$ARGV_LOG"; then
  fail "an absent network still read a membership that cannot exist: $(cat "$ARGV_LOG")"
fi
assert_no_secret

# 12b. A network inspect that fails for any other reason is not absence: the
#      adapter stops, names the network and the failure, and runs no exec.
run_adapter "network inspect failure" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single NETWORK_INSPECT_MODE=fail
(( RC != 0 )) || fail "an unrelated network inspect failure was not refused"
assert_rejected_message 'cannot inspect network ibex-v1-single-node-internal for project c2b-alt-project'
assert_rejected_message 'podman network inspect failed (exit 1)'
assert_no_exec
assert_no_mutation
if grep -q '^ps -a --filter network=' "$ARGV_LOG"; then
  fail "an inspection failure still read a membership: $(cat "$ARGV_LOG")"
fi
assert_no_secret

# 12c. A Docker-selected runtime is refused before any engine call: this
#      adapter addresses the podman store, and the refusal names the constraint.
run_adapter "docker runtime" \
  IBEX_RUNTIME=docker COMPOSE_PROJECT_NAME=c2b-alt-project \
  FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory PS_MODE=single
(( RC != 0 )) || fail "a Docker-selected runtime was not refused"
assert_rejected_message 'Podman-only'
assert_rejected_message 'docker runtime'
assert_no_exec
if grep -Eq '^(ps|inspect|network) ' "$ARGV_LOG"; then
  fail "a Docker-selected runtime reached an engine read: $(cat "$ARGV_LOG")"
fi
assert_no_forbidden_engine
assert_no_secret

# 13. A container attached to more than one network is not resolvable to the one
#     shared network, so the adapter refuses instead of picking the first name.
run_adapter "container on two networks" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single NETWORK_MODE=two
(( RC != 0 )) || fail "a container attached to two networks was not refused"
assert_rejected_message 'cannot resolve exactly one network for the memory container alt-memory in project c2b-alt-project (found 2)'
assert_no_exec
assert_no_mutation
assert_no_forbidden_engine
if grep -q '^ps -a --filter network=' "$ARGV_LOG"; then
  fail "a container with two networks was inspected by membership: $(cat "$ARGV_LOG")"
fi
assert_no_secret
printf 'refused (two networks): %s\n' "$(cat "$STDERR_LOG")"

# 14. The resolved container is missing from its own network's membership, so the
#     listing cannot have been read completely; no label is read for a member
#     that may not be the target, and nothing is executed.
run_adapter "container absent from its network listing" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single MEMBERS_MODE=absent
(( RC != 0 )) || fail "a container absent from the network listing was not refused"
assert_rejected_message 'the memory container alt-memory is not listed on network ibex-v1-single-node-internal: refusing to exec in project c2b-alt-project'
assert_no_exec
assert_no_mutation
assert_no_forbidden_engine
if grep -q '^inspect project-label ' "$ARGV_LOG"; then
  fail "the adapter read a label after the target was missing from the listing: $(cat "$ARGV_LOG")"
fi
assert_no_secret
printf 'refused (absent from listing): %s\n' "$(cat "$STDERR_LOG")"

# 15. A member carries no compose project label, so its project is unknown and
#     cannot be proven to be this one; an unlabelled container is refused rather
#     than treated as absent.
run_adapter "member without a project label" \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single LABEL_MODE=empty
(( RC != 0 )) || fail "a member with no project label was not refused"
assert_rejected_message 'container alt-memory on network ibex-v1-single-node-internal carries no com.docker.compose.project label, so its project is unknown: refusing to exec in project c2b-alt-project'
assert_no_exec
assert_no_mutation
assert_no_forbidden_engine
assert_no_secret
printf 'refused (no project label): %s\n' "$(cat "$STDERR_LOG")"

# 16. Each of those refusals is load-bearing: with only that guard replaced in a
#     private copy, the same scenario proceeds and executes. A guard that never
#     decided anything would leave the copy refusing and fail here.
# The guard texts below are literals matched against the adapter source, not
# expressions to expand, so each call disables SC2016 for that reason.
# shellcheck disable=SC2016
negative_control two-networks \
  'if (( ${#network_list[@]} != 1 )); then' 'if (( 0 )); then' \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single NETWORK_MODE=two
printf 'negative control (two networks): guard removed, run proceeded and execd\n'

# shellcheck disable=SC2016
negative_control absent-from-listing \
  'if ! printf '\''%s\n'\'' "${members_list[@]}" | grep -qxF "${id_list[0]}"; then' 'if false; then' \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single MEMBERS_MODE=absent
printf 'negative control (absent from listing): guard removed, run proceeded and execd\n'

# shellcheck disable=SC2016
negative_control no-project-label \
  'if [[ -z "$label" ]]; then' 'if false; then' \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single LABEL_MODE=empty
printf 'negative control (no project label): guard removed, run proceeded and execd\n'

# Case 11's refusal is load-bearing too: with only the foreign-membership guard
# replaced in a private copy, the same scenario (a foreign project attached to
# the shared network) proceeds and execs. A guard that never decided anything
# would leave the copy refusing and fail here.
# shellcheck disable=SC2016
negative_control foreign-project \
  'if [[ -n "$foreign" ]]; then' 'if false; then' \
  COMPOSE_PROJECT_NAME=c2b-alt-project FAKE_PROJECT=c2b-alt-project FAKE_CID=alt-memory \
  PS_MODE=single MEMBERS_MODE=foreign
printf 'negative control (foreign project): guard removed, run proceeded and execd\n'

echo "b2 probe adapter guard: PASS"
