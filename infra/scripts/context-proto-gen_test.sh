#!/usr/bin/env bash
# Regression tests for context-proto-gen.sh's reuse decision (offline).
#
# The generator is copied into a temporary tree and `buf` is stubbed on PATH, so
# these tests never touch the real generated stubs, the network, or a global
# Buf install. They cover the branch that decides whether to reuse the stubs:
# a matching stamp skips generation, a missing or changed stamp regenerates, a
# failed generation leaves nothing behind, and the two destructive guards hold.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC="$ROOT/infra/scripts/context-proto-gen.sh"

_fail() {
  echo "FAIL: $*" >&2
  exit 1
}

[[ -f "$SRC" ]] || _fail "missing $SRC"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

STUB_BIN="$TMP/bin"
CALLS="$TMP/calls"
FAIL_FLAG="$TMP/fail"

mkdir -p "$STUB_BIN"

# stub buf: record the call, emit the marker path the script looks for (it runs
# from packages/proto), and fail on demand.
cat >"$STUB_BIN/buf" <<'SH'
#!/usr/bin/env bash
echo call >>"$STUB_CALLS"
[[ -f "$STUB_FAIL" ]] && exit 1
mkdir -p gen/python/ibex/context/v1
: >gen/python/ibex/context/v1/context_pb2.py
SH
chmod +x "$STUB_BIN/buf"

_marker() { echo "$1/packages/proto/gen/python/ibex/context/v1/context_pb2.py"; }
_stamp() { echo "$1/packages/proto/gen/python/.buf-gen-template.sha256"; }
_template() { echo "$1/packages/proto/buf.gen.yaml"; }

# A minimal copy of the repository layout the generator expects, with a stub buf
# already reachable through PATH.
_new_tree() {
  local dir="$1"
  mkdir -p "$dir/infra/scripts" "$dir/packages/proto/proto/ibex/context/v1"
  cp "$SRC" "$dir/infra/scripts/context-proto-gen.sh"
  cp "$ROOT/packages/proto/buf.gen.yaml" "$(_template "$dir")"
  : >"$dir/packages/proto/proto/ibex/context/v1/context.proto"
}

_run() {
  local tree="$1"
  PATH="$STUB_BIN:$PATH" STUB_CALLS="$CALLS" STUB_FAIL="$FAIL_FLAG" \
    bash "$tree/infra/scripts/context-proto-gen.sh"
}

_calls() {
  if [[ -f "$CALLS" ]]; then
    wc -l <"$CALLS" | tr -d ' '
  else
    echo 0
  fi
}

TREE="$TMP/tree"
_new_tree "$TREE"

# 1. An empty tree generates once and records the stamp.
_run "$TREE" >/dev/null || _fail "generation from an empty tree should succeed"
[[ "$(_calls)" == "1" ]] || _fail "expected one buf call, saw $(_calls)"
[[ -f "$(_marker "$TREE")" ]] || _fail "marker missing after generation"
[[ -f "$(_stamp "$TREE")" ]] || _fail "stamp missing after generation"

# 2. The same template must reuse the tree, not regenerate it.
before="$(_calls)"
_run "$TREE" >/dev/null || _fail "a second run should succeed"
[[ "$(_calls)" == "$before" ]] || _fail "a matching stamp must skip buf, but it ran again"
[[ -f "$(_marker "$TREE")" ]] || _fail "reuse must keep the marker"

# 3. A changed template must invalidate the tree.
stamp_before="$(cat "$(_stamp "$TREE")")"
printf '# template changed\n' >>"$(_template "$TREE")"
before="$(_calls)"
_run "$TREE" >/dev/null || _fail "regeneration after a template change should succeed"
[[ "$(_calls)" -gt "$before" ]] || _fail "a changed template must regenerate"
[[ "$(cat "$(_stamp "$TREE")")" != "$stamp_before" ]] || _fail "stamp was not updated"
[[ -f "$(_marker "$TREE")" ]] || _fail "marker missing after regeneration"

# 4. A missing stamp must invalidate the tree too, even when the marker survives.
rm -f "$(_stamp "$TREE")"
before="$(_calls)"
_run "$TREE" >/dev/null || _fail "regeneration without a stamp should succeed"
[[ "$(_calls)" -gt "$before" ]] || _fail "a missing stamp must regenerate"
[[ -f "$(_stamp "$TREE")" ]] || _fail "stamp missing after regeneration"

