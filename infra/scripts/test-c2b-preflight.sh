#!/usr/bin/env bash
# Prove the C2B runbook's preflight refuses to start unless the container engine
# authoritatively reports the pinned shared network absent.
#
# engineering/DEPLOYMENT.md is the operator procedure, and its preflight is the
# only guard that stops a second run from adopting an install it does not own.
# Nothing executed it: an edit that treated any inspect failure as "absent" — a
# fail-open — turned no test red. This test extracts the block between the
# documented `c2b-preflight:start` and `c2b-preflight:end` markers and runs those
# exact lines, so the text an operator copies is the text that is exercised.
#
# It supplies, with no container engine, network, or checkout state:
#
#   * a `dev-tool.sh v1 engine` shim, so the block resolves $ENGINE the way the
#     procedure says it must (through dev-tool, not a bare `podman`);
#   * a stub $ENGINE on PATH that answers the read-only probes the preflight
#     makes, and answers `network inspect` in three modes: present (success with
#     a listing), absent (the store's own not-found diagnostic), and error (a
#     permission/daemon diagnostic that is not absence);
#   * a `make` shim that records every target, so `v1-up` is the start marker and
#     a refusal that still started anything is visible.
#
# The assertions are the three decisions the preflight makes:
#
#   * present → non-zero, names the network, and v1-up is never reached;
#   * absent  → zero, and v1-up is reached (nothing else could prove it started);
#   * error   → non-zero, a single sanitized line (the engine's newlines are
#     collapsed, so a multi-line diagnostic cannot inject its own line into the
#     operator's log), and v1-up is never reached.
#
# Two built-in negative controls mutate a private copy of the extracted block:
# with only the "network exists" refusal removed, or with both fail-closed
# inspect refusals removed, the copy starts. That proves those refusals, and not
# a later accident, are what stop the run — the same red-on-mutation signal a
# reviewer checks by hand.
#
# The second half guards the record block between the documented
# `c2b-record:start` and `c2b-record:end` markers: the observed-image inventory,
# the probe run, and the archive beside the reported run.json. It is executed as
# written, with a stub $ENGINE and a stub probe, for the three outcomes that
# matter to an operator:
#
#   * inventory listing fails → refuse, run the project-scoped `down -v`, and
#     remove $STATE (both PATs) and $BOOTSTRAP: a refusal after both tenants
#     exist must not strand an install or a credential. A failing `down -v` must
#     still reach the credential removal and print the command to finish by hand;
#   * complete → the six preparation records land beside the reported run.json
#     (never one directory up), mode 600, one inventory row per container;
#   * probe exit 2 → an input error reports no evidence path, nothing is
#     archived, and the block still returns 0 so the operator reaches teardown.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DOC="$ROOT/engineering/DEPLOYMENT.md"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/c2b-preflight.XXXXXX")"
TMP="$(realpath "$TMP")"

cleanup() {
  rm -rf "$TMP"
}
trap cleanup EXIT

RUN="$TMP/run"
BLOCK="$TMP/preflight.sh"
ENGINE_LOG="$TMP/engine.log"
MAKE_LOG="$TMP/make.log"
STDOUT_LOG="$TMP/stdout.log"
STDERR_LOG="$TMP/stderr.log"
PY_LOG="$TMP/python.log"
PROBE_MARKER="$TMP/probe.started"
RECORD_BLOCK="$TMP/record.sh"
PROJECT="c2b-preflight-fixture"
ENGINE_NAME="stub-engine"

mkdir -p "$TMP/bin" "$RUN/infra/scripts" "$TMP/home"

fail() {
  printf '%s\n' "$*" >&2
  exit 1
}

reset_logs() {
  : >"$ENGINE_LOG"
  : >"$MAKE_LOG"
  : >"$STDOUT_LOG"
  : >"$STDERR_LOG"
  : >"$PY_LOG"
}

assert_line() {
  grep -qxF "$2" "$1" || fail "missing [$2] in $1: $(cat "$1")"
}

assert_empty() {
  if [[ -s "$1" ]]; then
    fail "expected $1 to be empty, found: $(cat "$1")"
  fi
}

assert_message() {
  grep -Fq -- "$1" "$STDERR_LOG" || fail "expected [$1] in the refusal message: $(cat "$STDERR_LOG")"
}

