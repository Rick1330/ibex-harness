#!/usr/bin/env bash
# Tests for the project-scoped journey lock (infra/scripts/lib/journey-lock.sh).
#
# These are unit tests: they source the library and exercise the exclusion rules
# directly, so they need no Compose project, no engine and no stack. The
# concurrency case uses a real second process, because advisory `flock` is
# per-open-file-description and only a separate process proves exclusion.
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LIB="$ROOT_DIR/infra/scripts/lib/journey-lock.sh"
JOURNEY_PROJECT='ibex-b2-journey'
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-journey-lock.XXXXXX")"
chmod 0700 "$WORK"
PASSED=0

cleanup() { chmod -R u+rwX "$WORK" 2>/dev/null || true; rm -rf "$WORK"; }
trap cleanup EXIT

pass() { echo "PASS  $*"; PASSED=$((PASSED + 1)); }
fail() { echo "FAIL  $*" >&2; exit 1; }

# shellcheck source=lib/journey-lock.sh
source "$LIB"

# A holder process that acquires, announces, and stays alive until told to stop.
hold() {
  local state="$1" project="$2" ready="$3" stop="$4"
  (
    # shellcheck source=lib/journey-lock.sh
    source "$LIB"
    journey_lock_acquire "$state" "$project" 2>/dev/null || { echo "hold-failed"; exit 1; }
    : >"$ready"
    while [[ ! -e "$stop" ]]; do sleep 0.1; done
    exit 0
  ) &
  HOLD_PID=$!
}

wait_ready() {
  local ready="$1" _i
  for _i in $(seq 1 100); do
    [[ -e "$ready" ]] && return 0
    sleep 0.05
  done
  return 1
}

# --- same project is excluded -------------------------------------------------
state_a="$WORK/state-a"
mkdir -p "$state_a"
chmod 0700 "$state_a"
hold "$state_a" "$JOURNEY_PROJECT" "$WORK/ready-a" "$WORK/stop-a"
wait_ready "$WORK/ready-a" || { kill "$HOLD_PID" 2>/dev/null; fail "the holder did not acquire the lock"; }

if journey_lock_acquire "$state_a" "$JOURNEY_PROJECT" 2>"$WORK/contend.err"; then
  kill "$HOLD_PID" 2>/dev/null
  fail "a second run for the same project acquired the lock while it was held"
fi
grep -q 'already acting on project' "$WORK/contend.err" ||
  { kill "$HOLD_PID" 2>/dev/null; fail "contention was refused without a clear message: $(cat "$WORK/contend.err")"; }
pass "same-project concurrency is excluded with a clear message"

# --- a different project proceeds ---------------------------------------------
if journey_lock_acquire "$state_a" "ibex-b2-journey-other" 2>"$WORK/other.err"; then
  pass "a different project acquires its own lock while another is held"
else
  kill "$HOLD_PID" 2>/dev/null
  fail "a different project was refused: $(cat "$WORK/other.err")"
fi

# --- the file is persistent, regular, 0600 and owner-only ---------------------
lock_dir="$state_a/ibex/journey-locks"
[[ -d "$lock_dir" ]] || { kill "$HOLD_PID" 2>/dev/null; fail "the lock directory was not created"; }
[[ "$(stat -c %a "$lock_dir")" == "700" ]] || { kill "$HOLD_PID" 2>/dev/null; fail "the lock directory is not 0700"; }
name="$(printf '%s' "$JOURNEY_PROJECT" | sha256sum | cut -c1-32)"
[[ -f "$lock_dir/$name.lock" ]] || { kill "$HOLD_PID" 2>/dev/null; fail "the lock file is not a regular file at the hashed name"; }
[[ "$(stat -c %a "$lock_dir/$name.lock")" == "600" ]] || { kill "$HOLD_PID" 2>/dev/null; fail "the lock file is not 0600"; }
pass "the lock is a persistent 0600 regular file under a 0700 directory"

: >"$WORK/stop-a"
wait "$HOLD_PID" 2>/dev/null
[[ -f "$lock_dir/$name.lock" ]] || fail "the lock file was unlinked when the holder exited"
pass "the lock file is never unlinked, so the inode cannot split"

