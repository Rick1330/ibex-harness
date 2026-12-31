#!/usr/bin/env bash
# test-v1-backup-credentials.sh — regression tests for the v1 backup-repository
# credential chain.
#
# Twelve properties are guarded here because each protects a secret the profile
# cannot regenerate on its own:
#
#   1. gen-v1-secrets.sh never loses or silently replaces
#      PGBACKREST_REPO1_CIPHER_PASS. That passphrase is the only key to every
#      object in the repository: a regenerated one leaves the repository intact
#      but unreadable, and the operator finds out at restore time.
#   2. A retained passphrase is written back with the quoting and escaping the
#      repository's dotenv reader decodes, so a value containing a space or `#`
#      is not truncated by the next --force.
#   3. pgbackrest-restore.sh delivers the repository credentials to its
#      container in a way that survives a rootful `sudo -n podman` engine, and
#      proves delivery *intact* before it stops Postgres.
#   4. A credential write that fails part way (a full filesystem, a short write)
#      aborts the restore instead of leaving a truncated value that still looks
#      non-empty.
#   5. A direct invocation that selects the v1 profile refuses to stop Postgres
#      when it has no credentials, instead of collecting an empty credential
#      list and skipping the delivery probe.
#   6. The profile dotenv is a fallback for a missing value, not a precondition:
#      an invocation that already holds all three credentials in its environment
#      proceeds when no dotenv exists at all, and still proves delivery before
#      Postgres is stopped.
#   7. Every escape the repository's dotenv reader decodes is emitted on a
#      rewrite, including the carriage return that would otherwise split the
#      retained passphrase across two lines.
#   8. The Redis password is the directive of a generated config file the
#      profile mounts. The compose file carries neither `--requirepass`,
#      `REDISCLI_AUTH`, nor a healthcheck `-a <value>`; the healthcheck reads the
#      mounted directive and sends `AUTH <value>` over stdin. A rendered-config
#      guard rejects any service environment key named REDISCLI_AUTH or
#      REDIS_PASSWORD, and any Redis-process env/command/healthcheck that
#      carries the password. Functional REDIS_URL and broker URLs that still
#      embed the password are a separate profile-wide migration, deliberately
#      excluded here.
#   9. An exported REDIS_PASSWORD that disagrees with the .env value is refused
#      before the config is written. Compose interpolates the environment value
#      first, so the two would give the server and its clients different
#      passwords and nothing would start.
#  10. --force preserves IBEX_CREDENTIALS_MASTER_KEY. It decrypts every org's
#      sealed provider API key, so regenerating it under a convenience flag is
#      data loss the operator discovers when a provider call fails.
#  11. --rotate-master-key rotates it, warns that every affected org must
#      re-submit its provider key, and prints neither the old nor the new value.
#  12. --force preserves IBEX_MEMORY_CREDENTIAL_KEY (ADR-0108). It seals the
#      per-agent memory credential rows, so a regenerated value makes every
#      sealed row undecryptable and the DB lookup fails closed.
#
# The render guard runs on every supported provider. Compose v2 renders JSON;
# standalone podman-compose renders YAML only, so its output is converted with
# the interpreter named in that provider's own entrypoint (PyYAML is its hard
# dependency). No project dependency is added, and a provider that cannot supply
# a parser or a clean conversion fails closed rather than skipping the guard.
#
# Every path is redirected: IBEX_V1_ENV_FILE, IBEX_V1_SECRETS_DIR,
# IBEX_V1_CERTS_DIR and IBEX_V1_PGBACKREST_CONF keep the generator out of the
# profile's real files, and a stub container engine stands in for docker/podman.
# No credential is printed; assertions compare values and report only the case
# name.
#
# Run directly: bash infra/scripts/test-v1-backup-credentials.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GEN="$ROOT_DIR/infra/scripts/gen-v1-secrets.sh"
RESTORE="$ROOT_DIR/infra/scripts/platform/pgbackrest-restore.sh"
DOTENV="$ROOT_DIR/infra/scripts/lib/dotenv.py"
COMPOSE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"

CARRIER_VALUE_MSG='api.environment.SOME_OTHER_KEY carries the Redis password'

# YAML_TO_JSON is the converter render_config pipes to the provider's own
# interpreter. The regression test runs this same program, so a converter that
# stops parsing cannot pass by echoing a fixture.
YAML_TO_JSON='import json
import sys

import yaml


class ComposeLoader(yaml.SafeLoader):
    # Compose treats values as text; keep scalars exactly as written so an
    # unquoted number or boolean is not compared as a different value than the
    # JSON provider emits for the same file.
    pass


ComposeLoader.yaml_implicit_resolvers = {
    first: [
        (tag, regexp)
        for tag, regexp in resolvers
        if tag in {"tag:yaml.org,2002:str", "tag:yaml.org,2002:merge"}
    ]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}

with open(sys.argv[1], encoding="utf-8") as handle:
    json.dump(yaml.load(handle, Loader=ComposeLoader), sys.stdout)'

PASSED=0
pass() {
  PASSED=$((PASSED + 1))
  echo "PASS: $*"
}
fail() {
  echo "FAIL: $*" >&2
  exit 1
}

# failer_stub PATH writes an executable that always exits 1, used to stand in
# for an absent or unsuitable provider/interpreter.
failer_stub() {
  local path="$1"
  printf '#!/bin/sh\nexit 1\n' >"$path"
  chmod +x "$path"
}

# SHA256_HEX_AWK reduces `sha256sum` output to its digest column. Comparisons
# below are byte-exact on that column only, so the filename is never part of one.
# shellcheck disable=SC2016 # single quotes are deliberate: $1 is awk's field, not this shell's.
SHA256_HEX_AWK='{print $1}'

WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-v1-cred-tests.XXXXXX")"
# Every file this harness writes may carry a fixture secret (the .env, the
# password file, the rendered configs). Create them private from the start.
umask 077
redis_sock=""
redis_pw=""
cleanup() {
  if [[ -n "$redis_sock" ]]; then
    { printf 'AUTH %s\nSHUTDOWN NOSAVE\n' "$redis_pw"; } | redis-cli -s "$redis_sock" >/dev/null 2>&1 || true
    rm -f "$redis_sock"
  fi
  chmod -R u+rwX "$WORK" 2>/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT

# --- generator harness -----------------------------------------------------

# gen_env points the generator at one throwaway directory. The bootstrap
# directory is the one path the generator still resolves in the repository; it
# is only created and chmod 0700, and the generator writes nothing into it.
gen_env() {
  local dir="$1"
  mkdir -p "$dir/env"
  IBEX_V1_ENV_FILE="$dir/env/.env"
  IBEX_V1_SECRETS_DIR="$dir/secrets"
  IBEX_V1_CERTS_DIR="$dir/certs"
  IBEX_V1_PGBACKREST_CONF="$dir/pgbackrest.conf"
  export IBEX_V1_ENV_FILE IBEX_V1_SECRETS_DIR IBEX_V1_CERTS_DIR IBEX_V1_PGBACKREST_CONF
}

env_read() {
  python3 "$DOTENV" "$1" <"$IBEX_V1_ENV_FILE"
}

env_sha() {
  sha256sum "$IBEX_V1_ENV_FILE" | awk "$SHA256_HEX_AWK"
}

# seed_env writes a .env holding only the repository passphrase, which is the
# state an existing installation is in when the generator is rerun.
seed_env() {
  printf 'PGBACKREST_REPO1_CIPHER_PASS=%s\n' "$1" >"$IBEX_V1_ENV_FILE"
  chmod 0600 "$IBEX_V1_ENV_FILE"
}

new_cipher() {
  openssl rand -hex 32
}

# seed_master_env writes the state an installation is in when the generator is
# rerun: the repository passphrase and the credentials master key. Both are
# generated values the operator never sees, so the test seeds known ones.
seed_master_env() {
  local cipher="$1" master="$2"
  printf 'PGBACKREST_REPO1_CIPHER_PASS=%s\nIBEX_CREDENTIALS_MASTER_KEY=%s\n' \
    "$cipher" "$master" >"$IBEX_V1_ENV_FILE"
  chmod 0600 "$IBEX_V1_ENV_FILE"
}

# --- case 1: fresh install -------------------------------------------------

dir="$WORK/fresh"
gen_env "$dir"
if ! bash "$GEN" >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "fresh install: generator exited non-zero"
fi
cipher="$(env_read PGBACKREST_REPO1_CIPHER_PASS)"
[[ "$cipher" =~ ^[0-9a-f]{64}$ ]] || fail "fresh install: no 64-hex repository passphrase was generated"
[[ "$(stat -c %a "$IBEX_V1_ENV_FILE")" == "600" ]] || fail "fresh install: .env is not mode 600"
memory_key="$(env_read IBEX_MEMORY_CREDENTIAL_KEY)"
[[ "$(printf '%s' "$memory_key" | base64 -d | wc -c | tr -d ' ')" == "32" ]] \
  || fail "fresh install: IBEX_MEMORY_CREDENTIAL_KEY is not 32 raw bytes"
pass "fresh install generates a repository passphrase and memory credential key"

# --- case 2: --force preserves the existing passphrase ---------------------

dir="$WORK/force"
gen_env "$dir"
cipher="$(new_cipher)"
seed_env "$cipher"
if ! bash "$GEN" --force >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "--force: generator exited non-zero"
fi
[[ "$(env_read PGBACKREST_REPO1_CIPHER_PASS)" == "$cipher" ]] \
  || fail "--force: the existing PGBACKREST_REPO1_CIPHER_PASS was not preserved"
grep -q '^POSTGRES_USER=ibex' "$IBEX_V1_ENV_FILE" \
  || fail "--force: .env was not rewritten from the template"
if [[ -n "$(find "$dir/env" -maxdepth 1 -name '.env.new.*' -print -quit)" ]]; then
  fail "--force: a staged .env temporary file was left behind"
fi
pass "--force keeps the existing repository passphrase"

# --- case 2b: the Redis password is a config directive, not an argv flag ---
#
# `command: ["redis-server", "--requirepass", "${REDIS_PASSWORD}"]` put the
# password in Config.Cmd, and `REDISCLI_AUTH` put it in Config.Env:
# `podman inspect` printed both. The password is now the `requirepass` directive
# of a generated file the profile mounts, and the healthcheck reads that file and
# sends `AUTH <value>` over stdin instead of using an environment variable or a
# command-line argument.

dir="$WORK/redis"
gen_env "$dir"
if ! bash "$GEN" >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "redis config: generator exited non-zero"
fi
redis_conf="$IBEX_V1_SECRETS_DIR/redis.conf"
[[ -f "$redis_conf" ]] || fail "redis config: secrets/redis.conf was not generated"
[[ "$(stat -c %a "$redis_conf")" == "444" ]] \
  || fail "redis config: the container copy is not mode 444 like every other secret"
redis_password="$(env_read REDIS_PASSWORD)"
[[ -n "$redis_password" ]] || fail "redis config: no REDIS_PASSWORD was generated"
[[ "$(grep -c '^requirepass ' "$redis_conf")" == "1" ]] \
  || fail "redis config: expected exactly one requirepass directive"
[[ "$(sed -n 's/^requirepass //p' "$redis_conf")" == "$redis_password" ]] \
  || fail "redis config: the directive does not carry the .env password"
if grep -qF -- "$redis_password" "$dir/out.log"; then
  fail "redis config: the generator printed the password"
fi
redis_digest="$(sha256sum "$redis_conf" | awk '{print $1}')"
if ! bash "$GEN" >"$dir/out2.log" 2>&1; then
  cat "$dir/out2.log" >&2
  fail "redis config: the second generator run failed"
fi
[[ "$(sha256sum "$redis_conf" | awk '{print $1}')" == "$redis_digest" ]] \
  || fail "redis config: redis.conf is not byte-identical across generator runs"
# Comment lines are excluded: this file's own explanation names the flags it
# forbids, and the check is about the directives Compose executes.
if grep -v '^[[:space:]]*#' "$COMPOSE" | grep -q -- '--requirepass'; then
  fail "redis config: the compose command line still carries --requirepass"
fi
if grep -v '^[[:space:]]*#' "$COMPOSE" | grep -q 'REDISCLI_AUTH'; then
  fail "redis config: the compose file still carries REDISCLI_AUTH"
fi
if grep -v '^[[:space:]]*#' "$COMPOSE" | grep -q -- 'redis-cli --no-auth-warning -a'; then
  fail "redis config: the healthcheck still passes the password with -a"
fi
grep -q 'redis.conf:' "$COMPOSE" \
  || fail "redis config: compose does not declare the redis.conf secret"
grep -q '/run/secrets/redis.conf' "$COMPOSE" \
  || fail "redis config: the healthcheck mount path changed"
grep -q 's/^requirepass /AUTH /p' "$COMPOSE" \
  || fail "redis config: the healthcheck does not read the mounted requirepass directive"
grep -q 'echo PING' "$COMPOSE" \
  || fail "redis config: the healthcheck does not send PING"
# The healthcheck passes the raw config value to redis-cli, so a quoted
# requirepass survives the sed transformation and redis-cli's own parser decodes
# it. This is the path a future non-hex password would take.
quoted_line="$(printf '%s\n' 'requirepass "a b"' | sed -n 's/^requirepass /AUTH /p')"
[[ "$quoted_line" == 'AUTH "a b"' ]] \
  || fail "redis config: the healthcheck does not preserve a quoted requirepass value"

# podman_compose_python prints a Python interpreter that can import PyYAML for
# the installed standalone podman-compose, or fails. podman-compose declares
# PyYAML as a hard dependency and its console script names the interpreter that
# owns the package in its shebang, so that interpreter always has it. Wrapper
# scripts fall back to python3 on PATH. Nothing is installed or vendored: the
# provider's own environment is reused instead of adding a project dependency.
podman_compose_python() {
  local entry="" first="" candidate=""
  local -a candidates=()
  entry="$(command -v podman-compose 2>/dev/null || true)"
  if [[ -n "$entry" ]] && IFS= read -r first <"$entry" && [[ "$first" == '#!'* ]]; then
    candidate="${first#\#!}"
    candidate="${candidate%% *}"
    if [[ "$candidate" == */env ]]; then
      candidate="$(command -v "${first#*env }" 2>/dev/null || true)"
    fi
    [[ -n "$candidate" ]] && candidates+=("$candidate")
  fi
  candidate="$(command -v python3 2>/dev/null || true)"
  [[ -n "$candidate" ]] && candidates+=("$candidate")
  for candidate in "${candidates[@]}"; do
    if "$candidate" -c 'import yaml' >/dev/null 2>&1; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

# render_config OUT [extra -f overlay...] renders the profile with the fixture
# .env. `compose config` reads no daemon, so it runs in the static guard job; it
# does need the Compose CLI and plugin.
render_config() {
  local out="$1"; shift
  local -a provider
  if docker compose version >/dev/null 2>&1; then
    provider=(docker compose)
  elif podman compose version >/dev/null 2>&1; then
    provider=(podman compose)
  elif command -v podman-compose >/dev/null 2>&1; then
    provider=(podman-compose)
  else
    fail "redis render: neither 'docker compose', 'podman compose' nor 'podman-compose' is available"
  fi
  local err="$out.err"
  local yaml="$out.yaml"
  if "${provider[@]}" -f "$COMPOSE" "$@" --env-file "$IBEX_V1_ENV_FILE" config --format json >"$out" 2>"$err"; then
    rm -f "$err"
    return 0
  fi
  rm -f "$out"
  # Compose v2 renders JSON; standalone podman-compose renders YAML and has no
  # --format flag. Convert that YAML with the provider's own interpreter, which
  # already ships PyYAML, so the guard still runs instead of being skipped.
  local rc=0
  "${provider[@]}" -f "$COMPOSE" "$@" --env-file "$IBEX_V1_ENV_FILE" config >"$yaml" 2>"$err" || rc=$?
  if [[ "$rc" != 0 ]]; then
    rm -f "$err" "$yaml"
    fail "redis render: compose config failed for $out (stage: provider-yaml, exit $rc)"
  fi
  local python=""
  if ! python="$(podman_compose_python)"; then
    rm -f "$err" "$yaml"
    fail "redis render: ${provider[0]} renders YAML but no interpreter with PyYAML was found; the rendered-profile guard cannot run"
  fi
  rc=0
  printf '%s\n' "$YAML_TO_JSON" | "$python" - "$yaml" >"$out" 2>"$err" || rc=$?
  if [[ "$rc" != 0 ]]; then
    rm -f "$err" "$yaml" "$out"
    fail "redis render: YAML to JSON conversion failed (stage: convert, exit $rc)"
  fi
  rm -f "$err" "$yaml"
}

# guard_redis_env CONFIG PASSWORD_FILE enforces the S06 guard:
#   1. no exact REDISCLI_AUTH or REDIS_PASSWORD key under any service environment;
#   2. the generated password value is absent from the redis service's
#      environment, command and healthcheck.test.
# REDIS_URL and IBEX_API_CELERY_BROKER_URL deliberately still carry the password
# for functional clients; moving those is a separate profile-wide migration and
# is documented in the PR rather than silently allowed here.
guard_redis_env() {
  local config_path="$1" password_file="$2"
  python3 - "$config_path" "$password_file" <<'PY'
import json
import sys
from urllib.parse import unquote

doc = json.load(open(sys.argv[1], encoding="utf-8"))
password = open(sys.argv[2], encoding="utf-8").read().rstrip("\n")
errors = []
allowed_carriers = {"REDIS_URL", "IBEX_API_CELERY_BROKER_URL"}


def strings(value):
    if isinstance(value, str):
        yield value
        yield unquote(value)
    elif isinstance(value, (bool, int, float)) or value is None:
        # YAML coercion can hand us a non-string scalar; compare its text so a
        # password that looks numeric or boolean is still found.
        yield str(value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from strings(item)


for service, body in sorted((doc.get("services") or {}).items()):
    env = (body or {}).get("environment") or {}
    pairs = [item.partition("=")[::2] for item in env] if isinstance(env, list) else list(env.items())
    for key, value in pairs:
        if key in {"REDISCLI_AUTH", "REDIS_PASSWORD"}:
            errors.append(f"{service}.environment.{key} is a Redis credential key")
        elif service != "redis" and key not in allowed_carriers:
            if password and any(password in text for text in strings(value)):
                errors.append(f"{service}.environment.{key} carries the Redis password")

redis = (doc.get("services") or {}).get("redis") or {}
for field in ("environment", "command", "entrypoint"):
    if password and any(password in text for text in strings(redis.get(field))):
        errors.append(f"redis.{field} contains the Redis password")
if password and any(password in text for text in strings((redis.get("healthcheck") or {}).get("test"))):
    errors.append("redis.healthcheck.test contains the Redis password")

if errors:
    print("\n".join(errors))
    sys.exit(1)
PY
}

password_file="$dir/redis-password"
printf '%s\n' "$redis_password" >"$password_file"
chmod 0600 "$password_file"
[[ "$(stat -c %a "$password_file")" == "600" ]] \
  || fail "redis render: the password file is not mode 0600"

# The corrected render must pass the guard.
render_config "$dir/config.json"
[[ "$(stat -c %a "$dir/config.json")" == "600" ]] \
  || fail "redis render: the rendered config is not mode 0600"
guard_redis_env "$dir/config.json" "$password_file" \
  || fail "redis render: the corrected profile violates the Redis environment guard"

# The healthcheck must read the mounted directive and send AUTH/PING; it must
# not use an argv flag, including a runtime-substituted one that the rendered
# JSON cannot show as a literal password.
python3 - "$dir/config.json" <<'PY'
import json
import re
import sys

redis = json.load(open(sys.argv[1], encoding="utf-8"))["services"]["redis"]
test = (redis.get("healthcheck") or {}).get("test")
text = "\n".join(test) if isinstance(test, list) else str(test)
if re.search(r"(^|\s)(-a|--pass)(\s|=|$)", text):
    raise SystemExit(f"redis healthcheck puts a password in argv: {text}")
if "s/^requirepass /AUTH /p" not in text or "redis-cli" not in text or "echo PING" not in text:
    raise SystemExit(f"redis healthcheck does not read the mounted directive and send AUTH/PING: {text}")
PY

# The functional client URLs still carry the password. The guard must not flag
# them; moving those is a separate profile-wide migration. Assert the exact
# carrier set and reject any other non-redis value that carries the password, so
# a future non-URL leak cannot pass as an "allowed" URL.
python3 - "$dir/config.json" "$password_file" <<'PY'
import json
import sys
from urllib.parse import unquote

doc = json.load(open(sys.argv[1], encoding="utf-8"))
password = open(sys.argv[2], encoding="utf-8").read().rstrip("\n")
expected = {
    "api.IBEX_API_CELERY_BROKER_URL",
    "api.REDIS_URL",
    "auth.REDIS_URL",
    "context.REDIS_URL",
    "memory.REDIS_URL",
    "proxy.REDIS_URL",
    "worker.REDIS_URL",
}
actual = set()
for service, body in sorted((doc.get("services") or {}).items()):
    env = (body or {}).get("environment") or {}
    pairs = [item.partition("=")[::2] for item in env] if isinstance(env, list) else list(env.items())
    for key, value in pairs:
        if isinstance(value, str) and password and (password in value or password in unquote(value)):
            actual.add(f"{service}.{key}")
if actual != expected:
    raise SystemExit(f"unexpected password carriers: extra={sorted(actual - expected)} missing={sorted(expected - actual)}")
print("allowed URL carriers:", ", ".join(sorted(actual)))
PY

# assert_guard_rejects NAME OVERLAY EXPECTED renders OVERLAY and asserts the
# guard fails with the exact EXPECTED line.
assert_guard_rejects() {
  local name="$1" overlay="$2" expected="$3"
  render_config "$dir/baseline-$name.json" -f "$overlay"
  if guard_redis_env "$dir/baseline-$name.json" "$password_file" >"$dir/guard-$name.out" 2>&1; then
    fail "redis render: the guard accepted the $name baseline"
  fi
  grep -qxF "$expected" "$dir/guard-$name.out" \
    || fail "redis render: the guard did not report '$expected' for the $name baseline"
}

# Baseline: an exact credential key on the redis service.
cat >"$dir/overlay-key.yml" <<'YAML'
services:
  redis:
    environment:
      REDISCLI_AUTH: ${REDIS_PASSWORD:?REDIS_PASSWORD is required; run make v1-secrets}
YAML
assert_guard_rejects key "$dir/overlay-key.yml" \
  'redis.environment.REDISCLI_AUTH is a Redis credential key'

# Baseline: the password in the redis environment body under a neutral key.
cat >"$dir/overlay-env.yml" <<'YAML'
services:
  redis:
    environment:
      SOME_NEUTRAL_KEY: ${REDIS_PASSWORD}
YAML
assert_guard_rejects env "$dir/overlay-env.yml" \
  'redis.environment contains the Redis password'

# Baseline: the password in the redis command.
cat >"$dir/overlay-command.yml" <<'YAML'
services:
  redis:
    command: ["redis-server", "--requirepass", "${REDIS_PASSWORD}"]
YAML
assert_guard_rejects command "$dir/overlay-command.yml" \
  'redis.command contains the Redis password'

# Baseline: the password in the redis healthcheck body.
python3 - "$dir/overlay-health.yml" "$password_file" <<'PY'
import sys

out, password_file = sys.argv[1], sys.argv[2]
password = open(password_file, encoding="utf-8").read().rstrip("\n")
with open(out, "w", encoding="utf-8") as handle:
    handle.write("services:\n  redis:\n    healthcheck:\n      test:\n")
    handle.write('        - "CMD-SHELL"\n')
    handle.write(f"        - |\n          redis-cli -a '{password}' ping | grep -q PONG\n")
PY
chmod 0600 "$dir/overlay-health.yml"
assert_guard_rejects health "$dir/overlay-health.yml" \
  'redis.healthcheck.test contains the Redis password'

# Baseline: the key-name guard is not redis-specific and covers both names.
cat >"$dir/overlay-api-key.yml" <<'YAML'
services:
  api:
    environment:
      REDIS_PASSWORD: ${REDIS_PASSWORD}
YAML
assert_guard_rejects api-key "$dir/overlay-api-key.yml" \
  'api.environment.REDIS_PASSWORD is a Redis credential key'

cat >"$dir/overlay-auth-key.yml" <<'YAML'
services:
  auth:
    environment:
      REDISCLI_AUTH: ${REDIS_PASSWORD}
YAML
assert_guard_rejects auth-key "$dir/overlay-auth-key.yml" \
  'auth.environment.REDISCLI_AUTH is a Redis credential key'

# Baseline: a non-redis, non-URL carrier is rejected by value.
cat >"$dir/overlay-api-value.yml" <<'YAML'
services:
  api:
    environment:
      SOME_OTHER_KEY: ${REDIS_PASSWORD}
YAML
assert_guard_rejects api-value "$dir/overlay-api-value.yml" \
  "$CARRIER_VALUE_MSG"

# Baseline: entrypoint is argv too.
cat >"$dir/overlay-entrypoint.yml" <<'YAML'
services:
  redis:
    entrypoint: ["/bin/sh", "-c", "exec redis-server --requirepass ${REDIS_PASSWORD}"]
YAML
assert_guard_rejects entrypoint "$dir/overlay-entrypoint.yml" \
  'redis.entrypoint contains the Redis password'

# Baseline: a percent-encoded non-URL carrier still carries the password.
encoded_json="$dir/encoded.json"
encoded_password="$dir/encoded-password"
printf '%s\n' 'p@ss:w/rd' >"$encoded_password"
chmod 0600 "$encoded_password"
python3 - "$encoded_json" <<'PY'
import json
import sys

json.dump(
    {"services": {"api": {"environment": {"SOME_KEY": "redis://:p%40ss%3Aw%2Frd@redis:6379/0"}}}},
    open(sys.argv[1], "w", encoding="utf-8"),
)
PY
if guard_redis_env "$encoded_json" "$encoded_password" >"$dir/guard-encoded.out" 2>&1; then
  fail "redis render: the guard accepted a percent-encoded carrier"
fi
grep -qx 'api.environment.SOME_KEY carries the Redis password' "$dir/guard-encoded.out" \
  || fail "redis render: the guard did not name the percent-encoded carrier"

# The render helper must fail loudly, not skip, when no provider is present.
mkdir -p "$dir/no-provider"
failer_stub "$dir/no-provider/docker"
cp "$dir/no-provider/docker" "$dir/no-provider/podman"
chmod +x "$dir/no-provider/docker" "$dir/no-provider/podman"
if ( PATH="$dir/no-provider" render_config "$dir/no-provider.json" ) >"$dir/no-provider.out" 2>&1; then
  fail "redis render: render_config succeeded without a compose provider"
fi
grep -q "neither 'docker compose', 'podman compose' nor 'podman-compose' is available" "$dir/no-provider.out" \
  || fail "redis render: the no-provider failure was not labelled"

pass "the Redis password is a mounted config directive; env, argv and the corrected render are clean"

# A provider that renders only YAML (standalone podman-compose) must still run
# the credential guard: the render is converted with the provider's own
# interpreter, never skipped.
mkdir -p "$dir/yaml-only"
cat >"$dir/yaml-only/podman-compose" <<'SH'
#!/bin/sh
case "$*" in *"--format json"*) exit 2 ;; esac
printf 'services:\n  redis:\n    image: redis:7.4.2\n'
SH
cat >"$dir/yaml-only/python3" <<'SH'
#!/bin/sh
if [ "${1:-}" = "-c" ]; then exit 0; fi
cat >"$FAKE_CONVERT_PROGRAM"
cat "$FAKE_CONVERTED_JSON"
SH
failer_stub "$dir/yaml-only/docker"
failer_stub "$dir/yaml-only/podman"
chmod +x "$dir/yaml-only/podman-compose" "$dir/yaml-only/python3" \
  "$dir/yaml-only/docker" "$dir/yaml-only/podman"
printf '%s\n' '{"services":{"redis":{"image":"redis:7.4.2"}}}' >"$dir/converted.json"
yaml_rc=0
( PATH="$dir/yaml-only:$PATH" FAKE_CONVERTED_JSON="$dir/converted.json" \
    FAKE_CONVERT_PROGRAM="$dir/convert-program.py" \
    render_config "$dir/yaml-only.json" ) >"$dir/yaml-only.out" 2>&1 || yaml_rc=$?
[[ "$yaml_rc" == 0 ]] || { cat "$dir/yaml-only.out" >&2; fail "a YAML-only provider did not render through its interpreter"; }
guard_redis_env "$dir/yaml-only.json" "$password_file" \
  || fail "the guard rejected a clean converted YAML render"
grep -q 'ComposeLoader' "$dir/convert-program.py" \
  || fail "the converter handed to the provider interpreter does not load YAML"
grep -q 'json.dump' "$dir/convert-program.py" \
  || fail "the converter handed to the provider interpreter does not emit JSON"
[[ ! -e "$dir/yaml-only.json.yaml" && ! -e "$dir/yaml-only.json.err" ]] \
  || fail "a successful render left its temporary YAML or stderr file"
pass "a YAML-only provider renders through its own interpreter, not a skip"

# The same guard must reject a credential key in a converted render.
printf '%s\n' '{"services":{"redis":{"environment":{"REDISCLI_AUTH":"x"}}}}' >"$dir/converted.json"
( PATH="$dir/yaml-only:$PATH" FAKE_CONVERTED_JSON="$dir/converted.json" \
    render_config "$dir/yaml-only.json" ) >"$dir/yaml-only.out" 2>&1 \
  || fail "the second YAML-only render failed"
if guard_redis_env "$dir/yaml-only.json" "$password_file" >"$dir/yaml-guard.out" 2>&1; then
  fail "the guard accepted a Redis credential key in a converted YAML render"
fi
grep -qxF 'redis.environment.REDISCLI_AUTH is a Redis credential key' "$dir/yaml-guard.out" \
  || fail "the converted-render guard did not report the credential key"
pass "the credential guard executes on a YAML provider render"

# ... and the password value under a neutral key, not just the key name.
printf '%s\n' "{\"services\":{\"api\":{\"environment\":{\"SOME_OTHER_KEY\":\"$redis_password\"}}}}" >"$dir/converted.json"
( PATH="$dir/yaml-only:$PATH" FAKE_CONVERTED_JSON="$dir/converted.json" \
    render_config "$dir/yaml-only.json" ) >"$dir/yaml-only.out" 2>&1 \
  || fail "the value-carrier YAML-only render failed"
if guard_redis_env "$dir/yaml-only.json" "$password_file" >"$dir/yaml-value.out" 2>&1; then
  fail "the guard accepted the Redis password under a neutral key in a converted render"
fi
grep -qxF "$CARRIER_VALUE_MSG" "$dir/yaml-value.out" \
  || fail "the converted-render guard did not report the password value"
pass "the converted render is scanned for the password value, not only key names"

# A converter (or any caller) can hand the guard a non-string scalar. The value
# scan must still see it, or a numeric password would pass.
printf '12345\n' >"$dir/int-password"
printf '%s\n' '{"services":{"api":{"environment":{"SOME_OTHER_KEY":12345}}}}' >"$dir/int-scalar.json"
if guard_redis_env "$dir/int-scalar.json" "$dir/int-password" >"$dir/int-scalar.out" 2>&1; then
  fail "the guard skipped a non-string scalar carrying the password"
fi
grep -qxF "$CARRIER_VALUE_MSG" "$dir/int-scalar.out" \
  || fail "the guard did not report the non-string scalar carrier"
pass "the guard scans non-string scalars for the password value"

# The provider's entrypoint shebang must be used before the python3 fallback.
mkdir -p "$dir/shebang-only"
printf '#!/bin/sh\nexit 0\n' >"$dir/shebang-only/parse-yaml"
printf '#!%s\n' "$dir/shebang-only/parse-yaml" >"$dir/shebang-only/podman-compose"
chmod +x "$dir/shebang-only/parse-yaml" "$dir/shebang-only/podman-compose"
discovered=""
discovered="$( PATH="$dir/shebang-only" podman_compose_python )" \
  || fail "interpreter discovery failed for an entrypoint shebang"
[[ "$discovered" == "$dir/shebang-only/parse-yaml" ]] \
  || fail "interpreter discovery ignored the entrypoint shebang (got $discovered)"
pass "interpreter discovery prefers the provider entrypoint shebang"

# The real converter must run in CI, not only where a host happens to have
# PyYAML. The CI job installs a pinned PyYAML and sets this flag.
yaml_py=""
if command -v python3 >/dev/null 2>&1 && python3 -c 'import yaml' >/dev/null 2>&1; then
  yaml_py="$(command -v python3)"
fi
if [[ -z "$yaml_py" && "${IBEX_TEST_REQUIRE_YAML:-0}" == "1" ]]; then
  fail "IBEX_TEST_REQUIRE_YAML=1 but no interpreter with PyYAML was found (install PyYAML for python3)"
fi

if [[ -n "$yaml_py" ]]; then
  cat >"$dir/real-clean.yaml" <<'YAML'
services:
  redis:
    environment:
      REDIS_APPENDONLY: "yes"
YAML
  cat >"$dir/real-key.yaml" <<'YAML'
services:
  redis:
    environment:
      REDISCLI_AUTH: "s3cret"
YAML
  cat >"$dir/real-coerced.yaml" <<'YAML'
services:
  api:
    environment:
      SOME_OTHER_KEY: 12345
YAML
  printf '%s\n' "$YAML_TO_JSON" | "$yaml_py" - "$dir/real-clean.yaml" >"$dir/real-clean.json" \
    || fail "the real converter failed on clean YAML"
  "$yaml_py" - "$dir/real-clean.json" <<'PY' || fail "the real converter did not preserve the value"
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["services"]["redis"]["environment"]["REDIS_APPENDONLY"] == "yes", doc
PY
  printf '%s\n' "$YAML_TO_JSON" | "$yaml_py" - "$dir/real-key.yaml" >"$dir/real-key.json" \
    || fail "the real converter failed on credential-bearing YAML"
  if guard_redis_env "$dir/real-key.json" "$password_file" >"$dir/real-key.out" 2>&1; then
    fail "the guard accepted a credential key parsed by the real converter"
  fi
  grep -qxF 'redis.environment.REDISCLI_AUTH is a Redis credential key' "$dir/real-key.out" \
    || fail "the real converter dropped the credential key before the guard"

  # A bare numeric scalar must stay the text Compose emits, or a numeric
  # password would slip past the value scan.
  printf '12345\n' >"$dir/numeric-password"
  printf '%s\n' "$YAML_TO_JSON" | "$yaml_py" - "$dir/real-coerced.yaml" >"$dir/real-coerced.json" \
    || fail "the real converter failed on a coerced scalar"
  "$yaml_py" - "$dir/real-coerced.json" <<'PY' || fail "the converter coerced a scalar instead of preserving its text"
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["services"]["api"]["environment"]["SOME_OTHER_KEY"] == "12345", doc
PY
  if guard_redis_env "$dir/real-coerced.json" "$dir/numeric-password" >"$dir/real-coerced.out" 2>&1; then
    fail "a numeric YAML scalar evaded the password scan"
  fi
  grep -qxF "$CARRIER_VALUE_MSG" "$dir/real-coerced.out" \
    || fail "the coerced-scalar guard did not report the carrier"
  pass "the real converter preserves scalar text and the guard sees it"

  # Anchors and merge keys must be flattened, or a merged credential key would
  # escape the key-name rule.
  cat >"$dir/real-merge.yaml" <<'YAML'
base: &base
  SOME_OTHER_KEY: "12345"
services:
  api:
    environment:
      <<: *base
YAML
  printf '%s\n' "$YAML_TO_JSON" | "$yaml_py" - "$dir/real-merge.yaml" >"$dir/real-merge.json" \
    || fail "the real converter failed on a merge key"
  "$yaml_py" - "$dir/real-merge.json" <<'PY' || fail "the converter did not flatten a merge key"
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["services"]["api"]["environment"] == {"SOME_OTHER_KEY": "12345"}, doc
PY
  pass "the real converter flattens YAML merge keys"

  # Malformed YAML must fail through the real parser, not only a stub.
  printf 'services: [\n' >"$dir/real-malformed.yaml"
  malformed_rc=0
  printf '%s\n' "$YAML_TO_JSON" | "$yaml_py" - "$dir/real-malformed.yaml" \
    >/dev/null 2>"$dir/real-malformed.err" || malformed_rc=$?
  [[ "$malformed_rc" != 0 ]] || fail "the real converter accepted malformed YAML"
  grep -q 'ParserError\|while parsing' "$dir/real-malformed.err" \
    || fail "the malformed YAML failure was not a parse error"
  pass "the real converter rejects malformed YAML"

  # Same malicious render through both provider shapes: identical verdicts.
  if docker compose version >/dev/null 2>&1; then
    docker compose -f "$COMPOSE" -f "$dir/overlay-api-value.yml" \
      --env-file "$IBEX_V1_ENV_FILE" config --format json >"$dir/parity.json" 2>"$dir/parity-json.err" \
      || { rm -f "$dir/parity-json.err"; fail "parity: the JSON render failed (stage: json)"; }
    docker compose -f "$COMPOSE" -f "$dir/overlay-api-value.yml" \
      --env-file "$IBEX_V1_ENV_FILE" config >"$dir/parity.yaml" 2>"$dir/parity-yaml.err" \
      || { rm -f "$dir/parity-yaml.err"; fail "parity: the YAML render failed (stage: yaml)"; }
    printf '%s\n' "$YAML_TO_JSON" | "$yaml_py" - "$dir/parity.yaml" >"$dir/parity-converted.json" \
      2>"$dir/parity-convert.err" \
      || { rm -f "$dir/parity-convert.err"; fail "parity: the YAML conversion failed (stage: convert)"; }
    rc_json=0
    guard_redis_env "$dir/parity.json" "$password_file" >"$dir/parity-json.out" 2>&1 || rc_json=$?
    rc_yaml=0
    guard_redis_env "$dir/parity-converted.json" "$password_file" >"$dir/parity-yaml.out" 2>&1 || rc_yaml=$?
    [[ "$rc_json" != 0 && "$rc_yaml" != 0 ]] \
      || fail "parity: one provider accepted the credential-bearing render"
    grep -qxF "$CARRIER_VALUE_MSG" "$dir/parity-json.out" \
      || fail "parity: the JSON render did not report the expected verdict"
    grep -qxF "$CARRIER_VALUE_MSG" "$dir/parity-yaml.out" \
      || fail "parity: the converted render did not report the expected verdict"
    diff -u <(sort "$dir/parity-json.out") <(sort "$dir/parity-yaml.out") >/dev/null \
      || fail "parity: the JSON and converted-YAML verdicts differ"
    rm -f "$dir/parity-json.err" "$dir/parity-yaml.err" "$dir/parity-convert.err"
    pass "JSON and converted-YAML renders produce identical guard verdicts"
  fi
else
  echo "SKIP: no interpreter with PyYAML on this host; the real-converter cases did not run"
fi

# A supported provider that cannot supply PyYAML must fail closed, not skip.
mkdir -p "$dir/no-yaml"
cp "$dir/yaml-only/podman-compose" "$dir/no-yaml/podman-compose"
failer_stub "$dir/no-yaml/python3"
failer_stub "$dir/no-yaml/docker"
failer_stub "$dir/no-yaml/podman"
chmod +x "$dir/no-yaml/podman-compose" "$dir/no-yaml/python3" \
  "$dir/no-yaml/docker" "$dir/no-yaml/podman"
noparser_rc=0
( PATH="$dir/no-yaml:$PATH" render_config "$dir/no-yaml.json" ) >"$dir/no-yaml.out" 2>&1 \
  || noparser_rc=$?
[[ "$noparser_rc" != 0 ]] || fail "a YAML-only provider without PyYAML did not fail closed"
grep -q 'no interpreter with PyYAML was found' "$dir/no-yaml.out" \
  || fail "the missing-parser failure was not labelled"
pass "a YAML-only provider without PyYAML fails closed with a labelled error"

leak_bad_raw='y@ml parse/2'
leak_bad_encoded="$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$leak_bad_raw")"

# A failed conversion (malformed YAML) must fail closed, not skip.
mkdir -p "$dir/bad-yaml"
cp "$dir/yaml-only/podman-compose" "$dir/bad-yaml/podman-compose"
cat >"$dir/bad-yaml/python3" <<'SH'
#!/bin/sh
if [ "${1:-}" = "-c" ]; then exit 0; fi
printf 'yaml: parse error near "%s" (%s)\n' "$BAD_YAML_SECRET" "$BAD_YAML_ENCODED" >&2
exit 1
SH
failer_stub "$dir/bad-yaml/docker"
failer_stub "$dir/bad-yaml/podman"
chmod +x "$dir/bad-yaml/podman-compose" "$dir/bad-yaml/python3" \
  "$dir/bad-yaml/docker" "$dir/bad-yaml/podman"
bad_rc=0
( PATH="$dir/bad-yaml:$PATH" BAD_YAML_SECRET="$leak_bad_raw" BAD_YAML_ENCODED="$leak_bad_encoded" \
    render_config "$dir/bad-yaml.json" ) >"$dir/bad-yaml.out" 2>&1 \
  || bad_rc=$?
[[ "$bad_rc" != 0 ]] || fail "a failed YAML conversion did not fail closed"
grep -q 'YAML to JSON conversion failed' "$dir/bad-yaml.out" \
  || fail "the conversion failure was not labelled"
if grep -qF -- "$leak_bad_raw" "$dir/bad-yaml.out"; then
  fail "the conversion failure printed the raw converter error containing the secret"
fi
if grep -qF -- "$leak_bad_encoded" "$dir/bad-yaml.out"; then
  fail "the conversion failure printed the URL-encoded converter secret"
fi
[[ ! -e "$dir/bad-yaml.json.yaml" && ! -e "$dir/bad-yaml.json.err" ]] \
  || fail "a failed conversion left its temporary YAML or stderr file"
pass "a failed YAML conversion fails closed with a labelled error"

# A provider that echoes the password on stderr must not leak it: render
# failures report a fixed stage/status line, never the captured stderr.
mkdir -p "$dir/leaky"
cat >"$dir/leaky/docker" <<'SH'
#!/bin/sh
case "$*" in *"compose version"*) exit 0 ;; esac
printf 'failed to read env file: unterminated quoted value "%s"\n' "$LEAK_VALUE" >&2
printf 'url form: %s\n' "$LEAK_ENCODED" >&2
exit 1
SH
cp "$dir/leaky/docker" "$dir/leaky/podman"
chmod +x "$dir/leaky/docker" "$dir/leaky/podman"
leak_raw='p@ss word/1'
leak_encoded="$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$leak_raw")"
leak_rc=0
( PATH="$dir/leaky:$PATH" LEAK_VALUE="$leak_raw" LEAK_ENCODED="$leak_encoded" \
    render_config "$dir/leaky.json" ) \
  >"$dir/leaky.out" 2>&1 || leak_rc=$?