# 5. A failed generation must exit non-zero and leave no marker or stamp that
# would make the next run believe the tree is current. The template has to move
# first, or the reuse shortcut exits before buf is reached.
printf '# template changed again\n' >>"$(_template "$TREE")"
: >"$FAIL_FLAG"
before="$(_calls)"
if _run "$TREE" >/dev/null 2>&1; then
  _fail "a failed generation must exit non-zero"
fi
[[ "$(_calls)" -gt "$before" ]] || _fail "buf should have been attempted"
[[ ! -f "$(_marker "$TREE")" ]] || _fail "a failed regeneration must not leave the old marker"
[[ ! -f "$(_stamp "$TREE")" ]] || _fail "a failed generation must not leave a stamp"
rm -f "$FAIL_FLAG"

# 6. And the tree recovers on the next run.
_run "$TREE" >/dev/null || _fail "generation after a failure should succeed"
[[ -f "$(_marker "$TREE")" && -f "$(_stamp "$TREE")" ]] || _fail "recovery must produce marker and stamp"

# 7. A symlinked gen/ is refused, not deleted through. rm follows an
# intermediate symlink, so this would remove a directory outside the repo. The
# tree has to look stale (marker present, no stamp) for the delete to be reached.
LINKED="$TMP/linked"
_new_tree "$LINKED"
mkdir -p "$TMP/outside/python/ibex/context/v1"
: >"$TMP/outside/python/ibex/context/v1/context_pb2.py"
: >"$TMP/outside/python/sentinel"
ln -s "$TMP/outside" "$LINKED/packages/proto/gen"
before="$(_calls)"
LINK_LOG="$TMP/linked.log"
if _run "$LINKED" >"$LINK_LOG" 2>&1; then
  _fail "a symlinked gen/ must be refused"
fi
# The message must name the link it found: telling the reader to unlink
# gen/python points at a directory and leaves them stuck.
grep -q "refusing to remove a symlinked $LINKED/packages/proto/gen;" "$LINK_LOG" ||
  _fail "the refusal must name the symlink it found: $(cat "$LINK_LOG")"
[[ -f "$TMP/outside/python/sentinel" ]] || _fail "a symlinked gen/ must not be followed"
[[ "$(_calls)" == "$before" ]] || _fail "a refused run must not reach buf"

# 8. A stale tree survives a run that cannot get buf, so a failed install does
# not cost a developer their working stubs. Older buf is refused before any
# download, which keeps this test offline. PATH holds symlinks to the few
# utilities the script reaches and no buf at all: relying on a system PATH to
# lack buf would silently run a real generation on a machine that has one.
UNREACHABLE="$TMP/unreachable"
_new_tree "$UNREACHABLE"
_run "$UNREACHABLE" >/dev/null || _fail "initial generation should succeed"
printf '# template moved again\n' >>"$(_template "$UNREACHABLE")"

NO_BUF="$TMP/no-buf"
mkdir -p "$NO_BUF"
for tool in awk cat dirname sha256sum shasum; do
  if resolved="$(command -v "$tool" 2>/dev/null)"; then
    ln -sf "$resolved" "$NO_BUF/$tool"
  fi
done

NO_BUF_LOG="$TMP/no-buf.log"
if PATH="$NO_BUF" BUF_VERSION=1.0.0 "$BASH" \
  "$UNREACHABLE/infra/scripts/context-proto-gen.sh" >"$NO_BUF_LOG" 2>&1; then
  _fail "an unsupported buf version must exit non-zero"
fi
# Assert the reason as well as the exit code: failing earlier (a missing
# utility, a broken template) would leave the marker in place and pass the
# survival check for the wrong reason.
grep -q 'auto-install supports Buf 1.47.2 only' "$NO_BUF_LOG" ||
  _fail "the run must stop at the buf check, not earlier: $(cat "$NO_BUF_LOG")"
[[ -f "$(_marker "$UNREACHABLE")" ]] || _fail "a failed buf install must not delete the existing stubs"

echo "context-proto-gen tests passed"
