#!/usr/bin/env bash
# test_append_release_exclusions.sh — regression tests for append-release-exclusions.sh.
#
# The Tagged Release workflow appends the ADR-0097 §10 1.0 exclusion list to the
# GitHub Release body after release-please writes the changelog. These cases pin:
#   1. the original body survives (with or without a trailing newline), and the
#      verbatim ADR-0097 §10 bullets are appended once after one blank line;
#   2. a body carrying the complete block is a no-op; marker-only/partial blocks
#      fail closed without editing;
#   3. empty/whitespace bodies receive the block without leading blank lines;
#   4. non-v1 tags (v0.1.x, v2, v10) are skipped without any gh call;
#   5. invalid arguments/repos, missing gh, and gh view/edit failures fail closed;
#   6. the bullet block matches ADR-0097 §10 verbatim in the script and both docs.
#
# A stub `gh` on PATH records view/edit calls and copies the notes file, so no
# GitHub API, release, or network is touched.
#
# Run directly: bash infra/scripts/test_append_release_exclusions.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$ROOT/infra/scripts/append-release-exclusions.sh"
ADR="$ROOT/engineering/adr/0097-v1-supported-profile.md"
BASH_BIN="${BASH:-$(command -v bash)}"

PASSED=0
pass() {
  PASSED=$((PASSED + 1))
  echo "PASS: $*"
}
fail() {
  echo "FAIL: $*" >&2
  exit 1
}

WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-release-exclusions-tests.XXXXXX")"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

STUB_BIN="$WORK/bin"
EMPTY_BIN="$WORK/empty-bin"
mkdir -p "$STUB_BIN" "$EMPTY_BIN"

BODY_FILE="$WORK/body.md"
EDITED_FILE="$WORK/edited.md"
GH_LOG="$WORK/gh.log"

cat >"$STUB_BIN/gh" <<'STUB'
#!/usr/bin/env bash
# Stands in for `gh release view/edit`. view prints $FAKE_BODY_FILE; edit
# copies --notes-file to $FAKE_EDITED_FILE and records the invocation.
set -u
if [[ "${1:-}" != "release" ]]; then
  printf 'stub gh: unsupported invocation: %s\n' "$*" >&2
  exit 99
fi
shift
action="${1:-}"
shift || true
tag="${1:-}"
if [[ -z "$tag" || "$tag" == --* ]]; then
  printf 'stub gh: missing release tag: %s\n' "$*" >&2
  exit 99
fi
shift || true
printf '%s\t%s\t%s\n' "$action" "$tag" "$*" >>"$FAKE_GH_LOG"
case "$action" in
  view)
    if [[ "${FAKE_VIEW_FAIL:-0}" == "1" ]]; then
      printf 'stub gh: release view failed\n' >&2
      exit 1
    fi
    # Real `gh --jq` appends one newline to the string output.
    cat "$FAKE_BODY_FILE"
    printf '\n'
    ;;
  edit)
    if [[ "${FAKE_EDIT_FAIL:-0}" == "1" ]]; then
      printf 'stub gh: release edit failed\n' >&2
      exit 1
    fi
    notes=""
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --notes-file)
          notes="${2:-}"
          shift 2
          ;;
        --repo)
          shift 2
          ;;
        *)
          shift
          ;;
      esac
    done
    if [[ -z "$notes" || ! -f "$notes" ]]; then
      printf 'stub gh: --notes-file missing\n' >&2
      exit 99
    fi
    cp "$notes" "$FAKE_EDITED_FILE"
    ;;
  *)
    printf 'stub gh: unsupported action: %s\n' "$action" >&2
    exit 99
    ;;
esac
STUB
chmod 0755 "$STUB_BIN/gh"

run_script() {
  PATH="$STUB_BIN:$PATH" \
    GITHUB_REPOSITORY="Rick1330/ibex-harness" \
    FAKE_BODY_FILE="$BODY_FILE" \
    FAKE_EDITED_FILE="$EDITED_FILE" \
    FAKE_GH_LOG="$GH_LOG" \
    "$BASH_BIN" "$SCRIPT" "$@"
}

exit_code() {
  local status=0
  set +e
  "$@" >"$WORK/last.log" 2>&1
  status=$?
  set -e
  printf '%s\n' "$status"
}

reset_fixture() {
  : >"$BODY_FILE"
  rm -f "$EDITED_FILE"
  : >"$GH_LOG"
}