[[ "$leak_rc" != 0 ]] || fail "a provider that failed did not fail the render"
if grep -qF -- "$leak_raw" "$dir/leaky.out"; then
  fail "the render printed the raw provider error containing the secret"
fi
if grep -qF -- "$leak_encoded" "$dir/leaky.out"; then
  fail "the render printed the URL-encoded provider secret"
fi
grep -q 'compose config failed for' "$dir/leaky.out" \
  || fail "the render failure was not labelled"
[[ ! -e "$dir/leaky.json.err" && ! -e "$dir/leaky.json.yaml" ]] \
  || fail "a failed render left its temporary YAML or stderr file"
pass "provider stderr that echoes the password cannot reach the output"

# --- case 2d: the mount-backed healthcheck authenticates and rejects a wrong password ---
#
# The case is skipped when redis-server/redis-cli are absent. When present it
# uses a unix socket only: no network, no container and no persistent files.
if command -v redis-server >/dev/null 2>&1 && command -v redis-cli >/dev/null 2>&1; then
  redis_sock="$WORK/redis-health.sock"
  redis_pw="$(openssl rand -hex 16)"
  server_conf="$WORK/redis-server.conf"
  {
    printf 'port 0\n'
    printf 'unixsocket %s\n' "$redis_sock"
    printf 'unixsocketperm 700\n'
    printf 'requirepass %s\n' "$redis_pw"
    printf 'daemonize yes\n'
    printf 'pidfile %s\n' "$WORK/redis.pid"
    printf 'logfile %s\n' "$WORK/redis.log"
    printf 'dir %s\n' "$WORK"
    printf 'save ""\n'
    printf 'appendonly no\n'
  } >"$server_conf"
  chmod 0600 "$server_conf"
  if ! redis-server "$server_conf" >/dev/null 2>&1; then
    fail "redis health: could not start the disposable redis-server"
  fi
  for _ in $(seq 1 20); do
    [[ -S "$redis_sock" ]] && break
    sleep 0.1
  done
  good_conf="$WORK/redis-good.conf"
  bad_conf="$WORK/redis-bad.conf"
  printf 'requirepass %s\n' "$redis_pw" >"$good_conf"
  printf 'requirepass %s\n' 'definitely-wrong' >"$bad_conf"
  health_probe() {
    local conf="$1"
    { sed -n 's/^requirepass /AUTH /p' "$conf"; echo PING; } | redis-cli -s "$redis_sock" | grep -qx PONG
  }
  health_probe "$good_conf" || fail "redis health: the correct password did not authenticate"
  if health_probe "$bad_conf"; then
    fail "redis health: a wrong password authenticated"
  fi
  { printf 'AUTH %s\nSHUTDOWN NOSAVE\n' "$redis_pw"; } | redis-cli -s "$redis_sock" >/dev/null 2>&1 || true
  rm -f "$redis_sock"
  redis_sock=""
  pass "the healthcheck authenticates with the mounted directive and rejects a wrong password"
