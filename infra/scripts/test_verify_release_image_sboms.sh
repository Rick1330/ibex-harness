#!/usr/bin/env bash
# Regression tests for verify-release-image-sboms.sh.
#
# Fixtures are minimal SPDX JSON documents written with jq; no network, Docker
# or signing tooling is involved. The verifier checks digest binding and project
# licence stamping only: per-image SBOMs are unsigned (decision D-A).
#
# Run directly: bash infra/scripts/test_verify_release_image_sboms.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERIFY="$ROOT_DIR/infra/scripts/verify-release-image-sboms.sh"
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

if ! command -v jq >/dev/null 2>&1; then
  echo "FAIL: jq is required to run these fixtures; install jq (for example: apt-get install jq)" >&2
  exit 1
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-verify-release-image-sboms-tests.XXXXXX")"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

run_verify() {
  "$BASH_BIN" "$VERIFY" \
    --manifest "$WORK/manifest.json" \
    --sboms-dir "$WORK/sboms" "$@"
}

exit_code() {
  local status=0
  set +e
  "$@" >"$WORK/last.log" 2>&1
  status=$?
  set -e
  printf '%s\n' "$status"
}

# write_sbom <path> <root-digest> <service> <license> [root-count] [extra-jq-package-array-json]
write_sbom() {
  local path="$1" digest="$2" service="$3" lic="$4" root_count="${5:-1}" extra="${6:-[]}"
  mkdir -p "$(dirname "$path")"
  if (( root_count )); then
    root_json="$(jq -n --arg d "$digest" --arg lic "$lic" --arg n "$root_count" '
      [range(0; ($n | tonumber))
       | {SPDXID: "SPDXRef-DocumentRoot",
          name: (if . == 0 then "ghcr.io/rick1330/ibex-harness-api" else "second-root" end),
          versionInfo: (if . == 0 then $d else "sha256:deadbeef" end),
          licenseDeclared: $lic,
          licenseConcluded: $lic}]')"
  else
    root_json='[]'
  fi
  jq -n \
    --arg digest "$digest" \
    --arg service "$service" \
    --arg lic "$lic" \
    --argjson roots "$root_json" \
    --argjson extra "$extra" '
    {
      spdxVersion: "SPDX-2.3",
      SPDXID: "SPDXRef-DOCUMENT",
      name: ("sbom-" + $service),
      packages: ($roots + [
        {
          SPDXID: "SPDXRef-Package-ibex",
          name: ("ibex-" + $service),
          versionInfo: "0.0.0",
          licenseDeclared: $lic,
          licenseConcluded: $lic
        },
        {
          SPDXID: "SPDXRef-Package-module",
          name: "github.com/Rick1330/ibex-harness/pkg/foo",
          versionInfo: "0.0.0",
          licenseDeclared: $lic,
          licenseConcluded: $lic
        },
        {
          SPDXID: "SPDXRef-Package-authclient",
          name: "authclient",
          versionInfo: "0.0.0",
          licenseDeclared: $lic,
          licenseConcluded: $lic
        },
        {
          SPDXID: "SPDXRef-Package-apierror-py",
          name: "apierror-py",
          versionInfo: "0.0.0",
          licenseDeclared: $lic,
          licenseConcluded: $lic
        },
        {
          SPDXID: "SPDXRef-Package-thirdparty",
          name: "requests",
          versionInfo: "2.31.0",
          licenseDeclared: "NOASSERTION",
          licenseConcluded: "NOASSERTION"
        }
      ] + $extra)
    }' >"$path"
}

reset_fixture() {
  rm -rf "$WORK/sboms" "$WORK/manifest.json" "$WORK/last.log"
  mkdir -p "$WORK/sboms"
}

# --- case 1: normal and memory services verify ------------------------------

reset_fixture
digest_api="sha256:$(printf '1%.0s' {1..64})"
digest_memory="sha256:$(printf '2%.0s' {1..64})"
jq -n --arg a "$digest_api" --arg m "$digest_memory" \
  '{images: {api: $a, memory: $m}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "$digest_api" "api" "Apache-2.0"