# --- released on exit ---------------------------------------------------------
if journey_lock_acquire "$state_a" "$JOURNEY_PROJECT" 2>"$WORK/reacquire.err"; then
  pass "the lock is released when the holding process exits"
else
  fail "the lock was not released on exit: $(cat "$WORK/reacquire.err")"
fi

# --- unsafe directories are refused -------------------------------------------
state_link="$WORK/state-link"
mkdir -p "$WORK/link-target"
chmod 0755 "$WORK/link-target"
mkdir -p "$state_link/ibex"
ln -s "$WORK/link-target" "$state_link/ibex/journey-locks"
if journey_lock_acquire "$state_link" "$JOURNEY_PROJECT" 2>"$WORK/linkdir.err"; then
  fail "a symlinked lock directory was accepted"
fi
grep -q 'not a private directory' "$WORK/linkdir.err" || fail "the symlinked directory was refused without the expected message"
pass "a symlinked lock directory is refused"

state_loose="$WORK/state-loose"
mkdir -p "$state_loose/ibex/journey-locks"
chmod 0755 "$state_loose/ibex/journey-locks"
if journey_lock_acquire "$state_loose" "$JOURNEY_PROJECT" 2>"$WORK/loosedir.err"; then
  fail "a group/world-readable lock directory was accepted"
fi
[[ "$(stat -c %a "$state_loose/ibex/journey-locks")" == "755" ]] ||
  fail "the launcher tightened a directory it did not create"
pass "a non-private lock directory is refused, not tightened"

# --- a symlinked lock file is refused -----------------------------------------
state_f="$WORK/state-file"
mkdir -p "$state_f/ibex/journey-locks"
chmod 0700 "$state_f/ibex/journey-locks"
fname="$(printf '%s' "$JOURNEY_PROJECT" | sha256sum | cut -c1-32)"
: >"$WORK/real.lock"
chmod 0600 "$WORK/real.lock"
ln -s "$WORK/real.lock" "$state_f/ibex/journey-locks/$fname.lock"
if journey_lock_acquire "$state_f" "$JOURNEY_PROJECT" 2>"$WORK/linkfile.err"; then
  fail "a symlinked lock file was accepted"
fi
grep -q 'symbolic link' "$WORK/linkfile.err" || fail "the symlinked lock file was refused without the expected message"
pass "a symlinked lock file is refused"

# --- missing flock is refused cleanly ----------------------------------------
# Build a PATH with the commands the function needs but no flock, then run the
# acquisition in a subshell so the library's own `command -v flock` fails.
no_flock_bin="$WORK/no-flock-bin"
mkdir -p "$no_flock_bin"
for tool in bash sh mkdir chmod stat realpath sha256sum cut cat rm; do
  tool_path="$(command -v "$tool" 2>/dev/null || true)"
  [[ -n "$tool_path" ]] && ln -sf "$tool_path" "$no_flock_bin/$tool"
done
state_nf="$WORK/state-no-flock"
mkdir -p "$state_nf"
chmod 0700 "$state_nf"
if ( PATH="$no_flock_bin" bash -c 'source "$1"; journey_lock_acquire "$2" "$3"' _ "$LIB" "$state_nf" "$JOURNEY_PROJECT" ) 2>"$WORK/noflock.err"; then
  fail "a missing flock was not refused"
fi
grep -q 'flock (util-linux) is required' "$WORK/noflock.err" ||
  fail "missing flock was refused without the expected message: $(cat "$WORK/noflock.err")"
pass "a missing flock is refused with a clear message"

# --- existing lock file with the wrong mode is refused, not tightened --------
state_mode="$WORK/state-mode"
mkdir -p "$state_mode/ibex/journey-locks"
chmod 0700 "$state_mode/ibex/journey-locks"
mode_name="$(printf '%s' "$JOURNEY_PROJECT" | sha256sum | cut -c1-32)"
: >"$state_mode/ibex/journey-locks/$mode_name.lock"
chmod 0644 "$state_mode/ibex/journey-locks/$mode_name.lock"
if journey_lock_acquire "$state_mode" "$JOURNEY_PROJECT" 2>"$WORK/modefile.err"; then
  fail "an existing lock file with mode 0644 was accepted"