else
  echo 'SKIP: redis health runtime proof (redis-server/redis-cli unavailable)'
fi

# --- case 2c: an exported REDIS_PASSWORD that disagrees is refused ----------
#
# Compose interpolates an exported REDIS_PASSWORD before .env, so the two sources
# can disagree: Redis would get the .env value through redis.conf while
# REDISCLI_AUTH and every REDIS_URL carry the environment one. The conflict is
# refused before the config is written, and neither value is printed.

dir="$WORK/redis-conflict"
gen_env "$dir"
if ! bash "$GEN" >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "redis conflict: the first generator run failed"
fi
redis_conf="$IBEX_V1_SECRETS_DIR/redis.conf"
file_password="$(env_read REDIS_PASSWORD)"
conf_before="$(sha256sum "$redis_conf" | awk "$SHA256_HEX_AWK")"
other_password="$(openssl rand -hex 32)"
if env REDIS_PASSWORD="$other_password" bash "$GEN" >"$dir/out.log" 2>&1; then
  fail "redis conflict: the generator succeeded although the exported REDIS_PASSWORD differs from .env"
fi
grep -q 'REDIS_PASSWORD is set in the environment and differs' "$dir/out.log" \
  || fail "redis conflict: the refusal does not name the variable"
grep -q 'Unset' "$dir/out.log" \
  || fail "redis conflict: the refusal does not tell the operator to unset it"
