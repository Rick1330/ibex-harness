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

echo "c2b preflight guard: PASS"
