#!/usr/bin/env bash
# test_verify_release_images.sh — regression tests for verify-release-images.sh.
#
# The verifier is the only evidence a tagged release published its images: the
# reusable docker-publish workflow reports green while every publish job is
# skipped, so the release workflow inspects the published artifact instead. A
# guard that silently passes would restore exactly the failure it exists to
# catch, so these cases pin its behaviour:
#
#   1. every service resolves to a sha256 digest signed for the release tag
#      workflow identity passes;
#   2. one absent service fails the run and is named;
#   3. several absent services, separated by a published one, are all reported
#      and the published one is not, so a success cannot mask a miss;
#   4. a digest that is not `sha256:<64 hex>` — truncated, the literal `null`,
#      empty — counts as absent, whatever the registry answered;
#   5. a published digest with no valid signature fails and is named;
#   6. a signature from the wrong workflow identity or issuer fails closed;
#   7. a signature attached to a different digest does not verify the resolved
#      digest;
#   8. missing docker/cosign binaries and invalid tags or arguments are usage
#      errors (exit 2) rather than passes.
#
# Stub `docker` and `cosign` binaries on PATH answer from fixtures, so no
# registry, network, container engine, or Sigstore service is touched.
#
# Run directly: bash infra/scripts/test_verify_release_images.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERIFY="$ROOT_DIR/infra/scripts/verify-release-images.sh"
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

WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-release-images-tests.XXXXXX")"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

STUB_BIN="$WORK/bin"
EMPTY_BIN="$WORK/empty-bin"
NO_COSIGN_BIN="$WORK/no-cosign-bin"
PRESENT="$WORK/present.txt"
SIGNED="$WORK/signed.txt"
COSIGN_LOG="$WORK/cosign.log"
mkdir -p "$STUB_BIN" "$EMPTY_BIN" "$NO_COSIGN_BIN"

GOOD_DIGEST="sha256:$(printf 'a%.0s' {1..64})"
OTHER_DIGEST="sha256:$(printf 'b%.0s' {1..64})"
REPOSITORY="Rick1330/ibex-harness"
EXPECTED_IDENTITY="https://github.com/${REPOSITORY}/.github/workflows/docker-publish.yml@refs/tags/v1.2.3"
EXPECTED_ISSUER="https://token.actions.githubusercontent.com"

cat >"$STUB_BIN/docker" <<'STUB'
#!/usr/bin/env bash
# Stands in for `docker buildx imagetools inspect <ref> --format <template>`.
# Answers from $FAKE_PRESENT, one "<service>" or "<service>=<digest>" per line,
# and exits non-zero for anything absent, which is what a real inspect does.
set -u
if [[ "${1:-}" != "buildx" || "${2:-}" != "imagetools" || "${3:-}" != "inspect" ]]; then
  printf 'stub docker: unsupported invocation: %s\n' "$*" >&2
  exit 99
fi
reference="${4:-}"
service="${reference##*/}"
service="${service%%:*}"
while IFS= read -r line; do
  case "$line" in
    "$service" | "$service="*)
      if [[ "$line" == *=* ]]; then
        printf '"%s"\n' "${line#*=}"
      else
        printf '"%s"\n' "${FAKE_DIGEST}"
      fi
      exit 0
      ;;
  esac
done <"$FAKE_PRESENT"
printf 'stub docker: not found: %s\n' "$reference" >&2
exit 1
STUB
chmod 0755 "$STUB_BIN/docker"
cp "$STUB_BIN/docker" "$NO_COSIGN_BIN/docker"

cat >"$STUB_BIN/cosign" <<'STUB'
#!/usr/bin/env bash
# Stands in for `cosign verify <digest-ref> --certificate-identity <id>
# --certificate-oidc-issuer <issuer>`. Records the exact identity/issuer it was
# asked to enforce and succeeds only when $FAKE_SIGNED carries the digest ref.
set -u
if [[ "${1:-}" != "verify" ]]; then
  printf 'stub cosign: unsupported invocation: %s\n' "$*" >&2
  exit 99