[[ "$conf_before" == "$(sha256sum "$redis_conf" | awk "$SHA256_HEX_AWK")" ]] \
  || fail "redis conflict: redis.conf was rewritten after the refusal"
for secret in "$file_password" "$other_password"; do
  if grep -qF -- "$secret" "$dir/out.log"; then
    fail "redis conflict: the refusal printed a password value"
  fi
done
if ! env REDIS_PASSWORD="$file_password" bash "$GEN" >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "redis conflict: a matching exported REDIS_PASSWORD was refused"
fi
pass "an exported REDIS_PASSWORD that disagrees with .env is refused before redis.conf is written"

# --- case 2d: --force preserves the credentials master key -----------------
#
# The master key is the AES-256-GCM key-encryption key for org provider
# credentials (ADR-0074). Regenerating it under --force made every sealed
# credential undecryptable, and the operator found out when a provider call
# failed. --force now reuses it; only --rotate-master-key replaces it.

dir="$WORK/master-key"
gen_env "$dir"
cipher="$(new_cipher)"
master="$(openssl rand -base64 32 | tr -d '\n')"
seed_master_env "$cipher" "$master"
if ! bash "$GEN" --force >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "master key: --force exited non-zero"
fi
[[ "$(env_read IBEX_CREDENTIALS_MASTER_KEY)" == "$master" ]] \
  || fail "master key: --force rotated IBEX_CREDENTIALS_MASTER_KEY"
grep -q 'credentials master key preserved' "$dir/out.log" \
  || fail "master key: --force did not say the key was preserved"