# --- case 1: existing body is preserved and the exact block is appended -------

reset_fixture
printf '# v1.2.3\n\nChanges' >"$BODY_FILE" # deliberately no trailing newline
if ! run_script --tag v1.2.3 --repo Rick1330/ibex-harness >"$WORK/success.log" 2>&1; then
  cat "$WORK/success.log" >&2
  fail "success: the script exited non-zero"
fi
[[ -s "$EDITED_FILE" ]] || fail "success: gh release edit did not receive a notes file"
grep -Fq '<!-- ibex-release-exclusions:v1 -->' "$EDITED_FILE" \
  || fail "success: the idempotence marker is missing"
grep -Fq '## 1.0 exclusions' "$EDITED_FILE" \
  || fail "success: the exclusions heading is missing"
printf '# v1.2.3\n\nChanges\n\n<!-- ibex-release-exclusions:v1 -->\n' >"$WORK/expected-prefix.md"
if ! head -c "$(wc -c <"$WORK/expected-prefix.md")" "$EDITED_FILE" |
  cmp -s - "$WORK/expected-prefix.md"; then
  fail "success: the original body was not preserved with blank-line separation"
fi
grep -Fq $'view\tv1.2.3\t--repo Rick1330/ibex-harness --json body --jq .body // ""' "$GH_LOG" \
  || fail "success: gh release view did not receive the exact repo/tag"
grep -Fq $'edit\tv1.2.3\t--repo Rick1330/ibex-harness --notes-file ' "$GH_LOG" \
  || fail "success: gh release edit did not receive the notes file"
pass "existing release body is preserved and the exclusion block is appended"

# The bullet lines must be verbatim from ADR-0097 §10, including the wrapped
# last bullet. Extract the bullet block from both documents and compare exactly.
expected_bullets="$(awk '
  /^\*\*10\. Exclusions/ { in_section = 1; next }
  in_section && /^\*\*11\./ { exit }
  in_section && (/^- / || /^  /) { print }
' "$ADR")"
actual_bullets="$(awk '
  /^## 1\.0 exclusions$/ { in_section = 1; next }
  in_section && (/^- / || /^  /) { print }
' "$EDITED_FILE")"
if [[ -n "$expected_bullets" && "$actual_bullets" == "$expected_bullets" ]]; then
  pass "appended bullets match ADR-0097 §10 verbatim"
else
  fail "appended bullets do not match ADR-0097 §10 verbatim"
fi

deployment_bullets="$(awk '
  /^\*\*Exclusions/ { in_section = 1; next }
  in_section && /^[[:space:]]*$/ { next }
  in_section && (/^- / || /^  /) { print; next }
  in_section { exit }
' "$ROOT/engineering/DEPLOYMENT.md")"
site_bullets="$(awk '
  /^Out of 1\.0 scope/ { in_section = 1; next }
  in_section && /^[[:space:]]*$/ { next }
  in_section && (/^- / || /^  /) { print; next }
  in_section { exit }
' "$ROOT/site/content/docs/12.deployment/05.v1-single-node.md")"
if [[ "$deployment_bullets" == "$expected_bullets" && "$site_bullets" == "$expected_bullets" ]]; then
  pass "engineering and public deployment docs carry ADR-0097 §10 verbatim"
else
  fail "deployment docs do not match ADR-0097 §10 verbatim"
fi

cp "$EDITED_FILE" "$WORK/full-block.md"

reset_fixture
printf '# v1.2.3\n\nChanges\n' >"$BODY_FILE" # normal body ending in newline
if ! run_script --tag v1.2.3 --repo Rick1330/ibex-harness >"$WORK/trailing.log" 2>&1; then
  cat "$WORK/trailing.log" >&2
  fail "trailing newline: the script exited non-zero"
fi
printf '# v1.2.3\n\nChanges\n\n<!-- ibex-release-exclusions:v1 -->\n' >"$WORK/expected-trailing.md"
if ! head -c "$(wc -c <"$WORK/expected-trailing.md")" "$EDITED_FILE" |
  cmp -s - "$WORK/expected-trailing.md"; then
  fail "trailing newline: the block was not separated by exactly one blank line"
fi
pass "a body ending in a newline keeps one blank separator before the block"

# --- case 2: rerun on a body carrying the full block is idempotent -----------