# 1. Extract the documented block. Exactly one start and one end marker, and the
#    boundaries themselves are pinned: a moved marker would otherwise hand the
#    test a different set of lines and quietly stop covering the preflight.
starts="$(grep -c '^# c2b-preflight:start' "$DOC" || true)"
ends="$(grep -c '^# c2b-preflight:end' "$DOC" || true)"
(( starts == 1 )) || fail "expected exactly one '# c2b-preflight:start' marker in $DOC, found $starts"
(( ends == 1 )) || fail "expected exactly one '# c2b-preflight:end' marker in $DOC, found $ends"
awk '
  /^# c2b-preflight:start/ { inside = 1; next }
  /^# c2b-preflight:end/ { inside = 0; next }
  inside { print }
' "$DOC" >"$BLOCK"
[[ "$(head -n1 "$BLOCK")" == "set -euo pipefail" ]] ||
  fail "the extracted block does not begin with 'set -euo pipefail': $(head -n1 "$BLOCK")"
[[ "$(tail -n1 "$BLOCK")" == "make v1-up" ]] ||
  fail "the extracted block does not end at the start command: $(tail -n1 "$BLOCK")"
# shellcheck disable=SC2016
grep -q '\$ENGINE network inspect "\$SHARED_NETWORK"' "$BLOCK" ||
  fail "the extracted block no longer inspects the shared network through \$ENGINE"
printf 'extracted %s lines of preflight from engineering/DEPLOYMENT.md\n' "$(wc -l <"$BLOCK")"

# 2. A stub checkout: the block insists its cwd is $CHECKOUT, records the source
#    commit, and creates a private state directory. The temp repo keeps `git` real
#    and offline; no .env, secret or credential in the checkout is read or written.
git -C "$RUN" init -q
git -C "$RUN" -c user.name=c2b-preflight-test -c user.email=preflight@example.invalid \
  -c commit.gpgsign=false commit -q --allow-empty -m fixture

cat >"$RUN/infra/scripts/dev-tool.sh" <<'STUB'
#!/usr/bin/env bash
# The preflight resolves the engine exactly this way. Answer only that form, so a
# preflight that started calling the engine directly is caught rather than
# satisfied by a shim that answers everything.
if [[ "$#" -eq 2 && "$1" == "v1" && "$2" == "engine" ]]; then
  printf '%s\n' "${STUB_ENGINE_NAME:?}"
  exit 0
fi
printf 'REJECTED dev-tool %s\n' "$*" >&2
exit 64
STUB
chmod +x "$RUN/infra/scripts/dev-tool.sh"

cat >"$TMP/bin/$ENGINE_NAME" <<'STUB'
#!/usr/bin/env bash
# The engine the preflight resolves. Record argv, answer only the read-only
# probes the preflight makes, and answer `network inspect` by NETWORK_MODE.
set -uo pipefail
printf '%s\n' "$*" >>"${ENGINE_LOG:?}"
case "${1:-}" in
  ps)
    # `ps -aq --filter label=com.docker.compose.project=...` (preflight) and
    # `ps -a --filter network=... --format {{.ID}}` (the re-check). Both are
    # read-only and both answer "nothing here"; the re-check only runs when the
    # network exists, and an empty membership then adds no foreign project.
    exit 0
    ;;
  volume)
    # `volume ls -q --filter label=...`: no volume of this project exists.
    exit 0
    ;;
  network)
    if [[ "${2:-}" == "inspect" && "$#" -eq 3 ]]; then
      case "${NETWORK_MODE:?}" in
        present)
          printf '[{"name":"%s","id":"fixture"}\n]\n' "$3"
          exit 0
          ;;
        absent)
          printf 'Error: network %s: unable to find network with name or ID %s: network not found\n' \
            "$3" "$3" >&2
          exit 125
          ;;
        error)
          # Two lines and an engine-internal path: not absence, so the preflight
          # must refuse, and the detail it prints must stay on one line.
          printf 'Error: read unix /run/podman/podman.sock: connect: permission denied\n' >&2
          printf 'Error: cannot connect to the Podman store\n' >&2
          exit 125
          ;;
        *) printf 'REJECTED network mode %s\n' "${NETWORK_MODE}" >&2; exit 64 ;;
      esac
    fi
    ;;
esac
printf 'REJECTED engine %s\n' "$*" >&2
exit 64
STUB
chmod +x "$TMP/bin/$ENGINE_NAME"