write_sbom "$WORK/sboms/memory.sbom.spdx.json" "$digest_memory" "memory" "Apache-2.0 AND MIT"

code="$(exit_code run_verify)"
[[ "$code" == "0" ]] || { cat "$WORK/last.log" >&2; fail "success: expected exit 0, saw $code"; }
grep -Fq "ok      $WORK/sboms/api.sbom.spdx.json $digest_api (Apache-2.0)" "$WORK/last.log" \
  || fail "success: api ok line is missing"
grep -Fq "ok      $WORK/sboms/memory.sbom.spdx.json $digest_memory (Apache-2.0 AND MIT)" "$WORK/last.log" \
  || fail "success: memory ok line is missing"
pass "normal and memory SBOMs verify, and a NOASSERTION third-party package is allowed"

# --- case 2: missing SBOM fails closed --------------------------------------

reset_fixture
jq -n --arg a "$digest_api" '{images: {api: $a}}' >"$WORK/manifest.json"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "missing SBOM: expected exit 1, saw $code"
grep -Fq "missing SBOM for api ($digest_api)" "$WORK/last.log" \
  || fail "missing SBOM: the error message is missing"
pass "a missing SBOM fails closed"

# --- case 3: wrong digest fails closed --------------------------------------

reset_fixture
jq -n --arg a "$digest_api" '{images: {api: $a}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "sha256:wrong" "api" "Apache-2.0"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "wrong digest: expected exit 1, saw $code"
grep -Fq "does not describe api@$digest_api" "$WORK/last.log" \
  || fail "wrong digest: the error message is missing"
pass "a digest-mismatched SBOM fails closed"

# --- case 4: duplicate and missing DocumentRoot fail closed ------------------

reset_fixture
jq -n --arg a "$digest_api" '{images: {api: $a}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "$digest_api" "api" "Apache-2.0" 2
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "duplicate root: expected exit 1, saw $code"
grep -Fq "does not describe api@$digest_api" "$WORK/last.log" \
  || fail "duplicate root: the error message is missing"
pass "a duplicate DocumentRoot fails closed"

reset_fixture
jq -n --arg a "$digest_api" '{images: {api: $a}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "$digest_api" "api" "Apache-2.0" 0
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "missing root: expected exit 1, saw $code"
grep -Fq "does not describe api@$digest_api" "$WORK/last.log" \
  || fail "missing root: the error message is missing"
pass "a missing DocumentRoot fails closed"

# --- case 5: wrong project licence fails closed ------------------------------

reset_fixture
jq -n --arg a "$digest_api" --arg m "$digest_memory" \
  '{images: {api: $a, memory: $m}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "$digest_api" "api" "MIT"
write_sbom "$WORK/sboms/memory.sbom.spdx.json" "$digest_memory" "memory" "Apache-2.0"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "wrong licence: expected exit 1, saw $code"
grep -Fq "does not state Apache-2.0 for its project packages" "$WORK/last.log" \
  || fail "wrong licence: api refusal is missing"
grep -Fq "does not state Apache-2.0 AND MIT for its project packages" "$WORK/last.log" \
  || fail "wrong licence: memory refusal is missing"
if grep -Fq "ok      " "$WORK/last.log"; then
  fail "wrong licence: an ok line was printed"
fi
pass "wrong project licences fail closed for normal and memory services"

# --- case 6: NOASSERTION on a project package fails closed -------------------

reset_fixture
jq -n --arg a "$digest_api" '{images: {api: $a}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "$digest_api" "api" "Apache-2.0"
jq '(.packages[] | select(.name == "authclient") | .licenseDeclared) = "NOASSERTION"' \
  "$WORK/sboms/api.sbom.spdx.json" >"$WORK/sboms/tmp" && mv "$WORK/sboms/tmp" "$WORK/sboms/api.sbom.spdx.json"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "NOASSERTION: expected exit 1, saw $code"
grep -Fq "does not state Apache-2.0 for its project packages" "$WORK/last.log" \
  || fail "NOASSERTION: the refusal message is missing"
