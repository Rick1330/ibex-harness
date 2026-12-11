#!/usr/bin/env bash
# test-v1-redis-rotation.sh — deterministic tests for the v1 redis.conf
# rotation recreate logic in the Makefile.
#
# The Makefile records the digest of the redis.conf a successful start used next
# to the generated `.env` (`.redis-conf-applied`), outside the secrets directory
# the generator sweeps to 0444. A later start compares the active digest with
# that record and force-recreates just redis when it differs. This test drives
# the real Makefile with a fake generator and a fake dev-tool, so no stack,
# container or engine is touched.
#
# Covered paths:
#   - first start: no applied digest, no recreate, digest recorded
#   - `make v1-secrets` A->B then `make v1-up`: one recreate, digest updated
#   - two successive starts over a 0444 marker: no recreate, marker rewritten 0600
#   - direct generator B->C then `make v1-up`: one recreate
#   - same digest after the direct generator: no recreate
#   - failed start: digest unchanged; retry recreates
#   - missing digest with a running redis: one recreate, digest rewritten
#   - failing generator: abort before recreate and digest write
#   - a rotation during startup: the marker is discarded, so the next start
#     recreates instead of trusting an unknown configuration
#   - a rotation during the build: recorded as the loaded configuration, and a
#     rollback to the previous password still recreates
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MAKEFILE="$ROOT_DIR/Makefile"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-v1-redis-rotation.XXXXXX")"
export WORK
umask 077
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

PASSED=0
pass() {
  PASSED=$((PASSED + 1))
  printf 'PASS: %s\n' "$*"
}
fail() {
  printf 'FAIL: %s\n' "$*" >&2
  exit 1
}

SECRETS="$WORK/secrets"
CERTS="$WORK/certs"
ENVDIR="$WORK/env"
ENVFILE="$ENVDIR/.env"
NEXT="$WORK/next-redis.conf"
LOG="$WORK/dev-tool.log"
mkdir -p "$SECRETS" "$CERTS" "$ENVDIR"
chmod 0700 "$SECRETS" "$CERTS" "$ENVDIR"

# fake-bash dispatches the two scripts the Makefile invokes. The generator copy
# is controlled by $FAKE_NEXT_CONF; every dev-tool call is recorded.
cat >"$WORK/fake-dev-tool.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >>"$FAKE_DEV_LOG"
# FAKE_ROTATE_ON_UP models a `make v1-secrets` that lands after redis started
# but before the Makefile records the applied digest.
if [[ "$*" == "v1 up -d" && -n "${FAKE_ROTATE_ON_UP:-}" ]]; then
  tmp="$(mktemp "$IBEX_V1_SECRETS_DIR/.redis.conf.XXXXXX")"
  cp "$FAKE_ROTATE_ON_UP" "$tmp"
  chmod 0444 "$tmp"
  mv -f "$tmp" "$IBEX_V1_SECRETS_DIR/redis.conf"
fi
# FAKE_ROTATE_ON_BUILD models a `make v1-secrets` that lands during the build.
if [[ "$*" == "v1 build" && -n "${FAKE_ROTATE_ON_BUILD:-}" ]]; then
  tmp="$(mktemp "$IBEX_V1_SECRETS_DIR/.redis.conf.XXXXXX")"
  cp "$FAKE_ROTATE_ON_BUILD" "$tmp"
  chmod 0444 "$tmp"
  mv -f "$tmp" "$IBEX_V1_SECRETS_DIR/redis.conf"
fi
if [[ "$*" == *"v1 ps -q redis"* ]]; then
  if [[ "${FAKE_REDIS_RUNNING:-0}" == 1 ]]; then echo fake-redis-id; fi
  exit 0
fi
if [[ -n "${FAKE_FAIL_MATCH:-}" && "$*" == *"$FAKE_FAIL_MATCH"* ]]; then
  exit 1
fi
exit 0
SH
chmod +x "$WORK/fake-dev-tool.sh"

cat >"$WORK/fake-bash" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == *gen-v1-secrets.sh ]]; then
  if [[ "${FAKE_FAIL_GEN:-0}" == 1 ]]; then exit 1; fi
  tmp="$(mktemp "$IBEX_V1_SECRETS_DIR/.redis.conf.XXXXXX")"
  cp "$FAKE_NEXT_CONF" "$tmp"
  chmod 0600 "$tmp"
  mv -f "$tmp" "$IBEX_V1_SECRETS_DIR/redis.conf"
  # Mirror gen-v1-secrets.sh: every regular file in the secrets dir is 0444.
  find "$IBEX_V1_SECRETS_DIR" -maxdepth 1 -type f -exec chmod 0444 {} +
  exit 0
