#!/usr/bin/env bash
# test_verify_release_sbom.sh — regression tests for verify-release-sbom.sh.
#
# The source-tree SBOM is signed with cosign sign-blob under the release.yml
# keyless GitHub OIDC identity. This verifier is the check that fails when the
# bundle is missing, malformed, signed by another workflow or ref, or presented
# without the release tag identity. Stub `cosign` answers from fixtures, so no
# Sigstore service or network is touched.
#
# Run directly: bash infra/scripts/test_verify_release_sbom.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERIFY="$ROOT_DIR/infra/scripts/verify-release-sbom.sh"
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

WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-release-sbom-tests.XXXXXX")"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

STUB_BIN="$WORK/bin"
EMPTY_BIN="$WORK/empty-bin"
COSIGN_LOG="$WORK/cosign.log"
SBOM="$WORK/sbom.spdx.json"
BUNDLE="$WORK/sbom.spdx.json.sigstore"
MISSING="$WORK/not-there"
mkdir -p "$STUB_BIN" "$EMPTY_BIN"
printf '{"spdxVersion":"SPDX-2.3"}\n' >"$SBOM"
printf '{"mediaType":"application/vnd.dev.sigstore.bundle"}\n' >"$BUNDLE"

REPOSITORY="Rick1330/ibex-harness"
EXPECTED_ISSUER="https://token.actions.githubusercontent.com"
TAG_IDENTITY="https://github.com/${REPOSITORY}/.github/workflows/release.yml@refs/tags/v1.2.3"
MAIN_IDENTITY="https://github.com/${REPOSITORY}/.github/workflows/release.yml@refs/heads/main"

cat >"$STUB_BIN/cosign" <<'STUB'
#!/usr/bin/env bash
# Stands in for `cosign verify-blob <file> --bundle <bundle>
# --certificate-identity <id> --certificate-oidc-issuer <issuer>`. Records the
# exact arguments and succeeds unless the fixture asks for a failure.
set -u
if [[ "${1:-}" != "verify-blob" ]]; then
  printf 'stub cosign: unsupported invocation: %s\n' "$*" >&2
  exit 99
fi
file="${2:-}"
shift 2
bundle=""
identity=""
issuer=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --bundle)
      bundle="${2:-}"
      shift 2
      ;;
    --certificate-identity)
      identity="${2:-}"
      shift 2
      ;;
    --certificate-oidc-issuer)
      issuer="${2:-}"
      shift 2
      ;;
    *)
      printf 'stub cosign: unexpected argument: %s\n' "$1" >&2
      exit 99
      ;;
  esac
done
printf '%s\t%s\t%s\t%s\n' "$file" "$bundle" "$identity" "$issuer" >>"$FAKE_COSIGN_LOG"
if [[ "${FAKE_BAD_SIGNATURE:-0}" == "1" ]]; then
  printf 'stub cosign: invalid signature bundle\n' >&2
  exit 1
fi
if [[ -n "${FAKE_EXPECT_IDENTITY:-}" && "$identity" != "$FAKE_EXPECT_IDENTITY" ]]; then
  printf 'stub cosign: identity mismatch: %s\n' "$identity" >&2
  exit 1
fi
if [[ -n "${FAKE_EXPECT_ISSUER:-}" && "$issuer" != "$FAKE_EXPECT_ISSUER" ]]; then
  printf 'stub cosign: issuer mismatch: %s\n' "$issuer" >&2
  exit 1
fi
exit 0
STUB
chmod 0755 "$STUB_BIN/cosign"

run_verify() {
  : >"$COSIGN_LOG"
  PATH="$STUB_BIN:$PATH" \
    GITHUB_REPOSITORY="$REPOSITORY" \
    FAKE_COSIGN_LOG="$COSIGN_LOG" \
    "$BASH_BIN" "$VERIFY" "$@"
}

exit_code() {
  local status=0
  set +e
  "$@" >"$WORK/last.log" 2>&1
  status=$?
  set -e
  printf '%s\n' "$status"
}

# --- case 1: tag-associated bundle verifies ---------------------------------

if ! run_verify --tag v1.2.3 --file "$SBOM" --bundle "$BUNDLE" >"$WORK/tag.log" 2>&1; then
  cat "$WORK/tag.log" >&2
  fail "tag identity: the verifier exited non-zero"
fi
grep -q "verified ${SBOM} with keyless signature from ${TAG_IDENTITY}" "$WORK/tag.log" \
  || fail "tag identity: the success message is missing"
expected_line="${SBOM}"$'\t'"${BUNDLE}"$'\t'"${TAG_IDENTITY}"$'\t'"${EXPECTED_ISSUER}"
if ! grep -Fqx -- "$expected_line" "$COSIGN_LOG"; then
  cat "$COSIGN_LOG" >&2
  fail "tag identity: cosign verify-blob did not receive the exact tag identity and issuer"
fi
pass "a bundle signed by release.yml at the release tag verifies"

# --- case 2: documented workflow_dispatch repair from main ------------------