pass "a project package still left as NOASSERTION fails closed"

# --- case 7: malformed JSON and non-SPDX documents fail closed ---------------

reset_fixture
jq -n --arg a "$digest_api" '{images: {api: $a}}' >"$WORK/manifest.json"
printf '{not json\n' >"$WORK/sboms/api.sbom.spdx.json"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "malformed JSON: expected exit 1, saw $code"
grep -Fq "is not exactly one JSON object" "$WORK/last.log" \
  || fail "malformed JSON: the error message is missing"

printf '{"spdxVersion":"NOT-SPDX","SPDXID":"SPDXRef-DOCUMENT","packages":[]}\n' \
  >"$WORK/sboms/api.sbom.spdx.json"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "non-SPDX: expected exit 1, saw $code"
grep -Fq "is not an SPDX document" "$WORK/last.log" \
  || fail "non-SPDX: the error message is missing"

printf '{"spdxVersion":"SPDX-2.3","SPDXID":"SPDXRef-OTHER","packages":[]}\n' \
  >"$WORK/sboms/api.sbom.spdx.json"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "wrong SPDXID: expected exit 1, saw $code"
grep -Fq "is not an SPDX document" "$WORK/last.log" \
  || fail "wrong SPDXID: the error message is missing"
pass "malformed JSON and non-SPDX documents fail closed"

# --- case 8: empty images list fails closed ----------------------------------

reset_fixture
printf '{"images":{}}\n' >"$WORK/manifest.json"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "empty manifest: expected exit 1, saw $code"
grep -Fq "manifest has no images" "$WORK/last.log" \
  || fail "empty manifest: the error message is missing"
pass "an empty images list fails closed"

# --- case 9: all services are checked before exiting 1 -----------------------

reset_fixture
digest_good="sha256:$(printf '3%.0s' {1..64})"
jq -n --arg g "$digest_good" '{images: {bad: "sha256:badbadbadbadbadbadbadbadbadbadbadbadbadbadbadbadbadbadbadbadbadb", good: $g}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/good.sbom.spdx.json" "$digest_good" "good" "Apache-2.0"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "all services: expected exit 1, saw $code"
grep -Fq "missing SBOM for bad" "$WORK/last.log" \
  || fail "all services: bad was not reported"
grep -Fq "ok      $WORK/sboms/good.sbom.spdx.json $digest_good (Apache-2.0)" "$WORK/last.log" \
  || fail "all services: good was not reported ok"
pass "every service is checked before the script exits 1"

# --- case 10: manifest digest must be sha256:<64 hex> -----------------------

reset_fixture
jq -n '{images: {api: "latest", nullsvc: null}}' >"$WORK/manifest.json"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "bad manifest digests: expected exit 1, saw $code"
grep -Fq "manifest digest for api is not sha256" "$WORK/last.log" \
  || fail "bad manifest digests: api refusal is missing"
grep -Fq "manifest digest for nullsvc is not sha256" "$WORK/last.log" \
  || fail "bad manifest digests: nullsvc refusal is missing"
pass "manifest values that are not sha256 digests fail closed"

# --- case 11: multi-document SBOM fails closed ------------------------------

reset_fixture
jq -n --arg a "$digest_api" '{images: {api: $a}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "sha256:$(printf '9%.0s' {1..64})" "api" "Apache-2.0"
write_sbom "$WORK/sboms/second.json" "$digest_api" "api" "Apache-2.0"
cat "$WORK/sboms/second.json" >> "$WORK/sboms/api.sbom.spdx.json"
rm -f "$WORK/sboms/second.json"
code="$(exit_code run_verify)"
[[ "$code" == "1" ]] || fail "multi-document SBOM: expected exit 1, saw $code"
grep -Fq "is not exactly one JSON object" "$WORK/last.log" \
  || fail "multi-document SBOM: refusal is missing"
pass "a multi-document SBOM fails closed"

echo "verify release image SBOMs tests: PASS ($PASSED cases)"
