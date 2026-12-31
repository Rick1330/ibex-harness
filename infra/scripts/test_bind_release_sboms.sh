#!/usr/bin/env bash
# Regression tests for bind-release-sboms.sh.
#
# Fixtures are minimal SPDX JSON documents written with jq; no network, Docker
# or signing tooling is involved. The tests cover digest binding, licence
# stamping (including the memory MIT exception), first-party matcher coverage,
# failure paths, and the guarantee that a failed service's original asset is
# left unchanged while every other service is still checked.
#
# Run directly: bash infra/scripts/test_bind_release_sboms.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BIND="$ROOT_DIR/infra/scripts/bind-release-sboms.sh"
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

WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-bind-release-sboms-tests.XXXXXX")"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

run_bind() {
  "$BASH_BIN" "$BIND" \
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

# write_sbom <path> <root-digest> <service> [extra-jq-package-array-json]
write_sbom() {
  local path="$1" digest="$2" service="$3" extra="${4:-[]}"
  mkdir -p "$(dirname "$path")"
  jq -n \
    --arg digest "$digest" \
    --arg service "$service" \
    --argjson extra "$extra" '
    {
      spdxVersion: "SPDX-2.3",
      SPDXID: "SPDXRef-DOCUMENT",
      name: ("sbom-" + $service),
      packages: ([
        {
          SPDXID: "SPDXRef-DocumentRoot",
          name: ("ghcr.io/rick1330/ibex-harness-" + $service),
          versionInfo: $digest,
          licenseDeclared: "NOASSERTION",
          licenseConcluded: "NOASSERTION"
        },
        {
          SPDXID: "SPDXRef-Package-ibex",
          name: ("ibex-" + $service),
          versionInfo: "0.0.0",
          licenseDeclared: "NOASSERTION",
          licenseConcluded: "NOASSERTION"
        },
        {
          SPDXID: "SPDXRef-Package-module",
          name: "github.com/Rick1330/ibex-harness/pkg/foo",
          versionInfo: "0.0.0",
          licenseDeclared: "NOASSERTION",
          licenseConcluded: "NOASSERTION"
        },
        {
          SPDXID: "SPDXRef-Package-authclient",
          name: "authclient",
          versionInfo: "0.0.0",
          licenseDeclared: "NOASSERTION",
          licenseConcluded: "NOASSERTION"
        },
        {
          SPDXID: "SPDXRef-Package-apierror-py",
          name: "apierror-py",
          versionInfo: "0.0.0",
          licenseDeclared: "NOASSERTION",
          licenseConcluded: "NOASSERTION"
        },
        {
          SPDXID: "SPDXRef-Package-thirdparty",
          name: "requests",
          versionInfo: "2.31.0",
          licenseDeclared: "Apache-2.0",
          licenseConcluded: "Apache-2.0"
        }
      ] + $extra)
    }' >"$path"
}

reset_fixture() {
  rm -rf "$WORK/sboms" "$WORK/manifest.json" "$WORK/last.log"
  mkdir -p "$WORK/sboms"
}

# --- case 1: normal service binds, stamps project packages, leaves third-party unchanged

reset_fixture
digest_a="sha256:$(printf 'a%.0s' {1..64})"
jq -n --arg d "$digest_a" '{images: {api: $d}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "$digest_a" "api"

code="$(exit_code run_bind)"
[[ "$code" == "0" ]] || { cat "$WORK/last.log" >&2; fail "normal service: expected exit 0, saw $code"; }
grep -Fq "ok      $WORK/sboms/api.sbom.spdx.json $digest_a (Apache-2.0)" "$WORK/last.log" \
  || fail "normal service: the ok line is missing or malformed"
if ! jq -e '
  ([.packages[]
    | select((.SPDXID | startswith("SPDXRef-DocumentRoot"))
             or (.name | startswith("github.com/Rick1330/ibex-harness"))
             or (.name | test("^(ibex[-_].*|authclient|apierror[-_]py)$")))]
   | length) == 5
  and ([.packages[]
        | select((.SPDXID | startswith("SPDXRef-DocumentRoot"))
                 or (.name | startswith("github.com/Rick1330/ibex-harness"))
                 or (.name | test("^(ibex[-_].*|authclient|apierror[-_]py)$")))
        | select(.licenseDeclared == "Apache-2.0" and .licenseConcluded == "Apache-2.0")]
       | length) == 5
  and ([.packages[] | select(.name == "requests")
        | select(.licenseDeclared == "Apache-2.0" and .licenseConcluded == "Apache-2.0")]
       | length) == 1
' "$WORK/sboms/api.sbom.spdx.json" >/dev/null; then
  cat "$WORK/sboms/api.sbom.spdx.json" >&2
  fail "normal service: project packages were not stamped or third-party changed"
fi
if find "$WORK/sboms" -name '*.tmp*' | grep -q .; then
  fail "normal service: temporary files were left behind"
fi
pass "a normal service binds and stamps every project package, leaving third-party packages alone"

# --- case 2: memory gets the combined Apache-2.0 AND MIT licence -------------

reset_fixture
digest_m="sha256:$(printf 'b%.0s' {1..64})"
jq -n --arg d "$digest_m" '{images: {memory: $d}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/memory.sbom.spdx.json" "$digest_m" "memory"
code="$(exit_code run_bind)"
[[ "$code" == "0" ]] || { cat "$WORK/last.log" >&2; fail "memory: expected exit 0, saw $code"; }
grep -Fq "ok      $WORK/sboms/memory.sbom.spdx.json $digest_m (Apache-2.0 AND MIT)" "$WORK/last.log" \
  || fail "memory: the ok line with the combined licence is missing"
if ! jq -e '
  [.packages[]
   | select((.SPDXID | startswith("SPDXRef-DocumentRoot"))
            or (.name | startswith("github.com/Rick1330/ibex-harness"))
            or (.name | test("^(ibex[-_].*|authclient|apierror[-_]py)$")))
   | select(.licenseDeclared == "Apache-2.0 AND MIT" and .licenseConcluded == "Apache-2.0 AND MIT")]
  | length == 5
' "$WORK/sboms/memory.sbom.spdx.json" >/dev/null; then
  fail "memory: project packages were not stamped with Apache-2.0 AND MIT"
fi
pass "memory is stamped Apache-2.0 AND MIT"

# --- case 3: missing SBOM fails closed ---------------------------------------

reset_fixture
jq -n --arg d "$digest_a" '{images: {api: $d}}' >"$WORK/manifest.json"
code="$(exit_code run_bind)"
[[ "$code" == "1" ]] || fail "missing SBOM: expected exit 1, saw $code"
grep -Fq "missing SBOM for api ($digest_a)" "$WORK/last.log" \
  || fail "missing SBOM: the error message is missing"
if grep -Fq "ok      " "$WORK/last.log"; then
  fail "missing SBOM: an ok line was printed"
fi
pass "a missing SBOM fails closed"

# --- case 4: wrong digest fails closed and leaves the original unchanged -----

reset_fixture
other_digest="sha256:$(printf 'c%.0s' {1..64})"
jq -n --arg d "$digest_a" '{images: {api: $d}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "$other_digest" "api"
before="$(sha256sum "$WORK/sboms/api.sbom.spdx.json")"
code="$(exit_code run_bind)"
[[ "$code" == "1" ]] || fail "wrong digest: expected exit 1, saw $code"
grep -Fq "does not describe api@$digest_a" "$WORK/last.log" \
  || fail "wrong digest: the error message is missing"
after="$(sha256sum "$WORK/sboms/api.sbom.spdx.json")"
[[ "$before" == "$after" ]] || fail "wrong digest: the original SBOM was modified"
if grep -Fq "ok      " "$WORK/last.log"; then
  fail "wrong digest: an ok line was printed"
fi
pass "a digest-mismatched SBOM fails closed without modifying the file"

# --- case 5: duplicate and missing DocumentRoot fail closed ------------------

reset_fixture
jq -n --arg d "$digest_a" '{images: {api: $d}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/api.sbom.spdx.json" "$digest_a" "api" \
  '[{"SPDXID":"SPDXRef-DocumentRoot","name":"second-root","versionInfo":"sha256:deadbeef","licenseDeclared":"NOASSERTION","licenseConcluded":"NOASSERTION"}]'
code="$(exit_code run_bind)"
[[ "$code" == "1" ]] || fail "duplicate root: expected exit 1, saw $code"
grep -Fq "does not describe api@$digest_a" "$WORK/last.log" \
  || fail "duplicate root: the error message is missing"
pass "a duplicate DocumentRoot fails closed"

reset_fixture
jq -n --arg d "$digest_a" '{images: {api: $d}}' >"$WORK/manifest.json"
jq -n '
  {spdxVersion: "SPDX-2.3", SPDXID: "SPDXRef-DOCUMENT", packages: [
    {SPDXID: "SPDXRef-Package-ibex-api", name: "ibex-api", versionInfo: "0",
     licenseDeclared: "NOASSERTION", licenseConcluded: "NOASSERTION"}
  ]}' >"$WORK/sboms/api.sbom.spdx.json"
code="$(exit_code run_bind)"
[[ "$code" == "1" ]] || fail "missing root: expected exit 1, saw $code"
grep -Fq "does not describe api@$digest_a" "$WORK/last.log" \
  || fail "missing root: the error message is missing"
pass "a missing DocumentRoot fails closed"

# --- case 6: malformed JSON fails closed -------------------------------------

reset_fixture
jq -n --arg d "$digest_a" '{images: {api: $d}}' >"$WORK/manifest.json"
printf '{not json\n' >"$WORK/sboms/api.sbom.spdx.json"
code="$(exit_code run_bind)"
[[ "$code" == "1" ]] || fail "malformed JSON: expected exit 1, saw $code"
if grep -Fq "ok      " "$WORK/last.log"; then
  fail "malformed JSON: an ok line was printed"
fi
pass "malformed JSON fails closed"

# --- case 7: all services are checked before exiting 1 -----------------------

reset_fixture
digest_alpha="sha256:$(printf 'd%.0s' {1..64})"
digest_gamma="sha256:$(printf 'e%.0s' {1..64})"
jq -n --arg a "$digest_alpha" --arg g "$digest_gamma" \
  '{images: {alpha: $a, beta: "sha256:ffff", gamma: $g}}' >"$WORK/manifest.json"
write_sbom "$WORK/sboms/alpha.sbom.spdx.json" "$digest_alpha" "alpha"
# beta is intentionally missing
write_sbom "$WORK/sboms/gamma.sbom.spdx.json" "$digest_gamma" "gamma"
code="$(exit_code run_bind)"
[[ "$code" == "1" ]] || fail "all services: expected exit 1, saw $code"
grep -Fq "missing SBOM for beta" "$WORK/last.log" \
  || fail "all services: missing beta was not reported"
grep -Fq "ok      $WORK/sboms/alpha.sbom.spdx.json $digest_alpha (Apache-2.0)" "$WORK/last.log" \
  || fail "all services: alpha was not reported ok"
grep -Fq "ok      $WORK/sboms/gamma.sbom.spdx.json $digest_gamma (Apache-2.0)" "$WORK/last.log" \
  || fail "all services: gamma was not reported ok"
if ! jq -e '[.packages[]
           | select((.SPDXID | startswith("SPDXRef-DocumentRoot"))
                    or (.name | startswith("github.com/Rick1330/ibex-harness"))
                    or (.name | test("^(ibex[-_].*|authclient|apierror[-_]py)$")))
           | select(.licenseConcluded == "Apache-2.0")] | length == 5' \
  "$WORK/sboms/gamma.sbom.spdx.json" >/dev/null; then
  fail "all services: gamma was not stamped despite beta failing"
fi
pass "every service is checked before the script exits 1"

# --- case 8: empty images list fails closed ----------------------------------

reset_fixture
printf '{"images":{}}\n' >"$WORK/manifest.json"
code="$(exit_code run_bind)"
[[ "$code" == "1" ]] || fail "empty manifest: expected exit 1, saw $code"
grep -Fq "manifest has no images" "$WORK/last.log" \
  || fail "empty manifest: the error message is missing"
pass "an empty images list fails closed"

echo "bind release SBOMs tests: PASS ($PASSED cases)"