if grep -qF -- "$master" "$dir/out.log"; then
  fail "master key: --force printed the key value"
fi
pass "--force keeps the credentials master key"

# --- case 2e: --rotate-master-key rotates explicitly and warns --------------

dir="$WORK/master-key-rotate"
gen_env "$dir"
cipher="$(new_cipher)"
master="$(openssl rand -base64 32 | tr -d '\n')"
seed_master_env "$cipher" "$master"
if ! bash "$GEN" --force --rotate-master-key >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "master key rotation: generator exited non-zero"
fi
rotated="$(env_read IBEX_CREDENTIALS_MASTER_KEY)"
[[ "$rotated" != "$master" ]] || fail "master key rotation: the key was not rotated"
[[ "$(printf '%s' "$rotated" | base64 -d | wc -c | tr -d ' ')" == "32" ]] \
  || fail "master key rotation: the new key is not 32 raw bytes"
[[ "$(env_read PGBACKREST_REPO1_CIPHER_PASS)" == "$cipher" ]] \
  || fail "master key rotation: it changed the repository passphrase too"
grep -q 'WARNING: rotated IBEX_CREDENTIALS_MASTER_KEY' "$dir/out.log" \
  || fail "master key rotation: the warning is missing"
grep -q 're-submit its provider API key' "$dir/out.log" \
  || fail "master key rotation: the warning does not name the consequence"
if grep -qF -- "$master" "$dir/out.log" || grep -qF -- "$rotated" "$dir/out.log"; then
  fail "master key rotation: a key value was printed"
fi
pass "--rotate-master-key rotates explicitly, warns, and never prints the key"

# --- case 2f: --force preserves the memory credential key ------------------
#
# IBEX_MEMORY_CREDENTIAL_KEY seals ibex_core.agent_memory_credentials
# (ADR-0108). Regenerating it under --force would leave every sealed row
# undecryptable and make the context/worker DB lookup fail closed.

dir="$WORK/memory-credential-key"
gen_env "$dir"
cipher="$(new_cipher)"
memory_key="$(openssl rand -base64 32 | tr -d '\n')"
printf 'PGBACKREST_REPO1_CIPHER_PASS=%s\nIBEX_MEMORY_CREDENTIAL_KEY=%s\n' \
  "$cipher" "$memory_key" >"$IBEX_V1_ENV_FILE"
chmod 0600 "$IBEX_V1_ENV_FILE"
if ! bash "$GEN" --force >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "memory credential key: --force exited non-zero"
fi
[[ "$(env_read IBEX_MEMORY_CREDENTIAL_KEY)" == "$memory_key" ]] \
  || fail "memory credential key: --force rotated IBEX_MEMORY_CREDENTIAL_KEY"
grep -q 'memory credential key preserved' "$dir/out.log" \
  || fail "memory credential key: --force did not say the key was preserved"
if grep -qF -- "$memory_key" "$dir/out.log"; then
  fail "memory credential key: --force printed the key value"
fi
pass "--force keeps the memory credential key"

# --- case 2g: --force preserves a custom memory credential key id -----------

dir="$WORK/memory-credential-key-id"
gen_env "$dir"
cipher="$(new_cipher)"
memory_key="$(openssl rand -base64 32 | tr -d '\n')"
printf 'PGBACKREST_REPO1_CIPHER_PASS=%s\nIBEX_MEMORY_CREDENTIAL_KEY=%s\nIBEX_MEMORY_CREDENTIAL_KEY_ID=custom-v2\n' \
  "$cipher" "$memory_key" >"$IBEX_V1_ENV_FILE"
chmod 0600 "$IBEX_V1_ENV_FILE"
if ! bash "$GEN" --force >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "memory credential key id: --force exited non-zero"
fi
[[ "$(env_read IBEX_MEMORY_CREDENTIAL_KEY_ID)" == "custom-v2" ]] \
  || fail "memory credential key id: --force reset IBEX_MEMORY_CREDENTIAL_KEY_ID"
grep -q 'memory credential key id preserved' "$dir/out.log" \
  || fail "memory credential key id: --force did not say the key id was preserved"
pass "--force keeps a custom memory credential key id"

# --- case 3: explicit rotation without the override is refused -------------

dir="$WORK/rotate"
gen_env "$dir"
cipher="$(new_cipher)"
seed_env "$cipher"
before="$(env_sha)"
if bash "$GEN" --rotate-pgbackrest-cipher >"$dir/out.log" 2>&1; then
  fail "--rotate-pgbackrest-cipher: expected a refusal, generator succeeded"
fi
[[ "$before" == "$(env_sha)" ]] || fail "--rotate-pgbackrest-cipher: .env changed after a refusal"
grep -q 'refusing to rotate PGBACKREST_REPO1_CIPHER_PASS' "$dir/out.log" \
  || fail "--rotate-pgbackrest-cipher: refusal message missing"
pass "explicit rotation without the override is refused and leaves .env byte-identical"

# --- case 4: an unreadable .env aborts before anything is rewritten --------

if [[ "$(id -u)" -eq 0 ]]; then
  echo "SKIP: write-only .env case (running as root, which bypasses file modes)"
else
  dir="$WORK/unreadable"
  gen_env "$dir"
  cipher="$(new_cipher)"
  seed_env "$cipher"
  before="$(env_sha)"
  # Write-only, not mode 000: the defect is a .env that is writable (so a
  # rewrite succeeds) but unreadable (so the passphrase cannot be read back).
  chmod 0200 "$IBEX_V1_ENV_FILE"
  if bash "$GEN" --force >"$dir/out.log" 2>&1; then
    chmod 0600 "$IBEX_V1_ENV_FILE"
    fail "unreadable .env: generator succeeded instead of aborting"
  fi
  chmod 0600 "$IBEX_V1_ENV_FILE"
  [[ "$before" == "$(env_sha)" ]] || fail "unreadable .env: the file was overwritten"
  grep -q 'cannot read' "$dir/out.log" || fail "unreadable .env: abort message missing"
  pass "an unreadable .env aborts without overwriting the file"
fi

# --- restore harness -------------------------------------------------------

# write_stub renders a container engine that records its argv (never a value)
# and, for `run`, records whether --env-file points at a live 0600 file with
# the three repository keys.
write_stub() {
  cat >"$1" <<'STUB'
#!/usr/bin/env bash
set -u
log() { printf '%s\n' "$*" >>"$STUB_LOG"; }
# digest reads the value from the environment: a secret never reaches argv.
digest() { printf '%s' "$1" | sha256sum | cut -d' ' -f1; }

# truncate_last_value emulates an engine that could not carry the last value
# whole (a short write, a mangled line): the last credential loses half of its
# value and keeps a non-empty prefix.
truncate_last_value() {
  local file="$1" i keypart valuepart
  local -a lines=()
  mapfile -t lines <"$file"
  for ((i = ${#lines[@]} - 1; i >= 0; i--)); do
    if [[ "${lines[i]}" == PGBACKREST_REPO1_*=* ]]; then
      keypart="${lines[i]%%=*}"
      valuepart="${lines[i]#*=}"
      lines[i]="$keypart=${valuepart:0:${#valuepart}/2}"
      break
    fi
  done
  printf '%s\n' "${lines[@]}" >"$file"
}

first="${1:-}"
[[ -n "$first" ]] && shift
case "$first" in
  volume)
    log "VOLUME $*"
    exit 0
    ;;
  inspect)
    log "INSPECT $*"
    printf 'testnet\n'
    exit 0
    ;;
  compose)
    log "COMPOSE $*"
    case " $* " in
      *" ps "*) printf 'stubcid\n' ;;
    esac
    exit 0
    ;;
  exec)
    log "EXEC $*"
    # The post-restore check asks the cluster for pg_is_in_recovery().
    printf 'f\n'
    exit 0
    ;;
  run)
    log "RUN $*"
    envfile=""
    script=""
    previous=""
    for arg in "$@"; do
      if [[ "$previous" == "--env-file" ]]; then
        envfile="$arg"
      fi
      if [[ "$previous" == "-c" ]]; then
        script="$arg"
      fi
      previous="$arg"
    done
    if [[ -n "$envfile" ]]; then
      {
        printf 'ENVFILE_PATH=%s\n' "$envfile"
        printf 'ENVFILE_EXISTS=%s\n' "$([[ -f "$envfile" ]] && printf yes || printf no)"
        printf 'ENVFILE_MODE=%s\n' "$(stat -c %a "$envfile" 2>/dev/null || printf none)"
        printf 'ENVFILE_KEYS=%s\n' "$(grep -c '^PGBACKREST_REPO1_' "$envfile" 2>/dev/null || printf 0)"
        printf 'ENVFILE_DIGESTS=%s\n' "$(grep -c '^IBEX_CRED_SHA256_PGBACKREST_REPO1_' "$envfile" 2>/dev/null || printf 0)"
        printf 'ENVFILE_LINES=%s\n' "$(grep -c . "$envfile" 2>/dev/null || printf 0)"
      } >>"$STUB_ENV_REPORT"
    fi
    if [[ "${STUB_RUN_RESULT:-0}" != "0" ]]; then
      exit "$STUB_RUN_RESULT"
    fi
    # Emulate the probe container: the engine loads --env-file into the
    # container environment and runs the probe script inside it. STUB_TRUNCATE_ENV
    # makes the engine hand over a truncated value, which is what a short write or
    # a mangling engine would do.
    if [[ -n "$script" && -n "$envfile" && -f "$envfile" ]]; then
      if [[ -n "${STUB_TRUNCATE_ENV:-}" ]]; then
        truncate_last_value "$envfile"
      fi
      while IFS= read -r line; do
        [[ -n "$line" ]] || continue
        export "$line" 2>/dev/null || true
      done <"$envfile"
      printf 'ENVFILE_CIPHER_SHA=%s\n' "$(digest "${PGBACKREST_REPO1_CIPHER_PASS:-}")" >>"$STUB_ENV_REPORT"
      sh -c "$script"
      exit $?
    fi
    exit 0
    ;;
