#!/usr/bin/env bash
# Isolated tests for resolve-source-date-epoch.sh (composite action logic).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$ROOT/infra/scripts/resolve-source-date-epoch.sh"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-epoch-tests.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
pass=0
ok() { pass=$((pass + 1)); }
fail() { echo "FAIL: $*" >&2; exit 1; }

git -C "$WORK" init -q
git -C "$WORK" config user.email test@example.invalid
git -C "$WORK" config user.name Test
printf x > "$WORK/f"
git -C "$WORK" add f
GIT_AUTHOR_DATE='@1700000000 +0000' GIT_COMMITTER_DATE='@1700000000 +0000' \
  git -C "$WORK" commit -q -m init

run_in_repo() {
  local input="$1" envfile="$2"
  (cd "$WORK" && GITHUB_ENV="$envfile" INPUT_EPOCH="$input" bash "$SCRIPT")
}
# Default: commit timestamp
envfile="$WORK/env1"; : > "$envfile"
out="$(run_in_repo "" "$envfile")"
[[ "$out" == "SOURCE_DATE_EPOCH=1700000000" ]] || fail "default output: $out"
grep -Fxq 'SOURCE_DATE_EPOCH=1700000000' "$envfile" || fail "default GITHUB_ENV"; ok

# Explicit timestamp wins
envfile="$WORK/env2"; : > "$envfile"
out="$(run_in_repo "1704067200" "$envfile")"
[[ "$out" == "SOURCE_DATE_EPOCH=1704067200" ]] || fail "explicit output: $out"
grep -Fxq 'SOURCE_DATE_EPOCH=1704067200' "$envfile" || fail "explicit GITHUB_ENV"; ok

# Non-numeric and multiline values fail closed
for bad in "abc" "12 34" $'123\n456'; do
  envfile="$WORK/env-bad"; : > "$envfile"
  if (cd "$WORK" && GITHUB_ENV="$envfile" INPUT_EPOCH="$bad" bash "$SCRIPT" >/dev/null 2>&1); then
    fail "accepted non-numeric input: $bad"
  fi
  [[ ! -s "$envfile" ]] || fail "wrote GITHUB_ENV for invalid input"; ok
done
echo "resolve-source-date-epoch tests: PASS ($pass cases)"