fi
if [[ "${1:-}" == *dev-tool.sh ]]; then
  exec "$WORK/fake-dev-tool.sh" "${@:2}"
fi
echo "fake-bash: unexpected invocation: $*" >&2
exit 99
SH
chmod +x "$WORK/fake-bash"

run_make() {
  local target="$1"
  cd "$ROOT_DIR"
  IBEX_V1_SECRETS_DIR="$SECRETS" \
    IBEX_V1_ENV_FILE="$ENVFILE" \
    IBEX_V1_CERTS_DIR="$CERTS" \
    FAKE_NEXT_CONF="$NEXT" \
    FAKE_DEV_LOG="$LOG" \
    FAKE_REDIS_RUNNING="${FAKE_REDIS_RUNNING:-0}" \
    make -f "$MAKEFILE" "$target" BASH="$WORK/fake-bash" DEV_TOOL="$WORK/fake-dev-tool.sh"
}

digest() {
  sha256sum "$SECRETS/redis.conf" | awk '{print $1}'
}

# redis_pass_file VALUE writes the directive gen-v1-secrets would emit.
redis_pass_file() {
  printf 'requirepass %s\n' "$1"
}

applied_digest() {
  cat "$ENVDIR/.redis-conf-applied" 2>/dev/null || true
}

recreates() {
  grep -c -- '--force-recreate redis' "$LOG" 2>/dev/null || true
}

run_or_dump() {
  local target="$1" out="$2"
  if ! run_make "$target" >"$out" 2>&1; then
    cat "$out" >&2
    fail "$target failed"
  fi
}

# 1. First start: no applied digest, no recreate, digest recorded.
redis_pass_file aaaa >"$NEXT"
: >"$LOG"
run_or_dump v1-up "$WORK/up-first.log"
[[ -f "$ENVDIR/.redis-conf-applied" ]] || fail "first start did not record the applied digest"
[[ "$(stat -c %a "$ENVDIR/.redis-conf-applied")" == "600" ]] || fail "applied digest is not mode 0600"
[[ "$(applied_digest)" == "$(digest)" ]] || fail "first start recorded the wrong digest"
if grep -q -- '--force-recreate redis' "$LOG"; then
  fail "first start recreated redis without a recorded digest"
fi
pass "first start records the applied digest without recreating redis"

# 2. A->B via make v1-secrets, then make v1-up: exactly one recreate.
redis_pass_file bbbb >"$NEXT"
run_or_dump v1-secrets "$WORK/secrets-rotate.log"
: >"$LOG"
run_or_dump v1-up "$WORK/up-rotate.log"
[[ "$(recreates)" == "1" ]] || fail "A->B rotation did not recreate redis exactly once (got $(recreates))"
[[ "$(applied_digest)" == "$(digest)" ]] || fail "rotation did not update the applied digest"
pass "A->B rotation via v1-secrets recreates redis exactly once"

# 3. Two successive successful starts: the marker survives an explicit 0444
# chmod and the generator's sweep, is rewritten atomically, and stays 0600.
chmod 0444 "$ENVDIR/.redis-conf-applied"
: >"$LOG"
run_or_dump v1-up "$WORK/up-same.log"
if grep -q -- '--force-recreate redis' "$LOG"; then
  fail "same digest recreated redis"
fi
[[ -f "$ENVDIR/.redis-conf-applied" ]] || fail "second start lost the applied digest"
[[ "$(stat -c %a "$ENVDIR/.redis-conf-applied")" == "600" ]] || fail "second start changed the applied digest mode"
[[ "$(applied_digest)" == "$(digest)" ]] || fail "second start changed the applied digest"
pass "two successive successful starts rewrite the marker over a 0444 file"

# 4. Direct generator B->C, then make v1-up: the durable digest catches it.
redis_pass_file cccc >"$NEXT"
FAKE_NEXT_CONF="$NEXT" IBEX_V1_SECRETS_DIR="$SECRETS" IBEX_V1_ENV_FILE="$ENVFILE" \
  "$WORK/fake-bash" "$ROOT_DIR/infra/scripts/gen-v1-secrets.sh" >/dev/null 2>&1 \
  || fail "direct generator failed"
: >"$LOG"
run_or_dump v1-up "$WORK/up-direct.log"
[[ "$(recreates)" == "1" ]] || fail "direct-generator rotation did not recreate redis exactly once (got $(recreates))"
[[ "$(applied_digest)" == "$(digest)" ]] || fail "direct-generator rotation did not update the applied digest"
pass "direct generator rotation is caught by the applied digest"

# 5. Same digest after the direct generator: no recreate.
: >"$LOG"
run_or_dump v1-up "$WORK/up-direct-same.log"
if grep -q -- '--force-recreate redis' "$LOG"; then
  fail "same digest after a direct generator recreated redis"