esac
log "OTHER $first $*"
exit 0
STUB
  chmod 0755 "$1"
}

stub_report_value() {
  sed -n "s/^$1=//p" "$STUB_ENV_REPORT" | head -n1
}

# --- case 5: the container receives the credentials through --env-file -----

dir="$WORK/restore-scratch"
mkdir -p "$dir"
printf '[global]\nrepo1-type=s3\n' >"$dir/pgbackrest.conf"
printf 'services: {}\n' >"$dir/compose.yml"
write_stub "$dir/stub-engine"
STUB_LOG="$dir/calls.log"
STUB_ENV_REPORT="$dir/env-report.txt"
export STUB_LOG STUB_ENV_REPORT
: >"$STUB_LOG"
: >"$STUB_ENV_REPORT"

cipher="$(new_cipher)"
s3_key="$(new_cipher)"
s3_secret="$(new_cipher)"
# The exports are scoped to this subshell deliberately: each restore case runs
# the script with its own environment, and a value never reaches the parent
# shell, another case, or a command line.
# shellcheck disable=SC2030,SC2031
if ! (
  export PGBACKREST_REPO1_CIPHER_PASS="$cipher"
  export PGBACKREST_REPO1_S3_KEY="$s3_key"
  export PGBACKREST_REPO1_S3_KEY_SECRET="$s3_secret"
  export PGBACKREST_CONF="$dir/pgbackrest.conf"
  export PGBACKREST_STANZA=ibex-main
  export PGBACKREST_RESTORE_SCRATCH_VOLUME=stubvol
  export COMPOSE_FILE="$dir/compose.yml"
  export IBEX_CONTAINER_CLI="$dir/stub-engine"
  bash "$RESTORE"
) >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "restore scratch: exited non-zero"
fi
grep -q -- '--env-file' "$STUB_LOG" || fail "restore scratch: the container run did not use --env-file"
if grep -q -- ' -e PGBACKREST' "$STUB_LOG"; then
  fail "restore scratch: the container run still forwards credentials by name (-e)"
fi
envfile="$(stub_report_value ENVFILE_PATH)"
[[ -n "$envfile" ]] || fail "restore scratch: no --env-file path was recorded"
[[ "$(stub_report_value ENVFILE_EXISTS)" == "yes" ]] || fail "restore scratch: the credential file was absent during the run"
[[ "$(stub_report_value ENVFILE_MODE)" == "600" ]] || fail "restore scratch: the credential file was not mode 600"
[[ "$(stub_report_value ENVFILE_KEYS)" == "3" ]] || fail "restore scratch: the credential file did not carry all three keys"
[[ "$(stub_report_value ENVFILE_DIGESTS)" == "3" ]] || fail "restore scratch: the credential file did not carry all three digests"
[[ "$(stub_report_value ENVFILE_LINES)" == "6" ]] || fail "restore scratch: the credential file carried extra entries"
[[ ! -e "$envfile" ]] || fail "restore scratch: the credential file was not removed on exit"
for secret in "$cipher" "$s3_key" "$s3_secret"; do
  if grep -qF -- "$secret" "$dir/out.log"; then
    fail "restore scratch: a credential value appeared in the output"
  fi
done
pass "the restore container receives the credentials through a 0600 --env-file that is removed on exit"

# --- case 6: delivery is proven before Postgres is stopped -----------------

dir="$WORK/restore-gate"
mkdir -p "$dir"
printf '[global]\nrepo1-type=s3\n' >"$dir/pgbackrest.conf"
printf 'services: {}\n' >"$dir/compose.yml"
write_stub "$dir/stub-engine"
STUB_LOG="$dir/calls.log"
STUB_ENV_REPORT="$dir/env-report.txt"
export STUB_LOG STUB_ENV_REPORT
: >"$STUB_LOG"
: >"$STUB_ENV_REPORT"

cipher="$(new_cipher)"
# shellcheck disable=SC2030,SC2031
if (
  export PGBACKREST_REPO1_CIPHER_PASS="$cipher"
  export PGBACKREST_CONF="$dir/pgbackrest.conf"
  export PGBACKREST_STANZA=ibex-main
  export COMPOSE_FILE="$dir/compose.yml"
  export IBEX_CONTAINER_CLI="$dir/stub-engine"
  export STUB_RUN_RESULT=1
  bash "$RESTORE"
) >"$dir/out.log" 2>&1; then
  fail "delivery gate: the restore continued although the probe container failed"
fi
grep -q 'did not deliver the repository credentials' "$dir/out.log" \
  || fail "delivery gate: the failure message is missing"
grep -q -- '--entrypoint sh' "$STUB_LOG" || fail "delivery gate: the probe container was not started"
if grep -q ' stop ' "$STUB_LOG"; then
  fail "delivery gate: Postgres was stopped before credential delivery was proven"
fi
pass "a failed credential probe aborts before Postgres is stopped"

# --- case 7: a short credential write aborts before anything is stopped ----

# A full filesystem does not fail the first write: it writes a prefix and then
# errors, which used to leave a truncated last value that the non-empty probe
# accepted. RLIMIT_FSIZE reproduces that exactly, and ignoring SIGXFSZ turns the
# kernel's signal into the ordinary write error a full filesystem raises.
dir="$WORK/restore-short-write"
mkdir -p "$dir/tmp"
printf '[global]\nrepo1-type=s3\n' >"$dir/pgbackrest.conf"
printf 'services: {}\n' >"$dir/compose.yml"
write_stub "$dir/stub-engine"
STUB_LOG="$dir/calls.log"
STUB_ENV_REPORT="$dir/env-report.txt"
export STUB_LOG STUB_ENV_REPORT
: >"$STUB_LOG"
: >"$STUB_ENV_REPORT"

# 470-byte values put the third credential write across the 1 KiB limit, so the
# last value is the one that is cut in half.
long_value="$(printf 'k%.0s' {1..470})"
short_write_cipher="$(new_cipher)"
# shellcheck disable=SC2030,SC2031
if (
  trap '' XFSZ 2>/dev/null || true
  ulimit -f 1
  export TMPDIR="$dir/tmp"
  export PGBACKREST_REPO1_CIPHER_PASS="$short_write_cipher"
  export PGBACKREST_REPO1_S3_KEY="$long_value"
  export PGBACKREST_REPO1_S3_KEY_SECRET="$long_value"
  export PGBACKREST_CONF="$dir/pgbackrest.conf"
  export PGBACKREST_STANZA=ibex-main
  export COMPOSE_FILE="$dir/compose.yml"
  export IBEX_CONTAINER_CLI="$dir/stub-engine"
  bash "$RESTORE"
) >"$dir/out.log" 2>&1; then
  fail "short write: the restore continued although the last credential write failed"
fi
if grep -q ' stop ' "$STUB_LOG"; then
  fail "short write: Postgres was stopped after a truncated credential write"
fi
grep -q 'could not write PGBACKREST_REPO1_S3_KEY_SECRET to the credential file' "$dir/out.log" \
  || fail "short write: the failed write was not reported by name"
[[ ! -s "$STUB_LOG" ]] || fail "short write: the container engine was invoked before the write failure aborted the restore"
[[ -z "$(ls -A "$dir/tmp")" ]] || fail "short write: a truncated credential file was left behind"
pass "a short credential write aborts before the engine is invoked and before Postgres is stopped"

# --- case 8: a truncated value cannot pass the delivery probe --------------

dir="$WORK/restore-truncated"
mkdir -p "$dir"
printf '[global]\nrepo1-type=s3\n' >"$dir/pgbackrest.conf"
printf 'services: {}\n' >"$dir/compose.yml"
write_stub "$dir/stub-engine"
STUB_LOG="$dir/calls.log"
STUB_ENV_REPORT="$dir/env-report.txt"
export STUB_LOG STUB_ENV_REPORT
: >"$STUB_LOG"
: >"$STUB_ENV_REPORT"

cipher="$(new_cipher)"
s3_key="$(new_cipher)"
s3_secret="$(new_cipher)"
# shellcheck disable=SC2030,SC2031
if (
  export PGBACKREST_REPO1_CIPHER_PASS="$cipher"
  export PGBACKREST_REPO1_S3_KEY="$s3_key"
  export PGBACKREST_REPO1_S3_KEY_SECRET="$s3_secret"
  export PGBACKREST_CONF="$dir/pgbackrest.conf"
  export PGBACKREST_STANZA=ibex-main
  export COMPOSE_FILE="$dir/compose.yml"
  export IBEX_CONTAINER_CLI="$dir/stub-engine"
  export STUB_TRUNCATE_ENV=1
  bash "$RESTORE"
) >"$dir/out.log" 2>&1; then
  fail "truncated delivery: the restore continued although the container received a truncated value"
fi
grep -q 'did not deliver the repository credentials intact' "$dir/out.log" \
  || fail "truncated delivery: the integrity failure was not reported"
grep -q -- '--entrypoint sh' "$STUB_LOG" || fail "truncated delivery: the probe container was not started"
if grep -q ' stop ' "$STUB_LOG"; then
  fail "truncated delivery: Postgres was stopped although the delivered value was truncated"
fi
pass "a value truncated in transit fails the probe before Postgres is stopped"

# --- case 9: a retained passphrase with a space and a # survives --force ---

dir="$WORK/force-quoting"
gen_env "$dir"
# Single quotes are literal for the repository's reader, so the effective value
# is `fixture # suffix` and a bare rewrite would decode as `fixture`.
printf "PGBACKREST_REPO1_CIPHER_PASS='fixture # suffix'\n" >"$IBEX_V1_ENV_FILE"
chmod 0600 "$IBEX_V1_ENV_FILE"
before="$(env_read PGBACKREST_REPO1_CIPHER_PASS)"
[[ "$before" == 'fixture # suffix' ]] || fail "quoting: the fixture .env did not decode to the expected value"
if ! bash "$GEN" --force >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "quoting: generator exited non-zero"
fi
after="$(env_read PGBACKREST_REPO1_CIPHER_PASS)"
[[ "$after" == "$before" ]] \
  || fail "quoting: --force changed the value the repository's dotenv reader decodes"