cat >"$TMP/bin/make" <<'STUB'
#!/usr/bin/env bash
# `v1-up` is the start marker: every target is recorded, so a refusal that still
# ran a target is visible. Nothing else is buildable here.
printf '%s\n' "$*" >>"${MAKE_LOG:?}"
case "${1:-}" in
  v1-secrets | v1-up) exit 0 ;;
  *) printf 'REJECTED make %s\n' "$*" >&2; exit 64 ;;
esac
STUB
chmod +x "$TMP/bin/make"

# run_block MODE [BLOCK] executes the extracted lines in the stub checkout with a
# clean environment: nothing inherited from the operator's shell (no IBEX_*
# override, no credential) can change a decision.
run_block() {
  local mode="$1" block="${2:-$BLOCK}"
  reset_logs
  set +e
  (
    cd "$RUN" || exit 99
    exec env -i \
      HOME="$TMP/home" PATH="$TMP/bin:$PATH" TMPDIR="$TMP" LC_ALL=C LANG=C \
      CHECKOUT="$RUN" PROJECT="$PROJECT" \
      STUB_ENGINE_NAME="$ENGINE_NAME" \
      ENGINE_LOG="$ENGINE_LOG" MAKE_LOG="$MAKE_LOG" NETWORK_MODE="$mode" \
      bash "$block" >"$STDOUT_LOG" 2>"$STDERR_LOG"
  )
  RC=$?
  set -e
}

# mutate_block SOURCE TARGET BEFORE AFTER rewrites SOURCE into TARGET with BEFORE
# replaced by AFTER and reports how many occurrences it changed. BEFORE is a
# literal from the document, not an expression; the call sites disable SC2016.
mutate_block() {
  local source="$1" target="$2" before="$3" after="$4"
  python3 - "$source" "$target" "$before" "$after" <<'PY'
import sys

source, target, before, after = sys.argv[1:5]
with open(source, encoding="utf-8") as handle:
    text = handle.read()
found = text.count(before)
if found < 1:
    sys.stderr.write(f"expected at least one occurrence of {before!r}, found none\n")
    sys.exit(1)
with open(target, "w", encoding="utf-8") as handle:
    handle.write(text.replace(before, after))
print(found)
PY
}

# 3. The shared network already exists. It is not project-scoped, so this run
#    cannot claim it: refuse, and never reach the start.
run_block present
(( RC != 0 )) || fail "an existing shared network did not refuse"
assert_message 'the shared network ibex-v1-single-node-internal already exists; refusing'
assert_empty "$MAKE_LOG"
grep -q '^network inspect ' "$ENGINE_LOG" ||
  fail "the preflight did not inspect the shared network through \$ENGINE: $(cat "$ENGINE_LOG")"
printf 'refused (network present): %s\n' "$(cat "$STDERR_LOG")"

# 4. The engine authoritatively reports the network absent, so nothing can be
#    attached to it: proceed to the start command. This is the only case where
#    the start marker may be reached.
run_block absent
(( RC == 0 )) || fail "an authoritatively absent network did not proceed: $(cat "$STDERR_LOG")"
assert_line "$MAKE_LOG" 'v1-secrets'
assert_line "$MAKE_LOG" 'v1-up'
[[ "$(grep -c '^network inspect ' "$ENGINE_LOG")" -ge 2 ]] ||
  fail "the preflight did not re-check the network before the start: $(cat "$ENGINE_LOG")"
printf 'started (network absent): make log %s\n' "$(tr '\n' ' ' <"$MAKE_LOG")"

# 5. An inspect that fails for any other reason is not absence. Refuse before the
#    start, name the failure, and keep the engine's multi-line diagnostic on one
#    sanitized line so it cannot forge a log entry.
run_block error
(( RC != 0 )) || fail "an unrelated network inspect failure was not refused (fail-open)"
assert_message 'cannot inspect the shared network ibex-v1-single-node-internal: the inspect failed (exit 125)'
assert_message 'permission denied'
assert_message 'cannot connect to the Podman store'
assert_message 'refusing to start'
assert_empty "$MAKE_LOG"
if [[ "$(grep -c '^' "$STDERR_LOG")" -ne 1 ]]; then
  fail "the refusal was not sanitized to one line: $(cat -A "$STDERR_LOG")"
fi
printf 'refused (inspect error, one line): %s\n' "$(cat "$STDERR_LOG")"