fi
pass "same digest after a direct generator does not recreate redis"

# 6. A failed start must not advance the applied digest; the next run retries.
c_digest="$(digest)"
redis_pass_file dddd >"$NEXT"
: >"$LOG"
if FAKE_FAIL_MATCH='v1 wait' run_make v1-up >"$WORK/up-fail.log" 2>&1; then
  fail "v1-up unexpectedly succeeded with the wait failure"
fi
[[ "$(applied_digest)" == "$c_digest" ]] || fail "failed start advanced the applied digest"
pass "a failed start leaves the applied digest unchanged for the next run"

: >"$LOG"
run_or_dump v1-up "$WORK/up-retry.log"
[[ "$(recreates)" == "1" ]] || fail "retry after a failed start did not recreate redis exactly once (got $(recreates))"
[[ "$(applied_digest)" == "$(digest)" ]] || fail "retry did not update the applied digest"
pass "the next start after a failure retries the recreate"

# 7. A missing applied digest while redis is running is treated as changed,
# not trusted. This is the upgrade path for an install created before S06.
rm -f "$ENVDIR/.redis-conf-applied"
: >"$LOG"
FAKE_REDIS_RUNNING=1 run_or_dump v1-up "$WORK/up-missing.log"
[[ "$(recreates)" == "1" ]] || fail "missing digest with a running redis did not recreate (got $(recreates))"
[[ "$(applied_digest)" == "$(digest)" ]] || fail "missing digest was not rewritten after the recreate"
pass "a running redis with no applied digest is recreated and recorded"

# 8. A failing generator must abort before a recreate or a digest write.
: >"$LOG"
before="$(applied_digest)"
if FAKE_FAIL_GEN=1 run_make v1-up >"$WORK/up-gen-fail.log" 2>&1; then
  fail "v1-up succeeded with a failing generator"
fi
[[ "$(recreates)" == "0" ]] || fail "recreated redis after a failed generator"
[[ "$(applied_digest)" == "$before" ]] || fail "advanced the digest after a failed generator"
pass "a failing generator aborts before recreate and digest write"

# 9. A rotation that lands while the containers start makes the loaded
# configuration unknown, so the marker is discarded rather than promoted.
redis_pass_file eeee >"$NEXT"
redis_pass_file ffff >"$WORK/rotated.conf"
f_digest="$(sha256sum "$WORK/rotated.conf" | awk '{print $1}')"
: >"$LOG"
FAKE_ROTATE_ON_UP="$WORK/rotated.conf" run_or_dump v1-up "$WORK/up-race.log"
[[ ! -e "$ENVDIR/.redis-conf-applied" ]] \
  || fail "a startup rotation left a marker for a configuration redis may not have loaded"
[[ "$(digest)" == "$f_digest" ]] || fail "the startup rotation did not reach redis.conf"
pass "a rotation during startup discards the marker instead of recording an unknown configuration"

cp "$WORK/rotated.conf" "$NEXT"
: >"$LOG"
FAKE_REDIS_RUNNING=1 run_or_dump v1-up "$WORK/up-race-next.log"
[[ "$(recreates)" == "1" ]] || fail "the start after a startup rotation did not recreate redis (got $(recreates))"
[[ "$(applied_digest)" == "$f_digest" ]] || fail "the start after a startup rotation did not record the new digest"
pass "the start after a startup rotation recreates redis exactly once"

# 10. A rotation during the build is the configuration redis loads: the marker
# records it, and a rollback to the previous password still recreates.
redis_pass_file ffff >"$NEXT"
redis_pass_file hhhh >"$WORK/build-rotated.conf"
h_digest="$(sha256sum "$WORK/build-rotated.conf" | awk '{print $1}')"
: >"$LOG"
FAKE_ROTATE_ON_BUILD="$WORK/build-rotated.conf" run_or_dump v1-up "$WORK/up-build-race.log"
[[ "$(applied_digest)" == "$h_digest" ]] || fail "a build rotation was not recorded as the loaded configuration"
[[ "$(digest)" == "$h_digest" ]] || fail "the build rotation did not reach redis.conf"
pass "a rotation during the build is recorded as the loaded configuration"

redis_pass_file ffff >"$NEXT"
f_digest="$(sha256sum "$NEXT" | awk '{print $1}')"
: >"$LOG"
FAKE_REDIS_RUNNING=1 run_or_dump v1-up "$WORK/up-build-rollback.log"
[[ "$(recreates)" == "1" ]] || fail "a rollback after a build rotation did not recreate redis (got $(recreates))"
[[ "$(applied_digest)" == "$f_digest" ]] || fail "the rollback did not record the restored digest"
pass "a rollback after a build rotation recreates redis"

printf 'redis rotation tests: %d passed\n' "$PASSED"