reset_fixture
cp "$WORK/full-block.md" "$BODY_FILE"
if ! run_script --tag v1.2.3 --repo Rick1330/ibex-harness >"$WORK/idempotent.log" 2>&1; then
  cat "$WORK/idempotent.log" >&2
  fail "idempotent: the script exited non-zero"
fi
if grep -q $'^edit\t' "$GH_LOG"; then
  fail "idempotent: gh release edit was called even though the full block was present"
fi
grep -Fq 'already carries the 1.0 exclusions' "$WORK/idempotent.log" \
  || fail "idempotent: the no-op notice is missing"
pass "a body already carrying the complete block is left unchanged"

# --- case 2b: a marker without the full block fails closed -------------------

for partial in marker-only heading-only missing-middle-bullet corrupted-middle-bullet; do
  reset_fixture
  case "$partial" in
    marker-only)
      printf '# v1.2.3\n\n<!-- ibex-release-exclusions:v1 -->\n' >"$BODY_FILE"
      ;;
    heading-only)
      printf '# v1.2.3\n\n<!-- ibex-release-exclusions:v1 -->\n## 1.0 exclusions\n' >"$BODY_FILE"
      ;;
    missing-middle-bullet)
      cat >"$BODY_FILE" <<'EOF'
# v1.2.3

<!-- ibex-release-exclusions:v1 -->
## 1.0 exclusions

Out of 1.0 scope, verbatim from ADR-0097 §10:

- Kubernetes, Helm and any HA topology; no rolling upgrade; a restart is an outage.
- Multi-user authentication. `PrincipalContext` is unsigned and confined to a loopback namespace, so per-user
  authentication and any non-loopback deployment are unsupported.
EOF
      ;;
    corrupted-middle-bullet)
      cat >"$BODY_FILE" <<'EOF'
# v1.2.3

<!-- ibex-release-exclusions:v1 -->
## 1.0 exclusions

Out of 1.0 scope, verbatim from ADR-0097 §10:

- Kubernetes, Helm and any HA topology; no rolling upgrade; a restart is an outage.
- Hosted or measured SLOs; no p99 claim, and no benchmark result is an SLO.
- Response-bound evidence acknowledgement. Evidence is acknowledged post-response, on the durable outbox commit.
- Replaced middle bullet preserving the block line count.
- `DecisionService`, MCP writes (MCP memory is read-only and default-off; MCP operator is not published).
- The platform-tier Console surfaces (ADR-0089). Only the `core` surfaces are in scope.
- ClickHouse and MinIO/S3 projections, the reranker, and the observability stack: optional, default off.
- Multi-user authentication. `PrincipalContext` is unsigned and confined to a loopback namespace, so per-user
  authentication and any non-loopback deployment are unsupported.
EOF
      ;;
    *)
      fail "unexpected partial fixture: $partial"
      ;;
  esac
  code="$(exit_code run_script --tag v1.2.3 --repo Rick1330/ibex-harness)"
  [[ "$code" == "1" ]] || fail "$partial: expected exit 1, saw $code"
  if grep -q $'^edit\t' "$GH_LOG"; then
    fail "$partial: gh release edit was called for a partial block"
  fi
  grep -Fq 'without the complete 1.0 block' "$WORK/last.log" \
    || fail "$partial: the refusal message is missing"
done
pass "a marker without the complete exclusion block fails closed without editing"

# --- case 3: empty/whitespace body receives the block cleanly -----------------

for body_kind in empty whitespace-only; do
  reset_fixture
  if [[ "$body_kind" == "empty" ]]; then
    : >"$BODY_FILE"
  else
    printf ' \n' >"$BODY_FILE"
  fi
  if ! run_script --tag v1.2.3 --repo Rick1330/ibex-harness >"$WORK/empty.log" 2>&1; then
    cat "$WORK/empty.log" >&2
    fail "$body_kind body: the script exited non-zero"
  fi
  [[ "$(head -n 1 "$EDITED_FILE")" == '<!-- ibex-release-exclusions:v1 -->' ]] \
    || fail "$body_kind body: the notes file does not start with the marker"
done
pass "an empty or whitespace-only release body receives the block without a leading blank line"

# --- case 3b: non-v1 releases are left untouched -----------------------------