# must_mutate_once SOURCE TARGET BEFORE AFTER is a mutation that must match
# exactly once: a renamed or duplicated guard fails the control instead of
# silently removing nothing (or removing more than the guard it names).
must_mutate_once() {
  local count
  count="$(mutate_block "$1" "$2" "$3" "$4")"
  (( count == 1 )) || fail "expected exactly one occurrence of [$3], found $count"
}

# The two fail-closed inspect decisions, as literals from the extracted block.
# The re-check repeats the second one, so each is covered by its own call.
# shellcheck disable=SC2016
INSPECT_GUARD_BEFORE='cannot inspect the shared network $SHARED_NETWORK: the inspect failed (exit $net_state_rc)${detail:+: $detail}; refusing to start" >&2; exit 1'
# shellcheck disable=SC2016
INSPECT_GUARD_AFTER='cannot inspect the shared network $SHARED_NETWORK: the inspect failed (exit $net_state_rc)${detail:+: $detail}"; :'
# shellcheck disable=SC2016
RECHECK_GUARD_BEFORE='cannot inspect the shared network $SHARED_NETWORK before the start: the inspect failed (exit $net_state_rc)${detail:+: $detail}; refusing to start" >&2; exit 1'
# shellcheck disable=SC2016
RECHECK_GUARD_AFTER='cannot inspect the shared network $SHARED_NETWORK before the start: the inspect failed (exit $net_state_rc)${detail:+: $detail}"; :'
# shellcheck disable=SC2016
PRESENT_GUARD_BEFORE='refusing (it is not project-scoped)" >&2; exit 1'
# shellcheck disable=SC2016
PRESENT_GUARD_AFTER='refusing (it is not project-scoped)"; :'

# 6. Negative controls. Each runs a private copy of the extracted block with the
#    network decision neutralised; the copy must then reach the start. Without
#    this, a block that refused for an unrelated reason would pass cases 3 and 5
#    while the guard under test did nothing.
#
#    The present case has two guards in series: one for a successful inspect, and
#    one for a failed inspect whose diagnostic does not prove absence (a success
#    with an empty detail also lands there). Both are neutralised for that
#    control; the error control neutralises only the two inspect guards.
must_mutate_once "$BLOCK" "$TMP/fail-open-present.sh" "$PRESENT_GUARD_BEFORE" "$PRESENT_GUARD_AFTER"
must_mutate_once "$TMP/fail-open-present.sh" "$TMP/fail-open-present.sh" "$INSPECT_GUARD_BEFORE" "$INSPECT_GUARD_AFTER"
run_block present "$TMP/fail-open-present.sh"
(( RC == 0 )) || fail "the fail-open copy still refused with the network guards removed: $(cat "$STDERR_LOG")"
assert_line "$MAKE_LOG" 'v1-up'
printf 'negative control (network present): guards removed, run reached the start\n'

must_mutate_once "$BLOCK" "$TMP/fail-open-error.sh" "$INSPECT_GUARD_BEFORE" "$INSPECT_GUARD_AFTER"
must_mutate_once "$TMP/fail-open-error.sh" "$TMP/fail-open-error.sh" "$RECHECK_GUARD_BEFORE" "$RECHECK_GUARD_AFTER"
run_block error "$TMP/fail-open-error.sh"
(( RC == 0 )) || fail "the fail-open copy still refused with both inspect guards removed: $(cat "$STDERR_LOG")"
assert_line "$MAKE_LOG" 'v1-up'
printf 'negative control (inspect error): both inspect guards removed, run reached the start\n'


# 7. Extract the documented record block. Same rule as the preflight: exactly one
#    marker pair, and the boundaries are pinned so a moved marker cannot hand the
#    test a different set of lines.
rstart="$(grep -c '^# c2b-record:start' "$DOC" || true)"
rend="$(grep -c '^# c2b-record:end' "$DOC" || true)"
(( rstart == 1 )) || fail "expected exactly one '# c2b-record:start' marker in $DOC, found $rstart"
(( rend == 1 )) || fail "expected exactly one '# c2b-record:end' marker in $DOC, found $rend"
{
  printf 'set -euo pipefail\n'
  awk '
    /^# c2b-record:start/ { inside = 1; next }
    /^# c2b-record:end/ { inside = 0; next }
    inside { print }
  ' "$DOC"
} >"$RECORD_BLOCK"
grep -qxF 'teardown_project() {' "$RECORD_BLOCK" ||
  fail "the extracted record block no longer defines the shared teardown"