if ! run_verify --tag v1.2.3 --ref refs/heads/main --file "$SBOM" --bundle "$BUNDLE" >"$WORK/main.log" 2>&1; then
  cat "$WORK/main.log" >&2
  fail "main identity: the verifier exited non-zero"
fi
grep -q "with keyless signature from ${MAIN_IDENTITY}" "$WORK/main.log" \
  || fail "main identity: the success message is missing"
pass "the documented workflow_dispatch repair identity from main verifies"

# --- case 3: identity mismatch fails closed ---------------------------------

: >"$COSIGN_LOG"
code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="$REPOSITORY" \
  FAKE_COSIGN_LOG="$COSIGN_LOG" FAKE_EXPECT_IDENTITY="$TAG_IDENTITY" \
  FAKE_EXPECT_ISSUER="$EXPECTED_ISSUER" \
  "$BASH_BIN" "$VERIFY" --tag v1.2.3 --ref refs/heads/main --file "$SBOM" --bundle "$BUNDLE")"
[[ "$code" == "1" ]] || fail "identity mismatch: expected exit 1, saw $code"
grep -q 'unverified SBOM' "$WORK/last.log" \
  || fail "identity mismatch: the refusal message is missing"
pass "a bundle from the wrong workflow ref fails closed"

# --- case 4: issuer mismatch fails closed -----------------------------------

: >"$COSIGN_LOG"
code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="$REPOSITORY" \
  FAKE_COSIGN_LOG="$COSIGN_LOG" FAKE_EXPECT_IDENTITY="$TAG_IDENTITY" \
  FAKE_EXPECT_ISSUER="https://accounts.google.com" \
  "$BASH_BIN" "$VERIFY" --tag v1.2.3 --file "$SBOM" --bundle "$BUNDLE")"
[[ "$code" == "1" ]] || fail "issuer mismatch: expected exit 1, saw $code"
grep -q 'unverified SBOM' "$WORK/last.log" \
  || fail "issuer mismatch: the refusal message is missing"
pass "a bundle from a non-GitHub OIDC issuer fails closed"

# --- case 5: bad signature bundle fails closed ------------------------------

code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="$REPOSITORY" \
  FAKE_COSIGN_LOG="$COSIGN_LOG" FAKE_BAD_SIGNATURE=1 \
  "$BASH_BIN" "$VERIFY" --tag v1.2.3 --file "$SBOM" --bundle "$BUNDLE")"
[[ "$code" == "1" ]] || fail "bad signature: expected exit 1, saw $code"
grep -q 'unverified SBOM' "$WORK/last.log" \
  || fail "bad signature: the refusal message is missing"
pass "an invalid signature bundle fails closed"

# --- case 6: missing assets fail closed -------------------------------------

code="$(exit_code run_verify --tag v1.2.3 --file "$MISSING" --bundle "$BUNDLE")"
[[ "$code" == "1" ]] || fail "missing SBOM: expected exit 1, saw $code"
grep -q 'missing SBOM asset' "$WORK/last.log" \
  || fail "missing SBOM: the refusal message is missing"

code="$(exit_code run_verify --tag v1.2.3 --file "$SBOM" --bundle "$MISSING")"
[[ "$code" == "1" ]] || fail "missing bundle: expected exit 1, saw $code"
grep -q 'missing SBOM signature bundle' "$WORK/last.log" \
  || fail "missing bundle: the refusal message is missing"
pass "a missing SBOM or signature bundle fails closed"

# --- case 7: usage errors are not passes ------------------------------------

code="$(exit_code env PATH="$EMPTY_BIN" GITHUB_REPOSITORY="$REPOSITORY" \
  "$BASH_BIN" "$VERIFY" --tag v1.2.3 --file "$SBOM" --bundle "$BUNDLE")"
[[ "$code" == "2" ]] || fail "no cosign: expected exit 2, saw $code"
grep -q 'cosign is not available' "$WORK/last.log" \
  || fail "no cosign: the refusal message is missing"

code="$(exit_code run_verify --tag v1.2.3 --ref refs/heads/feature --file "$SBOM" --bundle "$BUNDLE")"
[[ "$code" == "2" ]] || fail "unsupported ref: expected exit 2, saw $code"
grep -q 'unsupported signing ref' "$WORK/last.log" \
  || fail "unsupported ref: the refusal message is missing"

code="$(exit_code run_verify --tag latest --file "$SBOM" --bundle "$BUNDLE")"
[[ "$code" == "2" ]] || fail "invalid tag: expected exit 2, saw $code"
grep -q 'unsupported release tag' "$WORK/last.log" \
  || fail "invalid tag: the refusal message is missing"

code="$(exit_code run_verify --tag v1.2.3 --file "$SBOM")"
[[ "$code" == "2" ]] || fail "missing arguments: expected exit 2, saw $code"
grep -q -- '--file and --bundle are required' "$WORK/last.log" \
  || fail "missing arguments: the refusal message is missing"
pass "missing cosign, unsupported refs, and invalid arguments are usage errors"

echo "release SBOM verification tests: PASS ($PASSED cases)"