fi
reference="${2:-}"
shift 2
identity=""
issuer=""
while [[ $# -gt 0 ]]; do
  case "$1" in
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
printf '%s\t%s\t%s\n' "$reference" "$identity" "$issuer" >>"$FAKE_COSIGN_LOG"
if [[ -n "${FAKE_EXPECT_IDENTITY:-}" && "$identity" != "$FAKE_EXPECT_IDENTITY" ]]; then
  printf 'stub cosign: identity mismatch: %s\n' "$identity" >&2
  exit 1
fi
if [[ -n "${FAKE_EXPECT_ISSUER:-}" && "$issuer" != "$FAKE_EXPECT_ISSUER" ]]; then
  printf 'stub cosign: issuer mismatch: %s\n' "$issuer" >&2
  exit 1
fi
while IFS= read -r line; do
  if [[ "$line" == "$reference" ]]; then
    exit 0
  fi
done <"$FAKE_SIGNED"
printf 'stub cosign: no signature for %s\n' "$reference" >&2
exit 1
STUB
chmod 0755 "$STUB_BIN/cosign"

# verify runs the verifier against the stubs. Remaining arguments describe what
# the registry holds: "<service>" for a published signed image, or
# "<service>=<digest>" for one that answers with exactly that digest and has a
# signature for it.
verify() {
  local services="$1" tag="$2"
  shift 2
  : >"$PRESENT"
  : >"$SIGNED"
  : >"$COSIGN_LOG"
  local entry service digest
  for entry in "$@"; do
    printf '%s\n' "$entry" >>"$PRESENT"
    service="${entry%%=*}"
    if [[ "$entry" == *=* ]]; then
      digest="${entry#*=}"
    else
      digest="$GOOD_DIGEST"
    fi
    if [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]; then
      printf 'ghcr.io/rick1330/ibex-harness/%s@%s\n' "$service" "$digest" >>"$SIGNED"
    fi
  done
  PATH="$STUB_BIN:$PATH" \
    GITHUB_REPOSITORY="$REPOSITORY" \
    FAKE_PRESENT="$PRESENT" \
    FAKE_SIGNED="$SIGNED" \
    FAKE_COSIGN_LOG="$COSIGN_LOG" \
    FAKE_DIGEST="$GOOD_DIGEST" \
    "$BASH_BIN" "$VERIFY" --tag "$tag" --services "$services"
}

# exit_code prints the status of a command whose failure is the point, with the
# output left in $WORK/last.log for the assertion that follows.
exit_code() {
  local status=0
  set +e
  "$@" >"$WORK/last.log" 2>&1
  status=$?
  set -e
  printf '%s\n' "$status"
}

# --- case 1: every service published and signed ------------------------------

if ! verify "auth,proxy" v1.2.3 auth proxy >"$WORK/all.log" 2>&1; then
  cat "$WORK/all.log" >&2
  fail "all present: the verifier exited non-zero"
fi
grep -q 'verified 2 release images at v1.2.3 with keyless signatures' "$WORK/all.log" \
  || fail "all present: the success message is missing"
expected_line="ghcr.io/rick1330/ibex-harness/auth@${GOOD_DIGEST}"$'\t'"${EXPECTED_IDENTITY}"$'\t'"${EXPECTED_ISSUER}"
if ! grep -Fqx -- "$expected_line" "$COSIGN_LOG"; then
  cat "$COSIGN_LOG" >&2
  fail "all present: cosign was not invoked with the exact release-tag identity and issuer"
fi
pass "every published service resolves and passes keyless verification"
pass "the verifier enforces the docker-publish release-tag identity and GitHub OIDC issuer"

# --- case 2: one service absent --------------------------------------------

if verify "auth,proxy" v1.2.3 auth >"$WORK/one-missing.log" 2>&1; then
  fail "one missing: the verifier exited zero although proxy published nothing"
fi
grep -q 'published no image for: proxy' "$WORK/one-missing.log" \
  || fail "one missing: the absent service was not named"
pass "an absent service fails and is named"

# --- case 3: several absent, one published between them ---------------------

if verify "auth,proxy,api" v1.2.3 proxy >"$WORK/aggregate.log" 2>&1; then
  fail "aggregation: the verifier exited zero although auth and api published nothing"
fi
grep -q 'published no image for: auth api' "$WORK/aggregate.log" \
  || fail "aggregation: not every absent service was named in one line"
missing_lines="$(grep -c 'missing release image:' "$WORK/aggregate.log" || true)"
[[ "$missing_lines" == "2" ]] \
  || fail "aggregation: expected 2 per-service failures, saw $missing_lines"
if grep -q 'published no image for: proxy' "$WORK/aggregate.log"; then
  fail "aggregation: the published service was reported as missing"
fi
pass "several absent services either side of a published one are all reported"

# --- case 4: a digest that is not sha256:<64 hex> ---------------------------

for digest in "sha256:abc" "null" ""; do
  if verify "auth" v1.2.3 "auth=$digest" >"$WORK/malformed.log" 2>&1; then
    fail "malformed digest '$digest': the verifier exited zero"
  fi
  grep -q 'published no image for: auth' "$WORK/malformed.log" \
    || fail "malformed digest '$digest': the service was not named"
done
pass "a digest that is not sha256:<64 hex> counts as a missing image"

# --- case 5: a published digest without a signature --------------------------

: >"$PRESENT"
: >"$SIGNED"
: >"$COSIGN_LOG"
printf 'auth\nproxy\n' >"$PRESENT"
printf 'ghcr.io/rick1330/ibex-harness/auth@%s\n' "$GOOD_DIGEST" >"$SIGNED"
code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="$REPOSITORY" \
  FAKE_PRESENT="$PRESENT" FAKE_SIGNED="$SIGNED" FAKE_COSIGN_LOG="$COSIGN_LOG" \
  FAKE_DIGEST="$GOOD_DIGEST" "$BASH_BIN" "$VERIFY" --tag v1.2.3 --services auth,proxy)"
[[ "$code" == "1" ]] || fail "unsigned digest: expected exit 1, saw $code"
grep -q 'signature verification failed for: proxy' "$WORK/last.log" \
  || fail "unsigned digest: the unverified service was not named"
if grep -q 'signature verification failed for: auth' "$WORK/last.log"; then
  fail "unsigned digest: the signed service was reported as unverified"
fi
pass "a published digest without a valid signature fails and is named"

# --- case 6: wrong identity and wrong issuer fail closed --------------------

for mode in identity issuer; do
  : >"$PRESENT"
  : >"$SIGNED"
  : >"$COSIGN_LOG"
  printf 'auth\n' >"$PRESENT"
  printf 'ghcr.io/rick1330/ibex-harness/auth@%s\n' "$GOOD_DIGEST" >"$SIGNED"
  if [[ "$mode" == "identity" ]]; then
    bad_identity="https://github.com/${REPOSITORY}/.github/workflows/docker-publish.yml@refs/heads/main"
    code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="$REPOSITORY" \
      FAKE_PRESENT="$PRESENT" FAKE_SIGNED="$SIGNED" FAKE_COSIGN_LOG="$COSIGN_LOG" \
      FAKE_DIGEST="$GOOD_DIGEST" FAKE_EXPECT_IDENTITY="$bad_identity" \
      FAKE_EXPECT_ISSUER="$EXPECTED_ISSUER" \
      "$BASH_BIN" "$VERIFY" --tag v1.2.3 --services auth)"
  else
    bad_issuer="https://accounts.google.com"
    code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="$REPOSITORY" \
      FAKE_PRESENT="$PRESENT" FAKE_SIGNED="$SIGNED" FAKE_COSIGN_LOG="$COSIGN_LOG" \
      FAKE_DIGEST="$GOOD_DIGEST" FAKE_EXPECT_IDENTITY="$EXPECTED_IDENTITY" \
      FAKE_EXPECT_ISSUER="$bad_issuer" \
      "$BASH_BIN" "$VERIFY" --tag v1.2.3 --services auth)"
  fi
  [[ "$code" == "1" ]] || fail "$mode mismatch: expected exit 1, saw $code"
  grep -q 'signature verification failed for: auth' "$WORK/last.log" \
    || fail "$mode mismatch: the service was not named"