grep -qxF 'trap teardown_project ERR' "$RECORD_BLOCK" ||
  fail "the extracted record block no longer tears down on an unexpected abort"
[[ "$(tail -n1 "$RECORD_BLOCK")" == ')' ]] ||
  fail "the extracted record block no longer ends at the record subshell: $(tail -n1 "$RECORD_BLOCK")"
# shellcheck disable=SC2016
grep -q 'EVIDENCE_FILE="$(sed -n' "$RECORD_BLOCK" ||
  fail "the extracted record block no longer parses the reported evidence path"
printf 'extracted %s lines of record block from engineering/DEPLOYMENT.md\n' "$(( $(wc -l <"$RECORD_BLOCK") - 1 ))"

cat >"$TMP/bin/record-engine" <<'STUB'
#!/usr/bin/env bash
# The engine the record block uses. Record argv, answer the four subcommands it
# needs, and answer `ps -q` by INVENTORY_MODE and `down` by DOWN_MODE so both
# refusal branches can be driven.
set -uo pipefail
printf '%s\n' "$*" >>"${ENGINE_LOG:?}"
sub=""
for arg in "$@"; do
  case "$arg" in
    ps | images | down | inspect) sub="$arg"; break ;;
  esac
done
case "$sub" in
  ps)
    if [[ " $* " != *" -q "* && "${INVENTORY_MODE:?}" == "json-fail" ]]; then
      printf 'Error: cannot connect to the Podman store\n' >&2
      exit 125
    fi
    if [[ " $* " == *" -q "* ]]; then
      case "${INVENTORY_MODE:?}" in
        fail)
          printf 'Error: read unix /run/podman/podman.sock: connect: connection refused\n' >&2
          exit 125
          ;;
        ok)
          printf 'fixture-container-a\nfixture-container-b\n'
          exit 0
          ;;
        *) printf 'REJECTED inventory mode %s\n' "$INVENTORY_MODE" >&2; exit 64 ;;
      esac
    fi
    printf '[]\n'
    exit 0
    ;;
  images)
    printf '[]\n'
    exit 0
    ;;
  inspect)
    printf '/fixture\tibex/fixture:1\tsha256:fixture\n'
    exit 0
    ;;
  down)
    case "${DOWN_MODE:?}" in
      fail)
        printf 'Error: cannot stop the fixture containers\n' >&2
        exit 125
        ;;
      ok) exit 0 ;;
      *) printf 'REJECTED down mode %s\n' "$DOWN_MODE" >&2; exit 64 ;;
    esac
    ;;
  *) printf 'REJECTED record-engine %s\n' "$*" >&2; exit 64 ;;
esac
STUB
chmod +x "$TMP/bin/record-engine"

cat >"$TMP/bin/python3" <<'STUB'
#!/usr/bin/env bash
# The probe, as the record block invokes it. It refuses anything that is not
# `python3 <...>/b2_probe.py <input.json>`, checks the input file the block just
# wrote, then reports the way the real probe does: one `c2b probe:` line on
# stderr (which the block redirects into $STATE/probe.err), exit 0 or 2.
set -uo pipefail
printf '%s\n' "$*" >>"${PY_LOG:?}"
case "${1:-}" in
  *infra/scripts/probes/b2_probe.py) ;;
  *) printf 'REJECTED python3 %s\n' "$*" >&2; exit 64 ;;
esac
[[ -f "${2:-}" ]] || { printf 'REJECTED python3: no input file in %s\n' "$*" >&2; exit 64; }
grep -q '"edge_origin"' "${2}" || { printf 'REJECTED python3: %s is not the documented JSON\n' "${2}" >&2; exit 64; }
case "${PROBE_MODE:?}" in
  complete)
    dir="$CHECKOUT/engineering/evidence/c2b/fixture-run"
    mkdir -p "$dir"
    printf '{}\n' >"$dir/run.json"
    printf 'c2b probe: complete evidence=%s/run.json\n' "$dir" >&2
    exit 0
    ;;
  input-error)
    printf 'c2b probe input error: ca_file is not readable\n' >&2
    exit 2
    ;;
  hang)
    # An interrupted run: mark that the probe is running, then block. The test
    # waits for the marker instead of sleeping a fixed time, so the signal
    # always lands mid-run however slow the machine is.
    : >"${PROBE_MARKER:?}"
    sleep 10
    exit 0
    ;;
  *) printf 'REJECTED probe mode %s\n' "$PROBE_MODE" >&2; exit 64 ;;