fi
grep -q 'expected .*600' "$WORK/modefile.err" ||
  fail "the wrong-mode lock file was refused without the expected message: $(cat "$WORK/modefile.err")"
[[ "$(stat -c %a "$state_mode/ibex/journey-locks/$mode_name.lock")" == "644" ]] ||
  fail "the launcher tightened an existing lock file"
[[ -f "$state_mode/ibex/journey-locks/$mode_name.lock" ]] ||
  fail "the launcher unlinked an existing lock file"
pass "an existing wrong-mode lock file is refused, not tightened or unlinked"

# --- a non-regular path at the lock name is refused --------------------------
state_dir="$WORK/state-regular"
mkdir -p "$state_dir/ibex/journey-locks"
chmod 0700 "$state_dir/ibex/journey-locks"
mkdir "$state_dir/ibex/journey-locks/$mode_name.lock"
if journey_lock_acquire "$state_dir" "$JOURNEY_PROJECT" 2>"$WORK/dirfile.err"; then
  fail "a directory at the lock path was accepted"
fi
grep -q 'not a regular file' "$WORK/dirfile.err" ||
  fail "the directory at the lock path was refused without the expected message: $(cat "$WORK/dirfile.err")"
[[ -d "$state_dir/ibex/journey-locks/$mode_name.lock" ]] ||
  fail "the launcher removed the directory at the lock path"
pass "a non-regular lock path (directory) is refused and left intact"

# --- a lock file owned by another uid is refused -----------------------------
# Replace stat only for the lock file, reporting a different uid, in a subshell.
state_owner="$WORK/state-owner"
mkdir -p "$state_owner/ibex/journey-locks"
chmod 0700 "$state_owner/ibex/journey-locks"
owner_lock="$state_owner/ibex/journey-locks/$mode_name.lock"
: >"$owner_lock"
chmod 0600 "$owner_lock"
foreign_uid=$(( EUID == 4242 ? 4243 : 4242 ))
if ( stat() {
      local arg1="$1" arg2="$2" arg3="${3:-}" arg4="${4:-}"
      if [[ "$arg1" == "-c" && "$arg2" == "%u" && "$arg3" == "--" && "$arg4" == "$owner_lock" ]]; then
        echo "$foreign_uid"
        return 0
      fi
      command stat "$@"
    }
    export -f stat
    journey_lock_acquire "$state_owner" "$JOURNEY_PROJECT"
  ) 2>"$WORK/ownerfile.err"; then
  fail "a lock file owned by another uid was accepted"
fi
grep -qF "uid ${foreign_uid}, mode 600; expected ${EUID}, 600" "$WORK/ownerfile.err" ||
  fail "the foreign-owned lock file was refused without the owner-mismatch message: $(cat "$WORK/ownerfile.err")"
[[ -f "$owner_lock" && "$(stat -c %a "$owner_lock")" == "600" ]] ||
  fail "the foreign-owned lock file was changed or unlinked"
pass "a lock file owned by another uid is refused and left untouched"

# --- a project name cannot become a path --------------------------------------
state_p="$WORK/state-path"
mkdir -p "$state_p"
chmod 0700 "$state_p"
journey_lock_acquire "$state_p" "../../etc/passwd" 2>/dev/null ||
  fail "a hostile project name was refused instead of being hashed"
pname="$(printf '%s' "../../etc/passwd" | sha256sum | cut -c1-32)"
[[ -f "$state_p/ibex/journey-locks/$pname.lock" ]] ||
  fail "the hostile project name did not produce a hashed file name"
[[ "$(find "$state_p" -name 'passwd*' -print -quit)" == "" ]] ||
  fail "the project name escaped the lock directory"
pass "a project name is hashed, so it cannot name a path"

echo "journey lock tests: PASS ($PASSED cases)"