done
pass "a signature from the wrong workflow identity or issuer fails closed"

# --- case 7: signature is for a different digest -----------------------------

: >"$PRESENT"
: >"$SIGNED"
: >"$COSIGN_LOG"
printf 'auth\n' >"$PRESENT"
printf 'ghcr.io/rick1330/ibex-harness/auth@%s\n' "$OTHER_DIGEST" >"$SIGNED"
code="$(exit_code env PATH="$STUB_BIN:$PATH" GITHUB_REPOSITORY="$REPOSITORY" \
  FAKE_PRESENT="$PRESENT" FAKE_SIGNED="$SIGNED" FAKE_COSIGN_LOG="$COSIGN_LOG" \
  FAKE_DIGEST="$GOOD_DIGEST" "$BASH_BIN" "$VERIFY" --tag v1.2.3 --services auth)"
[[ "$code" == "1" ]] || fail "wrong digest: expected exit 1, saw $code"
grep -q 'signature verification failed for: auth' "$WORK/last.log" \
  || fail "wrong digest: the service was not named"
pass "a signature for a different digest does not verify the resolved digest"

# --- case 8: usage errors are not passes ------------------------------------

for tag in "1.2.3" "v1.2" "latest"; do
  code="$(exit_code verify "auth" "$tag" auth)"
  [[ "$code" == "2" ]] || fail "invalid tag '$tag': expected exit 2, saw $code"
done
grep -q 'unsupported release tag' "$WORK/last.log" \
  || fail "invalid tag: the refusal message is missing"
pass "an invalid release tag is a usage error"

code="$(exit_code env PATH="$EMPTY_BIN" GITHUB_REPOSITORY="$REPOSITORY" \
  "$BASH_BIN" "$VERIFY" --tag v1.2.3 --services auth)"
[[ "$code" == "2" ]] || fail "no docker: expected exit 2, saw $code"
grep -q 'docker is not available' "$WORK/last.log" \
  || fail "no docker: the refusal message is missing"
pass "a host without docker is a usage error"

code="$(exit_code env PATH="$NO_COSIGN_BIN" GITHUB_REPOSITORY="$REPOSITORY" \
  "$BASH_BIN" "$VERIFY" --tag v1.2.3 --services auth)"
[[ "$code" == "2" ]] || fail "no cosign: expected exit 2, saw $code"
grep -q 'cosign is not available' "$WORK/last.log" \
  || fail "no cosign: the refusal message is missing"
pass "a host without cosign is a usage error"

echo "release image verification tests: PASS ($PASSED cases)"