esac
STUB
chmod +x "$TMP/bin/python3"

# run_record INVENTORY_MODE PROBE_MODE DOWN_MODE executes the extracted block in a
# clean environment over a fresh $STATE holding two fake PATs, so "the PATs are
# gone" is an observation about the block, not about the fixture.
run_record() {
  local inventory="$1" probe="$2" down="$3"
  reset_logs
  rm -rf "$RUN/.c2b-state" "$RUN/.c2b-bootstrap" "$RUN/engineering/evidence"
  install -d -m 700 "$RUN/.c2b-state" "$RUN/.c2b-bootstrap"
  printf 'pat-a-secret\n' >"$RUN/.c2b-state/a.pat"
  printf 'pat-b-secret\n' >"$RUN/.c2b-state/b.pat"
  chmod 600 "$RUN/.c2b-state/a.pat" "$RUN/.c2b-state/b.pat"
  # The documented procedure writes this preparation record before the preflight
  # (step 0); the archive copies it, so the fixture supplies it as the procedure
  # does. It is not a secret.
  printf '{"checkout":"%s","project":"%s"}\n' "$RUN" "$PROJECT" >"$RUN/.c2b-state/inputs.json"
  chmod 600 "$RUN/.c2b-state/inputs.json"
  set +e
  (
    cd "$RUN" || exit 99
    exec env -i \
      HOME="$TMP/home" PATH="$TMP/bin:$PATH" TMPDIR="$TMP" LC_ALL=C LANG=C \
      CHECKOUT="$RUN" PROJECT="$PROJECT" \
      STATE="$RUN/.c2b-state" BOOTSTRAP="$RUN/.c2b-bootstrap" \
      COMPOSE_FILE="$RUN/compose.yml" ENV_FILE="$RUN/.env" CA="$RUN/ca.crt" \
      ENGINE="record-engine" ENGINE_LOG="$ENGINE_LOG" PY_LOG="$PY_LOG" \
      INVENTORY_MODE="$inventory" PROBE_MODE="$probe" DOWN_MODE="$down" \
      bash "$RECORD_BLOCK" >"$STDOUT_LOG" 2>"$STDERR_LOG"
  )
  RC=$?
  set -e
}

EVIDENCE_DIR="$RUN/engineering/evidence/c2b/fixture-run"

# 8. The listing fails after both tenants exist. The record must be refused, the
#    project torn down, and the PATs removed: otherwise the refusal is an install
#    and a credential left on the host.
run_record fail complete ok
(( RC != 0 )) || fail "a failed container listing did not refuse"
grep -Fq 'refusing to record a partial image inventory' "$STDERR_LOG" ||
  fail "the inventory refusal did not name itself: $(cat "$STDERR_LOG")"
assert_line "$ENGINE_LOG" "compose -p $PROJECT -f $RUN/compose.yml --env-file $RUN/.env down -v"
[[ ! -e "$RUN/.c2b-state" ]] || fail "the inventory refusal left the PAT state behind"
[[ ! -e "$RUN/.c2b-bootstrap" ]] || fail "the inventory refusal left the bootstrap directory behind"
[[ ! -e "$EVIDENCE_DIR" ]] || fail "the inventory refusal produced evidence"
assert_empty "$PY_LOG"
printf 'refused inventory: down -v ran, PAT state removed\n'

# 9. The services listing aborts before the guarded listing is reached: the ERR
#    trap must still tear the project down and remove the PATs, or the guard has
#    only protected the second of two identical store reads.
run_record json-fail complete ok
(( RC != 0 )) || fail "an unreachable engine on the services listing did not abort"
assert_line "$ENGINE_LOG" "compose -p $PROJECT -f $RUN/compose.yml --env-file $RUN/.env down -v"
[[ ! -e "$RUN/.c2b-state" ]] || fail "an abort in the record step left the PAT state behind"
[[ ! -e "$RUN/.c2b-bootstrap" ]] || fail "an abort in the record step left the bootstrap directory behind"
assert_empty "$PY_LOG"
printf 'aborted (services listing): ERR trap tore down, PAT state removed\n'