for skipped_tag in v0.1.0 v2.0.0 v10.0.0; do
  reset_fixture
  printf '# %s\n\nHistorical notes\n' "$skipped_tag" >"$BODY_FILE"
  if ! run_script --tag "$skipped_tag" --repo Rick1330/ibex-harness >"$WORK/skip.log" 2>&1; then
    cat "$WORK/skip.log" >&2
    fail "skip $skipped_tag: the script exited non-zero"
  fi
  if grep -Eq $'^(view|edit)\t' "$GH_LOG"; then
    fail "skip $skipped_tag: the script called gh for a non-v1 release"
  fi
  grep -Fq "skipping release ${skipped_tag}: the 1.0 exclusions apply to v1 releases only" \
    "$WORK/skip.log" || fail "skip $skipped_tag: the skip notice is missing"
done
pass "v0.1.x and future major releases are not edited"

# --- case 4: usage and environment errors fail closed ------------------------

reset_fixture
: >"$BODY_FILE"
code="$(exit_code run_script --tag latest --repo Rick1330/ibex-harness)"
[[ "$code" == "2" ]] || fail "invalid tag: expected exit 2, saw $code"
grep -Fq 'unsupported release tag' "$WORK/last.log" \
  || fail "invalid tag: the refusal message is missing"

code="$(exit_code env -u GITHUB_REPOSITORY PATH="$STUB_BIN:$PATH" \
  FAKE_BODY_FILE="$BODY_FILE" FAKE_EDIT_FAIL=0 FAKE_GH_LOG="$GH_LOG" \
  "$BASH_BIN" "$SCRIPT" --tag v1.2.3)"
[[ "$code" == "2" ]] || fail "missing repo: expected exit 2, saw $code"
grep -Fq -- '--repo or GITHUB_REPOSITORY is required' "$WORK/last.log" \
  || fail "missing repo: the refusal message is missing"

for bad_repo in "not-a-repo" "../repo" "-owner/repo"; do
  code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="$bad_repo" \
    FAKE_BODY_FILE="$BODY_FILE" FAKE_EDIT_FAIL=0 FAKE_GH_LOG="$GH_LOG" \
    "$BASH_BIN" "$SCRIPT" --tag v1.2.3)"
  [[ "$code" == "2" ]] || fail "invalid repo '$bad_repo': expected exit 2, saw $code"
  grep -Fq 'invalid repository' "$WORK/last.log" \
    || fail "invalid repo '$bad_repo': the refusal message is missing"
done

code="$(exit_code env PATH="$EMPTY_BIN" GITHUB_REPOSITORY="Rick1330/ibex-harness" \
  "$BASH_BIN" "$SCRIPT" --tag v1.2.3)"
[[ "$code" == "2" ]] || fail "no gh: expected exit 2, saw $code"
grep -Fq 'gh is not available' "$WORK/last.log" \
  || fail "no gh: the refusal message is missing"
pass "invalid arguments and missing gh are usage errors"

# --- case 5: gh API failures fail closed without editing ---------------------

reset_fixture
printf '# v1.2.3\n' >"$BODY_FILE"
code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="Rick1330/ibex-harness" \
  FAKE_BODY_FILE="$BODY_FILE" FAKE_EDITED_FILE="$EDITED_FILE" FAKE_GH_LOG="$GH_LOG" \
  FAKE_VIEW_FAIL=1 "$BASH_BIN" "$SCRIPT" --tag v1.2.3 --repo Rick1330/ibex-harness)"
[[ "$code" == "1" ]] || fail "view failure: expected exit 1, saw $code"
if grep -q $'^edit\t' "$GH_LOG"; then
  fail "view failure: gh release edit was called after view failed"
fi

: >"$GH_LOG"
code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="Rick1330/ibex-harness" \
  FAKE_BODY_FILE="$BODY_FILE" FAKE_EDITED_FILE="$EDITED_FILE" FAKE_GH_LOG="$GH_LOG" \
  FAKE_EDIT_FAIL=1 "$BASH_BIN" "$SCRIPT" --tag v1.2.3 --repo Rick1330/ibex-harness)"
[[ "$code" == "1" ]] || fail "edit failure: expected exit 1, saw $code"
grep -Fq 'could not update release v1.2.3' "$WORK/last.log" \
  || fail "edit failure: the refusal message is missing"
pass "gh view/edit failures fail closed"

echo "release exclusion append tests: PASS ($PASSED cases)"