grep -q '^PGBACKREST_REPO1_CIPHER_PASS="' "$IBEX_V1_ENV_FILE" \
  || fail "quoting: the retained passphrase was written back unquoted"
pass "--force preserves a passphrase containing a space and a # byte for byte"

# --- case 10: a direct v1 invocation without credentials refuses -----------

dir="$WORK/restore-no-credentials"
mkdir -p "$dir"
printf '[global]\nrepo1-type=s3\n' >"$dir/pgbackrest.conf"
write_stub "$dir/stub-engine"
STUB_LOG="$dir/calls.log"
STUB_ENV_REPORT="$dir/env-report.txt"
export STUB_LOG STUB_ENV_REPORT
: >"$STUB_LOG"
: >"$STUB_ENV_REPORT"

# COMPOSE_FILE selects the generated v1 profile, which loads the repository
# credentials from the dotenv beside it, but this shell exports none of them.
# shellcheck disable=SC2030,SC2031
if (
  unset PGBACKREST_REPO1_CIPHER_PASS PGBACKREST_REPO1_S3_KEY PGBACKREST_REPO1_S3_KEY_SECRET
  export PGBACKREST_CONF="$dir/pgbackrest.conf"
  export PGBACKREST_STANZA=ibex-main
  export COMPOSE_FILE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
  export IBEX_V1_ENV="$dir/absent.env"
  export IBEX_CONTAINER_CLI="$dir/stub-engine"
  bash "$RESTORE"
) >"$dir/out.log" 2>&1; then
  fail "no credentials: the restore continued although the v1 profile was selected without credentials"
fi
grep -q 'make v1-restore' "$dir/out.log" \
  || fail "no credentials: the refusal did not point at the v1 wrapper"
[[ ! -s "$STUB_LOG" ]] \
  || fail "no credentials: the container engine was invoked before the credentials were validated"
pass "a direct v1 invocation without credentials refuses before the engine is asked to stop"

# --- case 11: the same invocation loads them from the profile dotenv -------

dir="$WORK/restore-v1-env"
mkdir -p "$dir"
printf '[global]\nrepo1-type=s3\n' >"$dir/pgbackrest.conf"
write_stub "$dir/stub-engine"
# The three credentials as the v1 profile stores them. The passphrase carries a
# space and a # so the loader has to decode the dotenv the way Compose does.
cat >"$dir/.env" <<'ENV'
IBEX_OBJECTSTORE_ACCESS_KEY=fixtureaccesskey
IBEX_OBJECTSTORE_SECRET_KEY=fixturesecretkey
PGBACKREST_REPO1_CIPHER_PASS='fixture # suffix'
ENV
chmod 0600 "$dir/.env"
STUB_LOG="$dir/calls.log"
STUB_ENV_REPORT="$dir/env-report.txt"
export STUB_LOG STUB_ENV_REPORT
: >"$STUB_LOG"
: >"$STUB_ENV_REPORT"

# shellcheck disable=SC2030,SC2031
if ! (
  unset PGBACKREST_REPO1_CIPHER_PASS PGBACKREST_REPO1_S3_KEY PGBACKREST_REPO1_S3_KEY_SECRET
  export PGBACKREST_CONF="$dir/pgbackrest.conf"
  export PGBACKREST_STANZA=ibex-main
  export PGBACKREST_COMPOSE_VOLUME=stubvol
  export COMPOSE_FILE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
  export IBEX_V1_ENV="$dir/.env"
  export IBEX_CONTAINER_CLI="$dir/stub-engine"
  bash "$RESTORE"
) >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "v1 dotenv: the restore exited non-zero with credentials available in the profile .env"
fi
[[ "$(stub_report_value ENVFILE_KEYS)" == "3" ]] \
  || fail "v1 dotenv: the credential file did not carry all three credentials"
expected_cipher="$(python3 "$DOTENV" PGBACKREST_REPO1_CIPHER_PASS <"$dir/.env")"
expected_sha="$(printf '%s' "$expected_cipher" | sha256sum | awk "$SHA256_HEX_AWK")"
[[ "$(stub_report_value ENVFILE_CIPHER_SHA)" == "$expected_sha" ]] \
  || fail "v1 dotenv: the container did not receive the passphrase the profile .env holds"
probe_line="$(grep -n -- '--entrypoint sh' "$STUB_LOG" | head -n1 | cut -d: -f1)"
stop_line="$(grep -n -- ' stop postgres' "$STUB_LOG" | head -n1 | cut -d: -f1)"
[[ -n "$probe_line" && -n "$stop_line" && "$probe_line" -lt "$stop_line" ]] \
  || fail "v1 dotenv: Postgres was not stopped after credential delivery was proven"
if grep -qF -- "$expected_cipher" "$dir/out.log"; then
  fail "v1 dotenv: a credential value appeared in the output"
fi
pass "a direct v1 invocation loads the credentials from the profile .env and proves delivery before stopping Postgres"

# --- case 12: a retained passphrase with a carriage return survives --force -

dir="$WORK/force-carriage-return"
gen_env "$dir"
# The seed is what an installation written by an older renderer can hold: a
# double-quoted value carrying the `\r` escape. The repository's reader decodes
# it to a real CR, which is a line break for str.splitlines(), so writing the
# character back literally splits the assignment and the next read returns
# `alpha`.
printf '%s\n' 'PGBACKREST_REPO1_CIPHER_PASS="alpha\rbravo"' >"$IBEX_V1_ENV_FILE"
chmod 0600 "$IBEX_V1_ENV_FILE"
before="$(env_read PGBACKREST_REPO1_CIPHER_PASS)"
[[ "$before" == *$'\r'* ]] \
  || fail "carriage return: the fixture .env did not decode to a value containing CR"
if ! bash "$GEN" --force >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "carriage return: generator exited non-zero"
fi
after="$(env_read PGBACKREST_REPO1_CIPHER_PASS)"
# Byte-identical, not merely equal after normalisation: a CR that became a
# newline, or a trailing byte that vanished, would still decrypt nothing.
if ! printf '%s' "$after" | cmp -s - <(printf '%s' "$before"); then
  fail "carriage return: --force changed the value the repository's dotenv reader decodes"
fi
if grep -q $'\r' "$IBEX_V1_ENV_FILE"; then
  fail "carriage return: the retained passphrase was written back with a literal CR, which splits the assignment across lines"
fi
if grep -qF -- "$before" "$dir/out.log"; then
  fail "carriage return: a credential value appeared in the output"
fi
pass "--force preserves a passphrase containing a carriage return byte for byte"

# --- case 13: an environment-only invocation needs no profile dotenv --------

dir="$WORK/restore-env-only"
mkdir -p "$dir"
printf '[global]\nrepo1-type=s3\n' >"$dir/pgbackrest.conf"
write_stub "$dir/stub-engine"
STUB_LOG="$dir/calls.log"
STUB_ENV_REPORT="$dir/env-report.txt"
export STUB_LOG STUB_ENV_REPORT
: >"$STUB_LOG"
: >"$STUB_ENV_REPORT"

# Recovery with all three credentials supplied through the environment and no
# profile .env available at all (a recovery host, a break-glass shell). The
# loader must not demand the file, the probe must still prove delivery intact,
# and Postgres must be stopped only after that.
cipher="$(new_cipher)"
s3_key="$(new_cipher)"
s3_secret="$(new_cipher)"
# shellcheck disable=SC2030,SC2031
if ! (
  export PGBACKREST_REPO1_CIPHER_PASS="$cipher"
  export PGBACKREST_REPO1_S3_KEY="$s3_key"
  export PGBACKREST_REPO1_S3_KEY_SECRET="$s3_secret"
  export PGBACKREST_CONF="$dir/pgbackrest.conf"
  export PGBACKREST_STANZA=ibex-main
  export PGBACKREST_COMPOSE_VOLUME=stubvol
  export COMPOSE_FILE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
  export IBEX_V1_ENV="$dir/absent.env"
  export IBEX_CONTAINER_CLI="$dir/stub-engine"
  bash "$RESTORE"
) >"$dir/out.log" 2>&1; then
  cat "$dir/out.log" >&2
  fail "environment-only credentials: the restore refused although all three were supplied and no .env was needed"
fi
[[ ! -e "$dir/absent.env" ]] \
  || fail "environment-only credentials: the case created the dotenv it exists to omit"
[[ "$(stub_report_value ENVFILE_KEYS)" == "3" ]] \
  || fail "environment-only credentials: the credential file did not carry all three credentials"
expected_sha="$(printf '%s' "$cipher" | sha256sum | awk "$SHA256_HEX_AWK")"
[[ "$(stub_report_value ENVFILE_CIPHER_SHA)" == "$expected_sha" ]] \
  || fail "environment-only credentials: the container did not receive the passphrase the environment held"
probe_line="$(grep -n -- '--entrypoint sh' "$STUB_LOG" | head -n1 | cut -d: -f1)"
stop_line="$(grep -n -- ' stop postgres' "$STUB_LOG" | head -n1 | cut -d: -f1)"
[[ -n "$probe_line" && -n "$stop_line" && "$probe_line" -lt "$stop_line" ]] \
  || fail "environment-only credentials: Postgres was not stopped after credential delivery was proven"
for secret in "$cipher" "$s3_key" "$s3_secret"; do
  if grep -qF -- "$secret" "$dir/out.log"; then
    fail "environment-only credentials: a credential value appeared in the output"
  fi
done
pass "an environment-only v1 invocation proceeds without a profile .env and proves delivery before stopping Postgres"

echo "v1 backup credential tests: PASS ($PASSED cases)"