# 10. The teardown itself fails. The refusal must still remove the credentials and
#    print the exact command to finish by hand, or the operator is left with a
#    secret and no instruction.
run_record fail complete fail
(( RC != 0 )) || fail "a failed container listing did not refuse"
assert_message 'teardown failed; run this by hand before leaving the host:'
# The hand-run command must carry the designated project, quoted as printed.
assert_message "  record-engine compose -p \"$PROJECT\" -f \"$RUN/compose.yml\" --env-file \"$RUN/.env\" down -v"
[[ ! -e "$RUN/.c2b-state" ]] || fail "a failed teardown skipped the PAT removal"
printf 'refused inventory (teardown failed): PAT state still removed, command printed\n'

# 11. A complete run archives beside the reported run.json, not one directory up,
#     with the documented mode and one inventory row per running container.
run_record ok complete ok
(( RC == 0 )) || fail "a complete run did not archive: $(cat "$STDERR_LOG")"
# The parent-of-the-parent check comes first: if the block archived beside the
# wrong directory, name that, not the missing file it implies.
[[ ! -e "$RUN/engineering/evidence/c2b/inputs.json" ]] ||
  fail "a preparation record was written one directory above the reported run.json"
for record in inputs.json source-head.txt source-status.txt running-services.json running-image-ids.tsv images.json; do
  [[ -f "$EVIDENCE_DIR/$record" ]] || fail "the complete run did not archive $record beside the reported run.json"
  [[ "$(stat -c %a "$EVIDENCE_DIR/$record")" == 600 ]] ||
    fail "$record was archived with mode $(stat -c %a "$EVIDENCE_DIR/$record"), not 600"
done
grep -q '"checkout"' "$EVIDENCE_DIR/inputs.json" ||
  fail "the archived inputs.json is not the preparation record"
# Existence alone would pass if the copy list gained a credential: pin the whole
# file set, and refuse any PAT whatever else is archived.
archived="$(find "$EVIDENCE_DIR" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort | tr '\n' ' ')"
[[ "$archived" == "images.json inputs.json run.json running-image-ids.tsv running-services.json source-head.txt source-status.txt " ]] ||
  fail "the evidence directory holds an unexpected file set: $archived"
