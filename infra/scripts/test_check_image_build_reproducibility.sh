#!/usr/bin/env bash
# Fixture-based regression tests for check-image-build-reproducibility.sh.
#
# The guard passes on the repository tree and fails on targeted mutations:
#   - missing apt/dpkg-log cleanup in a service Dockerfile (including eipp.log.xz)
#   - missing rewrite-timestamp=true in a build output
#   - unpinned setup-buildx-action
#   - missing service in the image-security-refresh matrix
#   - missing SOURCE_DATE_EPOCH action step
#   - missing refresh-postgres job
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GUARD="$ROOT/infra/scripts/check-image-build-reproducibility.sh"
fail=0

pass() { printf 'PASS: %s\n' "$1"; }
bad() {
  printf 'FAIL: %s\n' "$1" >&2
  fail=1
}

fixture="$(mktemp -d)"
cleanup() { rm -rf "$fixture"; }
trap cleanup EXIT

reset_fixture() {
  rm -rf "$fixture"
  mkdir -p "$fixture/.github/workflows"
  local file svc
  for file in "$ROOT"/services/*/Dockerfile; do
    svc="$(basename "$(dirname "$file")")"
    mkdir -p "$fixture/services/$svc"
    cp "$file" "$fixture/services/$svc/Dockerfile"
  done
  cp "$ROOT/.github/workflows/docker-publish.yml" "$fixture/.github/workflows/docker-publish.yml"
  cp "$ROOT/.github/workflows/image-security-refresh.yml" "$fixture/.github/workflows/image-security-refresh.yml"
}

expect_pass() {
  local label="$1" target="$2" out
  if out="$(bash "$GUARD" "$target" 2>&1)"; then
    pass "$label"
  else
    bad "$label: guard failed unexpectedly: ${out//$'\n'/ }"
  fi
}

expect_fail() {
  local label="$1" target="$2" needle="$3" out rc
  set +e
  out="$(bash "$GUARD" "$target" 2>&1)"
  rc=$?
  set -e
  if (( rc == 0 )); then
    bad "$label: guard passed but should have failed"
    return
  fi
  if ! grep -Fq -- "$needle" <<<"$out"; then
    bad "$label: failure did not mention '${needle}': ${out//$'\n'/ }"
    return
  fi
  pass "$label"
}

expect_pass "guard passes on the repository tree" "$ROOT"

reset_fixture
expect_pass "guard passes on an unmutated fixture" "$fixture"

# 1. Missing apt/dpkg log + ldconfig cleanup in a runtime Dockerfile.
reset_fixture
sed -i '/rm -f \/var\/log\/apt\/history\.log/d' "$fixture/services/auth/Dockerfile"
expect_fail "fails when a service Dockerfile misses apt log cleanup" "$fixture" \
  "runtime apt RUN must clean"

# 1b. Commented-out cleanup must not satisfy the guard.
reset_fixture
sed -i 's|^\(  && rm -f /var/log/apt/history.log.*\)$|# \1|' "$fixture/services/auth/Dockerfile"
expect_fail "fails when the cleanup line is commented out" "$fixture" \
  "runtime apt RUN must clean"

# 1c. Cleanup that omits the apt EIPP log must fail the guard.
reset_fixture
sed -i 's| /var/log/apt/eipp\.log\.xz||' "$fixture/services/auth/Dockerfile"
expect_fail "fails when a Dockerfile cleanup omits the apt EIPP log" "$fixture" \
  "runtime apt RUN must clean"

# 2. Missing rewrite-timestamp=true on a build output.
reset_fixture
sed -i '0,/type=docker,dest=\/tmp\/auth.tar,rewrite-timestamp=true/s//type=docker,dest=\/tmp\/auth.tar/' \
  "$fixture/.github/workflows/docker-publish.yml"
expect_fail "fails when a build output drops rewrite-timestamp=true" "$fixture" \
  "rewrite-timestamp=true"

# 3. Unpinned setup-buildx-action (version pin removed).
reset_fixture
sed -i '0,/^          version: v0\.35\.0$/s//          version: unpinned/' \
  "$fixture/.github/workflows/docker-publish.yml"
expect_fail "fails when setup-buildx-action is not pinned" "$fixture" \
  "not pinned to version v0.35.0"

# 3b. An inline comment cannot satisfy provenance: false.
reset_fixture
sed -i '0,/^          provenance: false$/s//          provenance: true # provenance: false/' \
  "$fixture/.github/workflows/docker-publish.yml"
expect_fail "fails when provenance: false is only in a comment" "$fixture" \
  "missing provenance: false"

# 4. Service missing from the image-security-refresh matrix.
reset_fixture
sed -i '/^          - relay$/d' "$fixture/.github/workflows/image-security-refresh.yml"
expect_fail "fails when auth/proxy/relay is missing from the refresh matrix" "$fixture" \
  "refresh-image matrix is missing relay"

# 5. Missing SOURCE_DATE_EPOCH composite action step.
reset_fixture
sed -i '0,/^      - uses: \.\/\.github\/actions\/source-date-epoch$/s//      - name: source-date-epoch removed/' \
  "$fixture/.github/workflows/docker-publish.yml"
expect_fail "fails when a job has no SOURCE_DATE_EPOCH step" "$fixture" \
  "SOURCE_DATE_EPOCH"

# 6. Missing refresh-postgres job.
reset_fixture
sed -i '/^  refresh-postgres:$/,$d' "$fixture/.github/workflows/image-security-refresh.yml"
expect_fail "fails when the refresh-postgres job is missing" "$fixture" \
  "refresh-postgres job is missing"

if (( fail != 0 )); then
  printf 'FAIL: image build reproducibility guard tests failed\n' >&2
  exit 1
fi
printf 'OK: image build reproducibility guard tests passed\n'