if ls "$EVIDENCE_DIR"/*.pat >/dev/null 2>&1; then
  fail "a PAT was archived into the evidence directory"
fi
[[ "$(grep -c '^inspect ' "$ENGINE_LOG")" -eq 2 ]] ||
  fail "the inventory did not inspect each running container: $(cat "$ENGINE_LOG")"
[[ "$(grep -c '^' "$EVIDENCE_DIR/running-image-ids.tsv")" -eq 2 ]] ||
  fail "the archived inventory does not hold one row per container"
[[ -f "$RUN/.c2b-state/a.pat" ]] || fail "the archive deleted the PAT state before teardown"
printf 'archived (complete): six records beside run.json, mode 600\n'

# 12. An input error reports no evidence path. Nothing is archived, and the block
#     must not exit: the teardown below it is the only thing that removes the
#     installation and the PATs.
rm -rf "$EVIDENCE_DIR"
run_record ok input-error ok
(( RC == 0 )) || fail "an input error exited before teardown: $(cat "$STDERR_LOG")"
grep -Fq 'no evidence path' "$STDERR_LOG" ||
  fail "the input-error branch did not record that nothing was archived: $(cat "$STDERR_LOG")"
[[ ! -e "$EVIDENCE_DIR" ]] || fail "an input error produced evidence"
[[ -f "$RUN/.c2b-state/a.pat" ]] || fail "the block removed the PAT state before the teardown step"
[[ "$(grep -c '^' "$PY_LOG")" -eq 1 ]] || fail "the probe did not run in the input-error case"
printf 'input error (exit 2): nothing archived, teardown still reachable\n'


# 14. A scripted interrupt (a Ctrl-C in a wrapper, or `timeout`) does not fire the
#     ERR trap. The signal trap must still tear down and remove both PATs.
#
#     The trap runs in the block's own shell, and `wait` can return once that
#     shell is reaped, just before the teardown's side effects are visible, so
#     wait for the observable result (the down call and the removed state)
#     instead of racing it.
await_teardown() {
  local expected="compose -p $PROJECT -f $RUN/compose.yml --env-file $RUN/.env down -v"
  local waited=0
  while [[ "$waited" -lt 50 ]]; do
    if grep -qxF "$expected" "$ENGINE_LOG" 2>/dev/null && [[ ! -e "$RUN/.c2b-state" ]]; then
      return 0
    fi
    sleep 0.1
    waited=$((waited + 1))
  done
  return 0
}

run_record_interrupted() {
  local signal="$1"
  reset_logs
  rm -f "$PROBE_MARKER"
  rm -rf "$RUN/.c2b-state" "$RUN/.c2b-bootstrap" "$RUN/engineering/evidence"
  install -d -m 700 "$RUN/.c2b-state" "$RUN/.c2b-bootstrap"
  printf 'pat-a-secret\n' >"$RUN/.c2b-state/a.pat"
  printf 'pat-b-secret\n' >"$RUN/.c2b-state/b.pat"
  chmod 600 "$RUN/.c2b-state/a.pat" "$RUN/.c2b-state/b.pat"
  printf '{"checkout":"%s","project":"%s"}\n' "$RUN" "$PROJECT" >"$RUN/.c2b-state/inputs.json"
  chmod 600 "$RUN/.c2b-state/inputs.json"
  set +e
  # Job control gives the block its own process group, so SIGINT reaches the
  # blocking probe as a terminal interrupt would.
  set -m
  (
    cd "$RUN" || exit 99
    exec env -i \
      HOME="$TMP/home" PATH="$TMP/bin:$PATH" TMPDIR="$TMP" LC_ALL=C LANG=C \
      CHECKOUT="$RUN" PROJECT="$PROJECT" \
      STATE="$RUN/.c2b-state" BOOTSTRAP="$RUN/.c2b-bootstrap" \
      COMPOSE_FILE="$RUN/compose.yml" ENV_FILE="$RUN/.env" CA="$RUN/ca.crt" \
      ENGINE="record-engine" ENGINE_LOG="$ENGINE_LOG" PY_LOG="$PY_LOG" \
      PROBE_MARKER="$PROBE_MARKER" \
      INVENTORY_MODE="ok" PROBE_MODE="hang" DOWN_MODE="ok" \
      bash "$RECORD_BLOCK" >"$STDOUT_LOG" 2>"$STDERR_LOG"
  ) &
  local pid=$!
  local waited=0
  while [[ ! -e "$PROBE_MARKER" && "$waited" -lt 100 ]]; do
    sleep 0.1
    waited=$((waited + 1))
  done
  [[ -e "$PROBE_MARKER" ]] || fail "the probe never started; the interrupt case proved nothing"
  kill -"$signal" "-$pid" 2>/dev/null
  wait "$pid"
  RC=$?
  set +m
  set -e
  await_teardown
}

# Both traps must tear down. The block runs under this harness's own shell in
# the same process group, so a group signal also kills that outer shell: `wait`
# reports 128+signal whatever the inner trap exits with (measured: an inner
# `exit 130` still yields 143, while the same trap at top level yields its own
# code). The numeric mapping is therefore pinned on the documented text and the
# behaviour asserted here.
grep -qF "trap 'teardown_project; exit 130' INT" "$RECORD_BLOCK" ||
  fail "the record block no longer maps SIGINT to 130"
grep -qF "trap 'teardown_project; exit 143' TERM" "$RECORD_BLOCK" ||
  fail "the record block no longer maps SIGTERM to 143"

run_record_interrupted INT
(( RC != 0 )) || fail "SIGINT did not end the record"
assert_line "$ENGINE_LOG" "compose -p $PROJECT -f $RUN/compose.yml --env-file $RUN/.env down -v"
[[ ! -e "$RUN/.c2b-state" ]] || fail "SIGINT left the PAT state behind"
[[ ! -e "$RUN/.c2b-bootstrap" ]] || fail "SIGINT left the bootstrap directory behind"
printf 'interrupted (SIGINT): ended with %s, teardown ran, PAT state removed\n' "$RC"

run_record_interrupted TERM
(( RC != 0 )) || fail "SIGTERM did not end the record"
assert_line "$ENGINE_LOG" "compose -p $PROJECT -f $RUN/compose.yml --env-file $RUN/.env down -v"
[[ ! -e "$RUN/.c2b-state" ]] || fail "SIGTERM left the PAT state behind"
[[ ! -e "$RUN/.c2b-bootstrap" ]] || fail "SIGTERM left the bootstrap directory behind"
printf 'interrupted (SIGTERM): ended with %s, teardown ran, PAT state removed\n' "$RC"

echo "c2b preflight guard: PASS"
