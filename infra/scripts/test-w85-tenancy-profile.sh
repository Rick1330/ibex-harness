#!/usr/bin/env bash
# test-w85-tenancy-profile.sh — regression tests for the W8.5 isolated run
# launcher (infra/scripts/w85-tenancy-profile.sh) and its render checker.
#
# The properties guarded here are the ones that would cost the operator data or
# a credential:
#
#   1. Every name the launcher derives comes from one validated run id, so two
#      runs cannot share a project, a network or a directory, and a malformed id
#      is refused before anything is created.
#   2. The run directory lives outside the repository, holds its own env,
#      secrets, certificates, pgBackRest configuration and bootstrap directory,
#      and neither the directory nor any of its children may be a symbolic link.
#   3. No ambient variable can override the run's .env: every name the Compose
#      file interpolates is cleared before each Compose call.
#   4. The rendered configuration takes every file secret and every
#      operator-material bind from the run directory, keeps every service on the
#      one internal network (or on `edge`'s namespace), scopes every volume to
#      the run's project and pins no container name.
#   5. Comparing the isolated render with the shipped one, the only differences
#      are the network name, the ten secret files and the two operator-material
#      binds. The checker is fed one corrupted field at a time and must refuse
#      each.
#   6. Starting a run is a gate, not a command: `--up` proves the paths, the
#      marker, the base, the engine and the port, repeats the full base-vs-
#      overlay comparison and the secret check, and only then calls `up` once.
#      A failed start releases a claim it took. A failed render removes the run
#      directory it created instead of leaving generated keys behind.
#   7. Teardown re-proves the overlay it is about to hand to `down -v`, refuses
#      anything it did not create or cannot verify, and drives only the run's own
#      project and overlay.
#   8. No secret value is printed, and the launcher never routes through
#      `make v1-*` or `infra/scripts/dev-tool.sh`, neither of which can carry the
#      overlay and the second of which forwards `-v` to `down`.
#
# The Compose-dependent cases are skipped with an explicit message when no
# Compose front-end is available; every negative case runs hermetically against
# fixtures. Nothing here starts a container, creates a network or volume, or
# reads the operator's secret material.
#
# Run directly: bash infra/scripts/test-w85-tenancy-profile.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LAUNCHER="$ROOT_DIR/infra/scripts/w85-tenancy-profile.sh"
CHECKER="$ROOT_DIR/infra/scripts/lib/w85-render-check.py"
DOTENV="$ROOT_DIR/infra/scripts/lib/dotenv.py"
COMPOSE_FILE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
SHIPPED_PROJECT="ibex-v1-single-node"
SHIPPED_NETWORK="ibex-v1-single-node-internal"
# One spelling of the launcher's refusal, used by several cases.
NOT_REGULAR_FILE='not a regular file'
EXACT_SECRET='not sourced from its exact file'

# compose_front_end prints the Compose command line this host can use, or
# nothing. The same predicate gates the real-render cases below.
compose_front_end() {
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    printf 'docker compose\n'
  elif command -v podman >/dev/null 2>&1 && podman compose version >/dev/null 2>&1; then
    printf 'podman compose\n'
  fi
}

# run_key mirrors the launcher's derivation (base, effective uid, run id). It is
# needed to fabricate a run directory the launcher will accept; the assertions
# below still test behaviour, not the formula.
run_key() {
  local base="$1" id="$2"
  printf '%s\n%s\n%s\n' "$base" "$EUID" "$id" | sha256sum | cut -c1-10
}

# free_port asks the kernel for an unused loopback port, so no test depends on a
# fixed port being free on the host.
free_port() {
  python3 - <<'FREEPORT'
import socket

probe = socket.socket()
probe.bind(("127.0.0.1", 0))
print(probe.getsockname()[1])
probe.close()
FREEPORT
}

PASSED=0
pass() {
  PASSED=$((PASSED + 1))
  echo "PASS: $*"
}
fail() {
  echo "FAIL: $*" >&2
  exit 1
}
skip() {
  echo "SKIP: $*"
}

WORK="$(mktemp -d "${TMPDIR:-/tmp}/w85-launcher-tests.XXXXXX")"
WORK="$(realpath -m -- "$WORK")"
chmod 0700 "$WORK"
# Keep the port registry inside the test tree: the suite must not touch the
# operator's real registry, and every claim is then removed with the tree.
W85_PORT_DIR="$WORK/ports"
export W85_PORT_DIR
# The per-run lock is per-user and outside the run base, so it is pinned into the
# test tree for the same reason.
W85_LOCK_DIR="$WORK/locks"
export W85_LOCK_DIR
cleanup() {
  chmod -R u+rwX "$WORK" 2>/dev/null || true
  rm -rf -- "$WORK"
}
trap cleanup EXIT

# --- 1. usage and argument refusals ---------------------------------------

if ! out="$(bash "$LAUNCHER" --help 2>&1)"; then
  fail "--help exited non-zero"
fi
for needle in --render-only --teardown --up; do
  grep -q -- "$needle" <<<"$out" || fail "--help does not mention $needle"
done
pass "--help documents every mode"

run_refuses() {
  local description="$1" expected="$2"
  shift 2
  local log="$WORK/refuse.log"
  if env IBEX_W85_RUN_BASE="$WORK/runs" IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
    bash "$LAUNCHER" "$@" >"$log" 2>&1; then
    fail "$description: the launcher exited zero"
  fi
  grep -q -- "$expected" "$log" || {
    cat "$log" >&2
    fail "$description: expected the message '$expected'"
  }
}

mkdir -p "$WORK/runs"
cat >"$WORK/never-compose" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"${STUB_LOG:?}"
exit 0
STUB
chmod 0755 "$WORK/never-compose"
: >"$WORK/never.log"

# A run id is interpolated into a project name, a network name and a directory
# name, so only the narrow character set is accepted.
for bad in ABCDEF12 short has_underscore ../../escape 'a b c d e f' \
  aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; do
  run_refuses "run id '$bad'" "run id must match" --render-only --run-id "$bad"
done
pass "malformed run ids are refused"

run_refuses "unknown argument" "unknown argument" --overwrite-everything
pass "unknown arguments are refused"

# Argument and path refusals for --up must arrive before any Compose call,
# which the empty stub log proves.
STUB_LOG="$WORK/up.log"
export STUB_LOG
: >"$STUB_LOG"
run_refuses "--up without a run id" "--up requires a run id" --up
run_refuses "--up of a run that does not exist" "no run directory" --up absentrun1
[[ ! -s "$STUB_LOG" ]] || fail "--up: a Compose command ran before the refusal"
pass "--up requires an existing run and refuses before any Compose call"

# The run directory holds secret material, so a base inside the repository is
# refused, and a base carrying bytes that would change the meaning of a YAML
# value is refused before it reaches the overlay.
run_refuses "run base at the repository root" "inside the repository" \
  --render-only --run-id w85refuse01 --run-base "$ROOT_DIR"
run_refuses "run base inside the repository" "inside the repository" \
  --render-only --run-id w85refuse01 --run-base "$ROOT_DIR/infra"
run_refuses "run base at the filesystem root" "filesystem root" \
  --render-only --run-id w85refuse01 --run-base /
run_refuses "run base with a quote" "ASCII letters" \
  --render-only --run-id w85refuse01 --run-base "$WORK/quote\"dir"
pass "an unsafe run base is refused"

# `env -u`: an exported IBEX_W85_EDGE_PORT would satisfy the requirement and the
# case would prove nothing.
if env -u IBEX_W85_EDGE_PORT IBEX_W85_RUN_BASE="$WORK/runs" \
  IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
  bash "$LAUNCHER" --render-only --run-id w85noport1 >"$WORK/noport.log" 2>&1; then
  fail "a new run without an edge port was accepted"
fi
grep -q 'requires --edge-port' "$WORK/noport.log" ||
  { cat "$WORK/noport.log" >&2; fail "the missing-port refusal did not name the flag"; }
run_refuses "edge port below the rootless floor" "between 1024 and 65535" \
  --render-only --run-id w85refuse01 --run-base "$WORK/runs" --edge-port 443
# Bash reads a leading zero as octal, so `08` made the range comparison itself
# fail and the guard was skipped. Only a canonical decimal may reach arithmetic.
for bad in 08 080 01024 0 +1024 65536; do
  run_refuses "edge port '$bad'" "1024 and 65535" \
    --render-only --run-id w85refuse01 --run-base "$WORK/runs" --edge-port "$bad"
done
pass "a privileged, malformed or leading-zero edge port is refused"

# Every interpolated name the Compose file uses must be cleared before Compose,
# or an exported value (a real operator password) would win over the run's .env.
mapfile -t interpolated < <(
  grep -oE '\$\{?[A-Z_][A-Z0-9_]*' "$COMPOSE_FILE" |
    sed -e 's/^\${//' -e 's/^\$//' | sort -u
)
vars_block="$(sed -n '/^PROFILE_ENV_VARS=(/,/^)/p' "$LAUNCHER")"
for name in "${interpolated[@]}"; do
  grep -qx "  $name" <<<"$vars_block" ||
    fail "compose interpolates $name but the launcher does not clear it before Compose"
done
pass "every interpolated variable is cleared before Compose runs"

# --- 2. the render checker against corrupted fixtures ---------------------
#
# Each fixture is one field away from a valid pair. The checker must accept the
# clean pair and refuse every corruption with a message naming the property.

cat >"$WORK/fixture.py" <<'PY'
import json, os, sys

run_root, repo_root, mutation, outdir = sys.argv[1:5]
run_id = sys.argv[5] if len(sys.argv) > 5 else "fixture01"
project = sys.argv[6] if len(sys.argv) > 6 else f"ibex-w85-{run_id}"
SECRETS = ["auth.crt", "auth.key", "ca.crt", "edge.crt", "edge.key",
           "jwt_private.pem", "jwt_public.pem", "policy_private.pem",
           "policy_public_keys.json", "redis.conf"]

os.makedirs(os.path.join(run_root, "secrets"), exist_ok=True)
for key in SECRETS:
    open(os.path.join(run_root, "secrets", key), "w").close()

profile = os.path.join(repo_root, "infra", "compose", "v1-single-node")


def build(isolated):
    network = f"{project}-internal" if isolated else "ibex-v1-single-node-internal"
    secrets_dir = os.path.join(run_root, "secrets") if isolated else os.path.join(profile, "secrets")
    bootstrap = os.path.join(run_root, "bootstrap") if isolated else os.path.join(profile, "bootstrap")
    pgbackrest = os.path.join(run_root, "pgbackrest") if isolated else os.path.join(repo_root, "infra", "backup", "pgbackrest")
    return {
        "name": project,
        "networks": {"internal": {"name": network}},
        "secrets": {key: {"file": os.path.join(secrets_dir, key)} for key in SECRETS},
        "volumes": {"postgres-data": {"name": f"{project}_postgres-data"}},
        "services": {
            "edge": {
                "networks": {"internal": None},
                "volumes": [{"type": "bind",
                             "source": os.path.join(profile, "edge", "Caddyfile"),
                             "target": "/etc/caddy/Caddyfile"}],
            },
            "postgres": {
                "networks": {"internal": None},
                "volumes": [
                    {"type": "volume", "source": "postgres-data",
                     "target": "/var/lib/postgresql/data"},
                    {"type": "bind", "source": pgbackrest, "target": "/etc/pgbackrest"},
                ],
            },
            "bootstrap": {
                "networks": {"internal": None},
                "volumes": [{"type": "bind", "source": bootstrap, "target": "/run/ibex"}],
            },
            "api": {"network_mode": "service:edge"},
        },
    }


base = build(False)
render = build(True)

if mutation == "shipped-network":
    render["networks"]["internal"]["name"] = "ibex-v1-single-node-internal"
elif mutation == "external-network":
    render["networks"]["internal"]["external"] = True
elif mutation == "foreign-network":
    render["networks"]["extra"] = {"name": "ibex-w85-otherrun-internal"}
elif mutation == "secret-outside":
    render["secrets"]["auth.crt"]["file"] = "/tmp/not-the-run/auth.crt"
elif mutation == "secret-missing":
    del render["secrets"]["jwt_private.pem"]
elif mutation == "secret-into-repo":
    render["secrets"]["ca.crt"]["file"] = os.path.join(profile, "secrets", "ca.crt")
elif mutation == "secret-wrong-file":
    render["secrets"]["edge.key"]["file"] = os.path.join(run_root, "secrets", "auth.key")
elif mutation == "secret-nested":
    nested = os.path.join(run_root, "secrets", "nested")
    os.makedirs(nested, exist_ok=True)
    open(os.path.join(nested, "auth.crt"), "w").close()
    render["secrets"]["auth.crt"]["file"] = os.path.join(nested, "auth.crt")
elif mutation == "secret-alias":
    sub = os.path.join(run_root, "secrets", "sub")
    os.makedirs(sub, exist_ok=True)
    open(os.path.join(sub, "auth.crt"), "w").close()
    render["secrets"]["auth.crt"]["file"] = os.path.join(sub, "auth.crt")
elif mutation == "secret-symlink-expected":
    pass
elif mutation == "secret-loop":
    pass
elif mutation == "volume-unscoped":
    render["volumes"]["postgres-data"]["name"] = "postgres-data"
elif mutation == "container-name":
    render["services"]["edge"]["container_name"] = "ibex-edge"
elif mutation == "service-default-net":
    del render["services"]["api"]["network_mode"]
elif mutation == "bootstrap-in-repo":
    render["services"]["bootstrap"]["volumes"][0]["source"] = os.path.join(profile, "bootstrap")
elif mutation == "pgbackrest-in-repo":
    render["services"]["postgres"]["volumes"][1]["source"] = os.path.join(repo_root, "infra", "backup", "pgbackrest")
elif mutation == "pgbackrest-shadow":
    # Another service binds the expected run directory at the same target while
    # postgres binds a different run-local one.
    render["services"]["postgres"]["volumes"][1]["source"] = os.path.join(
        run_root, "pgbackrest-elsewhere")
    render["services"]["api"]["volumes"] = [
        {"type": "bind", "source": os.path.join(run_root, "pgbackrest"),
         "target": "/etc/pgbackrest"}]
elif mutation == "pgbackrest-moved":
    # postgres loses its bind; another service re-adds the expected source at
    # the same target.
    del render["services"]["postgres"]["volumes"][1]
    render["services"]["api"]["volumes"] = [
        {"type": "bind", "source": os.path.join(run_root, "pgbackrest"),
         "target": "/etc/pgbackrest"}]
elif mutation == "caddy-second-service":
    # A second service binds a foreign source at the Caddyfile target. It is
    # inserted before `edge`, so a target-only lookup keeps edge's correct
    # source and accepts the render.
    render["services"] = {
        "helper": {
            "network_mode": "service:edge",
            "volumes": [{"type": "bind", "source": os.path.join(run_root, "Caddyfile"),
                         "target": "/etc/caddy/Caddyfile"}],
        },
        **render["services"],
    }
elif mutation == "unrelated-change":
    render["services"]["edge"]["restart"] = "always"
elif mutation == "bind-outside":
    render["services"]["edge"]["volumes"].append(
        {"type": "bind", "source": "/etc/passwd", "target": "/host-passwd"})
elif mutation == "bind-profile":
    render["services"]["edge"]["volumes"].append(
        {"type": "bind", "source": profile, "target": "/host-profile"})
elif mutation == "extra-secret":
    render["secrets"]["operator_ssh_key"] = {"file": "/home/operator/.ssh/id_rsa"}
elif mutation == "config-outside":
    render["configs"] = {"extra": {"file": "/etc/passwd"}}
elif mutation == "config-external":
    render["configs"] = {"extra": {"external": True, "name": "operator-material"}}
elif mutation == "bind-no-source":
    del render["services"]["edge"]["volumes"][0]["source"]
elif mutation == "mount-count":
    render["services"]["postgres"]["volumes"].append(
        {"type": "bind", "source": "/tmp/extra", "target": "/extra"})
elif mutation == "secret-symlink":
    pass
elif mutation != "none":
    raise SystemExit(f"unknown mutation: {mutation}")

if mutation == "secret-symlink":
    link = os.path.join(run_root, "secrets", "auth.key")
    os.remove(link)
    os.symlink(os.path.join(run_root, "secrets", "edge.key"), link)
elif mutation == "secret-symlink-expected":
    real = os.path.join(run_root, "secrets", "ca.real")
    open(real, "w").close()
    link = os.path.join(run_root, "secrets", "ca.crt")
    os.remove(link)
    os.symlink(real, link)
elif mutation == "secret-loop":
    # A self-loop resolves to its own path, so only the link test refuses it.
    link = os.path.join(run_root, "secrets", "redis.conf")
    os.remove(link)
    os.symlink("redis.conf", link)

os.makedirs(os.path.join(run_root, "bootstrap"), exist_ok=True)
json.dump(base, open(os.path.join(outdir, "base.json"), "w"))
json.dump(render, open(os.path.join(outdir, "render.json"), "w"))
PY

check_fixture() {
  local dir="$1" run_id="${2:-fixture01}"
  python3 "$CHECKER" \
    --base "$dir/base.json" --render "$dir/render.json" \
    --project "ibex-w85-$run_id" --network "ibex-w85-$run_id-internal" \
    --run-root "$dir/run" \
    --secrets-dir "$dir/run/secrets" \
    --bootstrap-dir "$dir/run/bootstrap" \
    --pgbackrest-dir "$dir/run/pgbackrest" \
    --repo-root "$ROOT_DIR" \
    --shipped-project "$SHIPPED_PROJECT" \
    --shipped-network "$SHIPPED_NETWORK"
}

fixture_case() {
  local mutation="$1" expected="$2" dir="$WORK/fixture-$1"
  mkdir -p "$dir/run"
  python3 "$WORK/fixture.py" "$dir/run" "$ROOT_DIR" "$mutation" "$dir"
  local log="$dir/check.log"
  if check_fixture "$dir" >"$log" 2>&1; then
    cat "$log" >&2
    fail "fixture '$mutation': the checker accepted a corrupted render"
  fi
  grep -q -- "$expected" "$log" || {
    cat "$log" >&2
    fail "fixture '$mutation': expected a finding containing '$expected'"
  }
}

mkdir -p "$WORK/fixture-none/run"
python3 "$WORK/fixture.py" "$WORK/fixture-none/run" "$ROOT_DIR" none "$WORK/fixture-none"
check_fixture "$WORK/fixture-none" >"$WORK/fixture-none/check.log" 2>&1 ||
  { cat "$WORK/fixture-none/check.log" >&2; fail "the checker refused a valid pair"; }
pass "the render checker accepts a valid isolated pair"

fixture_case shipped-network "shipped network name"
fixture_case external-network "is external"
fixture_case foreign-network "belongs to neither this run nor its project"
fixture_case secret-outside "outside the run directory"
fixture_case secret-missing "is not rendered"
fixture_case secret-into-repo "into the repository"
fixture_case secret-wrong-file "$EXACT_SECRET"
fixture_case secret-symlink "$EXACT_SECRET"
fixture_case secret-nested "$EXACT_SECRET"
fixture_case secret-alias "$EXACT_SECRET"
fixture_case secret-symlink-expected "$EXACT_SECRET"
fixture_case secret-loop "$EXACT_SECRET"
fixture_case volume-unscoped "not scoped to this run's project"
fixture_case container-name "pins container_name"
fixture_case service-default-net "implicit default network"
fixture_case bootstrap-in-repo "bootstrap directory"
fixture_case pgbackrest-in-repo "pgBackRest directory"
fixture_case pgbackrest-shadow "expected this run's own directory"
fixture_case pgbackrest-moved "does not bind-mount the pgBackRest configuration directory"
fixture_case caddy-second-service "not the repository's committed file"
fixture_case bind-outside "outside the run directory and the committed Caddyfile"
fixture_case bind-profile "outside the run directory and the committed Caddyfile"
fixture_case extra-secret "is not part of the profile"
fixture_case config-outside "sourced outside the run directory"
fixture_case config-external "is external"
fixture_case bind-no-source "binds no absolute source"
fixture_case unrelated-change "not a run-isolation field"
fixture_case mount-count "mount count"
pass "every single-field corruption is refused with a specific finding"

# check_fixture_no_base runs the teardown shape: one render, no --base. It
# skips secret existence by default, matching teardown; pass "render" to keep
# the render shape's file check.
check_fixture_no_base() {
  local dir="$1" mode="${2:-teardown}"
  local -a extra=()
  [[ "$mode" == "render" ]] || extra=(--skip-secret-existence)
  python3 "$CHECKER" \
    --render "$dir/render.json" \
    --project "ibex-w85-fixture01" --network "ibex-w85-fixture01-internal" \
    --run-root "$dir/run" \
    --secrets-dir "$dir/run/secrets" \
    --bootstrap-dir "$dir/run/bootstrap" \
    --pgbackrest-dir "$dir/run/pgbackrest" \
    --repo-root "$ROOT_DIR" \
    --shipped-project "$SHIPPED_PROJECT" \
    --shipped-network "$SHIPPED_NETWORK" \
    "${extra[@]}"
}

if ! check_fixture_no_base "$WORK/fixture-none" >"$WORK/fixture-none/nobase.log" 2>&1; then
  cat "$WORK/fixture-none/nobase.log" >&2
  fail "the teardown-shaped check refused a valid render"
fi
pass "the checker accepts a valid render without a base (teardown shape)"

# With no base to compare against, these two renders would otherwise pass
# everything: the only defect is that the material mount is not on postgres. A
# target-only lookup would find the expected source re-added on `api` and accept
# both.
for mutation in pgbackrest-shadow pgbackrest-moved; do
  dir="$WORK/fixture-$mutation"
  if check_fixture_no_base "$dir" >"$dir/nobase.log" 2>&1; then
    fail "the teardown-shaped check accepted '$mutation'"
  fi
done
grep -q "service 'postgres' mounts" "$WORK/fixture-pgbackrest-shadow/nobase.log" ||
  { cat "$WORK/fixture-pgbackrest-shadow/nobase.log" >&2; fail "the shadowing bind was not refused on postgres"; }
grep -q "service 'postgres' does not bind-mount" "$WORK/fixture-pgbackrest-moved/nobase.log" ||
  { cat "$WORK/fixture-pgbackrest-moved/nobase.log" >&2; fail "the moved bind was not refused on postgres"; }
# The foreign Caddyfile is on a service that renders *before* edge: a lookup
# that keeps the last bind at the target would accept it.
if check_fixture_no_base "$WORK/fixture-caddy-second-service" \
  >"$WORK/fixture-caddy-second-service/nobase.log" 2>&1; then
  fail "the teardown-shaped check accepted a foreign Caddyfile on another service"
fi
grep -q "service 'helper' binds a Caddyfile that is not the repository's committed file" \
  "$WORK/fixture-caddy-second-service/nobase.log" ||
  { cat "$WORK/fixture-caddy-second-service/nobase.log" >&2; fail "the foreign Caddyfile was not refused on its service"; }
pass "a material bind on another service never satisfies postgres or edge"

# The teardown shape may not require the files: they are about to be removed.
# The same render still fails the file check when the flag is not given.
mkdir -p "$WORK/fixture-noexist/run"
python3 "$WORK/fixture.py" "$WORK/fixture-noexist/run" "$ROOT_DIR" none "$WORK/fixture-noexist"
rm -f "$WORK/fixture-noexist/run/secrets/redis.conf"
check_fixture_no_base "$WORK/fixture-noexist" teardown >"$WORK/fixture-noexist/teardown.log" 2>&1 ||
  { cat "$WORK/fixture-noexist/teardown.log" >&2; fail "teardown mode refused a missing expected secret file"; }
if check_fixture_no_base "$WORK/fixture-noexist" render >"$WORK/fixture-noexist/render.log" 2>&1; then
  fail "a render-shaped check accepted a missing secret file"
fi
grep -q "secret 'redis.conf' source does not exist" "$WORK/fixture-noexist/render.log" ||
  { cat "$WORK/fixture-noexist/render.log" >&2; fail "the missing secret was not refused by name"; }
pass "a missing secret file is refused in render mode and allowed in teardown mode"

if check_fixture_no_base "$WORK/fixture-bind-outside" >"$WORK/fixture-bind-outside/nobase.log" 2>&1; then
  fail "teardown mode accepted a bind outside the run and the profile"
fi
grep -q 'outside the run directory and the committed Caddyfile' "$WORK/fixture-bind-outside/nobase.log" ||
  { cat "$WORK/fixture-bind-outside/nobase.log" >&2; fail "teardown mode did not name the foreign bind"; }
if check_fixture_no_base "$WORK/fixture-extra-secret" >"$WORK/fixture-extra-secret/nobase.log" 2>&1; then
  fail "teardown mode accepted an undeclared secret"
fi
pass "teardown mode refuses a foreign bind and an undeclared secret without a base diff"

mkdir -p "$WORK/fixture-nullbase/run"
python3 "$WORK/fixture.py" "$WORK/fixture-nullbase/run" "$ROOT_DIR" none "$WORK/fixture-nullbase"
printf 'null\n' >"$WORK/fixture-nullbase/base-null.json"
if python3 "$CHECKER" \
  --base "$WORK/fixture-nullbase/base-null.json" --render "$WORK/fixture-nullbase/render.json" \
  --project ibex-w85-fixture01 --network ibex-w85-fixture01-internal \
  --run-root "$WORK/fixture-nullbase/run" --secrets-dir "$WORK/fixture-nullbase/run/secrets" \
  --bootstrap-dir "$WORK/fixture-nullbase/run/bootstrap" \
  --pgbackrest-dir "$WORK/fixture-nullbase/run/pgbackrest" \
  --repo-root "$ROOT_DIR" --shipped-project "$SHIPPED_PROJECT" --shipped-network "$SHIPPED_NETWORK" \
  >"$WORK/fixture-nullbase/log" 2>&1; then
  fail "a null --base skipped the comparison"
fi
grep -q 'not a JSON object' "$WORK/fixture-nullbase/log" ||
  { cat "$WORK/fixture-nullbase/log" >&2; fail "a null --base was not refused by name"; }
if grep -q 'operator_ssh_key' "$WORK/fixture-extra-secret/check.log"; then
  fail "the base diff printed a key taken from the secret map"
fi
pass "a null base and an added secret are refused without leaking the secret key"

# --- 3. a real render, when a Compose front-end exists ---------------------

# The stub records every call. `down` is answered locally so no test can remove
# anything; `config` answers with STUB_RENDER_JSON when a fixture is set and
# otherwise delegates to the real engine, so renders are real and the engine
# identity is stable across creation and teardown.
cat >"$WORK/render-compose" <<'STUB'
#!/usr/bin/env bash
set -uo pipefail
printf '%s\n' "$*" >>"${STUB_LOG:?}"
case " $* " in
  *" down "*) exit 0 ;;
  *" up "*) exit "${STUB_UP_FAIL:-0}" ;;
  *" config "*)
    if [[ -n "${STUB_RENDER_JSON:-}" ]]; then
      cat "$STUB_RENDER_JSON"
      exit 0
    fi
    ;;
esac
if [[ -z "${STUB_REAL_COMPOSE:-}" ]]; then
  echo "stub: no real Compose front-end available" >&2
  exit 1
fi
read -r -a real <<<"${STUB_REAL_COMPOSE}"
exec "${real[@]}" "$@"
STUB
chmod 0755 "$WORK/render-compose"

compose_available=0
if [[ -n "$(compose_front_end)" ]]; then
  compose_available=1
fi

if ((!compose_available)); then
  skip "no Compose front-end with a reachable engine; the real-render cases did not run"
else
  RUNS="$WORK/runs"
  STUB_REAL_COMPOSE="$(compose_front_end)"
  export STUB_REAL_COMPOSE

  render_run() {
    local id="$1" log="$2" port="$3"
    shift 3
    env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" "$@" \
      bash "$LAUNCHER" --render-only --run-id "$id" --edge-port "$port" >"$log" 2>&1
  }

  port_a="$(free_port)"
  port_b="$(free_port)"
  render_run w85aabbcc "$WORK/render-a.log" "$port_a" || {
    cat "$WORK/render-a.log" >&2
    fail "the launcher failed for run a"
  }
  render_run w85ddeeff "$WORK/render-b.log" "$port_b" || {
    cat "$WORK/render-b.log" >&2
    fail "the launcher failed for run b"
  }
  grep -q 'render check: OK' "$WORK/render-a.log" ||
    fail "run a did not report a passing render check"
  pass "the launcher renders and self-checks two runs"

  a="$RUNS/ibex-w85-w85aabbcc"
  b="$RUNS/ibex-w85-w85ddeeff"
  proj_a="$(python3 -c "import json;print(json.load(open('$a/render-overlay.json'))['name'])")"
  net_a="$(python3 -c "import json;print(json.load(open('$a/render-overlay.json'))['networks']['internal']['name'])")"
  proj_b="$(python3 -c "import json;print(json.load(open('$b/render-overlay.json'))['name'])")"
  [[ "$proj_a" == "ibex-w85-w85aabbcc-"* ]] ||
    fail "run a's project name is not bound to its run id: $proj_a"
  [[ "$net_a" == "$proj_a-internal" ]] || fail "run a's network name is not derived from its project"
  [[ "$proj_b" != "$proj_a" ]] || fail "both runs rendered the same project name"
  [[ "$(python3 -c "import json;print(json.load(open('$b/render-overlay.json'))['networks']['internal']['name'])")" == "$proj_b-internal" ]] ||
    fail "run b's network name is not derived from its project"
  pass "two runs get distinct project and network names bound to their base"

  for dir in "$a" "$b"; do
    [[ "$(stat -c %a "$dir")" == "700" ]] || fail "$dir is not mode 700"
    [[ "$(stat -c %a "$dir/.env")" == "600" ]] || fail "$dir/.env is not mode 600"
    [[ "$(stat -c %a "$dir/secrets")" == "700" ]] || fail "$dir/secrets is not mode 700"
    [[ "$(stat -c %a "$dir/bootstrap")" == "700" ]] || fail "$dir/bootstrap is not mode 700"
    [[ -f "$dir/.w85-run" ]] || fail "$dir has no marker"
    [[ -f "$dir/pgbackrest/pgbackrest.conf" ]] || fail "$dir has no pgBackRest configuration"
    for key in auth.crt auth.key ca.crt edge.crt edge.key jwt_private.pem \
      jwt_public.pem policy_private.pem policy_public_keys.json redis.conf; do
      [[ -f "$dir/secrets/$key" ]] || fail "$dir/secrets/$key was not generated"
    done
  done
  pass "each run owns its env, secrets, certificates, pgBackRest configuration and bootstrap directory"

  # Re-running the same id must not rotate anything: the generator is
  # idempotent, and a rotated key would break the running stack.
  before="$(sha256sum "$a/.env" | cut -d' ' -f1)"
  render_run w85aabbcc "$WORK/render-a2.log" "$port_a" || {
    cat "$WORK/render-a2.log" >&2
    fail "re-running the same id failed"
  }
  after="$(sha256sum "$a/.env" | cut -d' ' -f1)"
  [[ "$before" == "$after" ]] || fail "re-running the same id rotated the run's .env"
  pass "re-running a run id keeps its material"

  # A run created with a custom port must keep it: a re-render without the flag
  # adopts the recorded port instead of rewriting .env and its CORS origin, and
  # an explicit conflicting port is refused rather than applied.
  port_p="$(free_port)"
  env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    bash "$LAUNCHER" --render-only --run-id w85port01 --edge-port "$port_p" >"$WORK/port-a.log" 2>&1 ||
    { cat "$WORK/port-a.log" >&2; fail "the custom-port render failed"; }
  p="$RUNS/ibex-w85-w85port01"
  grep -qx "IBEX_EDGE_PORT=$port_p" "$p/.env" || fail "the custom port was not written to .env"
  grep -qx "IBEX_ALLOWED_ORIGINS=https://localhost:$port_p" "$p/.env" ||
    fail "the CORS origin was not derived from the custom port"
  grep -qx "edge_port=$port_p" "$p/.w85-run" || fail "the marker does not record the edge port"
  port_before="$(sha256sum "$p/.env" | cut -d' ' -f1)"
  env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    bash "$LAUNCHER" --render-only --run-id w85port01 >"$WORK/port-b.log" 2>&1 ||
    { cat "$WORK/port-b.log" >&2; fail "a re-render without --edge-port failed"; }
  [[ "$port_before" == "$(sha256sum "$p/.env" | cut -d' ' -f1)" ]] ||
    fail "a re-render without --edge-port rewrote the run's .env"
  if env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    bash "$LAUNCHER" --render-only --run-id w85port01 --edge-port "$(free_port)" >"$WORK/port-c.log" 2>&1; then
    fail "an explicit port that disagrees with the run's marker was accepted"
  fi
  grep -q 'refusing to change the edge port' "$WORK/port-c.log" ||
    { cat "$WORK/port-c.log" >&2; fail "the conflicting port was not refused by name"; }
  [[ "$port_before" == "$(sha256sum "$p/.env" | cut -d' ' -f1)" ]] ||
    fail "the refused re-render still rewrote the run's .env"
  env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    bash "$LAUNCHER" --render-only --run-id w85port01 --edge-port "$port_p" >"$WORK/port-d.log" 2>&1 ||
    { cat "$WORK/port-d.log" >&2; fail "an explicit port equal to the record was refused"; }
  [[ "$port_before" == "$(sha256sum "$p/.env" | cut -d' ' -f1)" ]] ||
    fail "an explicit port equal to the record rewrote the run's .env"
  pass "a run keeps its edge port across re-renders and refuses a conflicting one"

  # An exported profile variable must not reach the render: the run's own .env
  # is the only source of its credentials.
  render_run w85ambient1 "$WORK/render-ambient.log" "$(free_port)" POSTGRES_PASSWORD=ambientoverride ||
    { cat "$WORK/render-ambient.log" >&2; fail "the ambient-environment render failed"; }
  python3 - "$DOTENV" "$RUNS/ibex-w85-w85ambient1/.env" \
    "$RUNS/ibex-w85-w85ambient1/render-overlay.json" <<'PY' || fail "an exported POSTGRES_PASSWORD reached the render instead of the run's .env"
import subprocess, sys
dotenv, env_file, render_file = sys.argv[1:]
with open(env_file, encoding="utf-8") as handle:
    text = handle.read()
value = subprocess.run([sys.executable, dotenv, "POSTGRES_PASSWORD"], input=text,
                       capture_output=True, text=True, check=True).stdout.rstrip("\n")
with open(render_file, encoding="utf-8") as handle:
    render = handle.read()
if "ambientoverride" in render:
    print("the ambient value appears in the render", file=sys.stderr)
    sys.exit(1)
if value not in render:
    print("the run's own value does not appear in the render", file=sys.stderr)
    sys.exit(1)
PY
  pass "no ambient variable overrides the run's .env in the render"

  # No secret value may appear in what the launcher printed. The comparison is
  # in-process so no value reaches a command line.
  python3 - "$DOTENV" "$a/.env" "$WORK/render-a.log" "$WORK/render-a2.log" <<'PY' || fail "the launcher printed a secret value"
import subprocess, sys
dotenv, env_file, *logs = sys.argv[1:]
with open(env_file, encoding="utf-8") as handle:
    text = handle.read()
keys = ["POSTGRES_PASSWORD", "REDIS_PASSWORD", "IBEX_MEMORY_API_TOKEN",
        "IBEX_CREDENTIALS_MASTER_KEY", "PGBACKREST_REPO1_CIPHER_PASS"]
values = {}
for key in keys:
    values[key] = subprocess.run([sys.executable, dotenv, key], input=text,
                                 capture_output=True, text=True,
                                 check=True).stdout.rstrip("\n")
blob = ""
for path in logs:
    with open(path, encoding="utf-8") as handle:
        blob += handle.read()
leaked = [key for key, value in values.items() if value and value in blob]
if leaked:
    print("leaked:", leaked, file=sys.stderr)
    sys.exit(1)
PY
  pass "no secret value appears in the launcher's output"

  # A symlinked run directory must be refused before anything is chmod-ed, and
  # the link target must keep its mode.
  mkdir -p "$WORK/sym"
  mkdir -p "$WORK/sym/target"
  chmod 0755 "$WORK/sym/target"
  ln -s ../sym/target "$WORK/sym/ibex-w85-symrun01"
  if env IBEX_W85_RUN_BASE="$WORK/sym" bash "$LAUNCHER" --render-only \
    --run-id symrun01 --edge-port "$(free_port)" >"$WORK/sym.log" 2>&1; then
    fail "a symlinked run directory was accepted"
  fi
  grep -q 'symbolic link' "$WORK/sym.log" || {
    cat "$WORK/sym.log" >&2
    fail "the symlink refusal did not name the cause"
  }
  [[ "$(stat -c %a "$WORK/sym/target")" == "755" ]] ||
    fail "the symlinked run directory changed the mode of its target"
  pass "a symlinked run directory is refused without touching its target"

  # A failed generation must not leave generated keys behind.
  if env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    REDIS_PASSWORD=ambienttest \
    bash "$LAUNCHER" --render-only --run-id w85failgen1 --edge-port "$(free_port)" >"$WORK/failgen.log" 2>&1; then
    fail "a generation conflict did not fail the run"
  fi
  [[ ! -e "$RUNS/ibex-w85-w85failgen1" ]] ||
    fail "a failed generation left its run directory behind"
  grep -q 'removed the failed run directory' "$WORK/failgen.log" ||
    { cat "$WORK/failgen.log" >&2; fail "a removed failed run was not reported as removed"; }
  pass "a failed generation removes the run directory it created"
fi

# --- 4. output-path hardening on a reused run directory --------------------
#
# Every redirected output is opened for truncation, so a link is followed and a
# fifo blocks. Both must be refused before the open, on a directory this
# invocation did not create (the reuse case the marker exists for).

HARDENING="$WORK/hardening"
mkdir -p "$HARDENING"

mkdir -p "$HARDENING/ibex-w85-w85link01"
printf 'keep\n' >"$WORK/victim.txt"
ln -s "$WORK/victim.txt" "$HARDENING/ibex-w85-w85link01/render-overlay.json"
if timeout 20 env IBEX_W85_RUN_BASE="$HARDENING" IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
  bash "$LAUNCHER" --render-only --run-id w85link01 --edge-port "$(free_port)" >"$WORK/link.log" 2>&1; then
  fail "a symlinked render output was accepted"
fi
grep -q "$NOT_REGULAR_FILE" "$WORK/link.log" ||
  { cat "$WORK/link.log" >&2; fail "the symlinked output was not refused by name"; }
[[ "$(cat "$WORK/victim.txt")" == "keep" ]] || fail "the symlink target was truncated"

mkdir -p "$HARDENING/ibex-w85-w85fifo01"
mkfifo "$HARDENING/ibex-w85-w85fifo01/render.log"
if timeout 20 env IBEX_W85_RUN_BASE="$HARDENING" IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
  bash "$LAUNCHER" --render-only --run-id w85fifo01 --edge-port "$(free_port)" >"$WORK/fifo.log" 2>&1; then
  fail "a fifo at a redirected output was accepted"
fi
grep -q "$NOT_REGULAR_FILE" "$WORK/fifo.log" ||
  { cat "$WORK/fifo.log" >&2; fail "the fifo was not refused by name"; }
mkdir -p "$HARDENING/ibex-w85-w85dir01/render-base.json"
if timeout 20 env IBEX_W85_RUN_BASE="$HARDENING" IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
  bash "$LAUNCHER" --render-only --run-id w85dir01 --edge-port "$(free_port)" >"$WORK/dirout.log" 2>&1; then
  fail "a directory at a redirected output was accepted"
fi
grep -q "$NOT_REGULAR_FILE" "$WORK/dirout.log" ||
  { cat "$WORK/dirout.log" >&2; fail "the directory at an output was not refused by name"; }
pass "a symlink, fifo or directory at a redirected output is refused before it is opened"

# A failed render must report what is true. The stub freezes the run directory
# and fails the first render, so the cleanup's `rm -rf` cannot remove it. The
# exit status must stay the original failure and the message must say the
# material remains instead of claiming it was removed.
cat >"$WORK/freeze-compose" <<'STUB'
#!/usr/bin/env bash
set -uo pipefail
printf '%s\n' "$*" >>"${STUB_LOG:?}"
case " $* " in
  *" config "*)
    chmod 0500 "${STUB_FREEZE_DIR:?}"
    exit 1
    ;;
esac
exit 1
STUB
chmod 0755 "$WORK/freeze-compose"
freeze_id=w85freeze01
freeze_dir="$HARDENING/ibex-w85-$freeze_id"
freeze_rc=0
: >"$WORK/freeze.log"
env IBEX_W85_RUN_BASE="$HARDENING" IBEX_W85_COMPOSE_CLI="$WORK/freeze-compose" \
  STUB_LOG="$WORK/freeze.log" STUB_FREEZE_DIR="$freeze_dir" \
  bash "$LAUNCHER" --render-only --run-id "$freeze_id" --edge-port "$(free_port)" \
  >"$WORK/freeze.out" 2>&1 || freeze_rc=$?
[[ "$freeze_rc" == "1" ]] ||
  { cat "$WORK/freeze.out" >&2; fail "a failed cleanup changed the failure status to $freeze_rc"; }
grep -q 'remain at' "$WORK/freeze.out" ||
  { cat "$WORK/freeze.out" >&2; fail "a failed removal was not reported as material remaining"; }
if grep -q 'removed the failed run directory' "$WORK/freeze.out"; then
  cat "$WORK/freeze.out" >&2
  fail "a failed removal was reported as a successful removal"
fi
[[ -d "$freeze_dir" ]] || fail "the failure message and the run directory disagree"
chmod 0700 "$freeze_dir"
pass "a failed cleanup keeps the non-zero status and says the material remains"

# --- 5. teardown scoping --------------------------------------------------

TEARDOWN_BASE="$WORK/teardown"
mkdir -p "$TEARDOWN_BASE"

# make_run writes a run directory the way the launcher does, with a render the
# checker will accept unless a mutation says otherwise.
make_run() {
  local id="$1" mutation="${2:-none}"
  local dir="$TEARDOWN_BASE/ibex-w85-$id" key project engine_sha
  key="$(run_key "$TEARDOWN_BASE" "$id")"
  project="ibex-w85-$id-$key"
  # Mirrors engine_identity for the stub: the resolved CLI path, the front-end
  # words, every set connection variable and the (empty) custom context. A drift
  # breaks these fixtures loudly rather than silently.
  engine_sha="$(
    {
      printf 'cli=%s\nargs=%s\n' "$WORK/render-compose" "$WORK/render-compose"
      for var in CONTAINER_CONNECTION CONTAINER_HOST DOCKER_CERT_PATH DOCKER_CONFIG \
        DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS_VERIFY PODMAN_CONNECTION; do
        if [[ -v "$var" ]]; then
          printf '%s=%s\n' "$var" "${!var}"
        fi
      done
      printf 'context=\n'
    } | sort | sha256sum | cut -d' ' -f1
  )"
  mkdir -p "$dir"
  chmod 0700 "$dir"
  python3 "$WORK/fixture.py" "$dir" "$ROOT_DIR" "$mutation" "$WORK" "$id" "$project"
  cp "$WORK/render.json" "$dir/compose.override.yml"
  cp "$WORK/render.json" "$dir/render-fixture.json"
  printf 'IBEX_EDGE_PORT=18443\n' >"$dir/.env"
  {
    printf 'run_id=%s\n' "$id"
    printf 'project=%s\n' "$project"
    printf 'network=%s-internal\n' "$project"
    printf 'run_base=%s\n' "$TEARDOWN_BASE"
    printf 'run_root=%s\n' "$dir"
    printf 'edge_port=18443\n'
    printf 'engine_kind=custom\n'
    printf 'engine_sha256=%s\n' "$engine_sha"
  } >"$dir/.w85-run"
  chmod 0600 "$dir/.w85-run"
}

# --- 5b. reusing an existing run directory is a proof, not a guess ----------
#
# A directory this invocation did not create is adopted only when it is already
# private and its marker carries exactly the derived run. Anything else is
# refused without a chmod and without a marker write.

mkdir -p "$TEARDOWN_BASE/ibex-w85-adoptnml01"
chmod 0700 "$TEARDOWN_BASE/ibex-w85-adoptnml01"
if env IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
  bash "$LAUNCHER" --render-only --run-id adoptnml01 --edge-port "$(free_port)" \
  >"$WORK/adoptnml.log" 2>&1; then
  fail "an unmarked pre-existing run directory was adopted"
fi
grep -q 'did not create it' "$WORK/adoptnml.log" ||
  { cat "$WORK/adoptnml.log" >&2; fail "the unmarked directory refusal did not say it was not created here"; }
[[ "$(stat -c %a "$TEARDOWN_BASE/ibex-w85-adoptnml01")" == "700" ]] ||
  fail "the unmarked run directory's mode changed"
[[ ! -e "$TEARDOWN_BASE/ibex-w85-adoptnml01/.w85-run" ]] ||
  fail "a marker was written into a directory this invocation did not create"

make_run adoptmode1
chmod 0755 "$TEARDOWN_BASE/ibex-w85-adoptmode1"
marker_before="$(sha256sum "$TEARDOWN_BASE/ibex-w85-adoptmode1/.w85-run" | cut -d' ' -f1)"
if env IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id adoptmode1 >"$WORK/adoptmode.log" 2>&1; then
  fail "a marked run directory that is not private was adopted"
fi
grep -q 'not private' "$WORK/adoptmode.log" ||
  { cat "$WORK/adoptmode.log" >&2; fail "the non-private marked directory was not refused by name"; }
[[ "$(stat -c %a "$TEARDOWN_BASE/ibex-w85-adoptmode1")" == "755" ]] ||
  fail "the launcher tightened a directory it did not create"
[[ "$marker_before" == "$(sha256sum "$TEARDOWN_BASE/ibex-w85-adoptmode1/.w85-run" | cut -d' ' -f1)" ]] ||
  fail "the launcher rewrote the marker of a directory it did not create"
pass "a reused run directory is adopted only when it is private and marked for this run"

make_run teardown1
TEARDOWN_KEY="$(run_key "$TEARDOWN_BASE" teardown1)"
TEARDOWN_PROJECT="ibex-w85-teardown1-$TEARDOWN_KEY"
: >"$WORK/teardown.log"
STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$TEARDOWN_BASE/ibex-w85-teardown1/render-fixture.json" \
  IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown teardown1 >"$WORK/teardown.out" 2>&1 ||
  { cat "$WORK/teardown.out" >&2; fail "teardown of a marked run failed"; }
[[ ! -e "$TEARDOWN_BASE/ibex-w85-teardown1" ]] || fail "teardown left the run directory behind"
[[ "$(wc -l <"$WORK/teardown.log")" == "2" ]] ||
  fail "teardown did not both re-validate the overlay and run the removal"
validate_line="$(sed -n 1p "$WORK/teardown.log")"
down_line="$(sed -n 2p "$WORK/teardown.log")"
grep -q -- ' config --format json$' <<<"$validate_line" ||
  fail "teardown did not re-render the overlay first: $validate_line"
for line in "$validate_line" "$down_line"; do
  grep -q -- "-p $TEARDOWN_PROJECT " <<<"$line" || fail "teardown did not select the run's project: $line"
  grep -q -- "-f $COMPOSE_FILE " <<<"$line" || fail "teardown did not use the profile file: $line"
  grep -q -- "-f $TEARDOWN_BASE/ibex-w85-teardown1/compose.override.yml " <<<"$line" ||
    fail "teardown did not use the run's overlay: $line"
  grep -q -- " --env-file $TEARDOWN_BASE/ibex-w85-teardown1/.env " <<<"$line" ||
    fail "teardown did not use the run's env file: $line"
  if grep -q -- "$SHIPPED_PROJECT" <<<"$line"; then
    fail "teardown named the shipped project: $line"
  fi
done
grep -qE -- ' down -v --remove-orphans$' <<<"$down_line" ||
  fail "teardown did not run the scoped teardown command: $down_line"
pass "teardown re-proves the overlay and removes exactly the marked run"

teardown_refuses() {
  local description="$1" expected="$2" render_json="${3:-$WORK/render.json}"
  shift 3
  local log="$WORK/teardown-refuse.log"
  : >"$WORK/teardown.log"
  if env STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$render_json" \
    IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    bash "$LAUNCHER" "$@" >"$log" 2>&1; then
    fail "$description: teardown exited zero"
  fi
  grep -q -- "$expected" "$log" || {
    cat "$log" >&2
    fail "$description: expected the message '$expected'"
  }
  if grep -q -- ' down ' "$WORK/teardown.log"; then
    fail "$description: teardown ran the removal before the refusal"
  fi
}

# A marker is the only proof that this launcher created the directory.
mkdir -p "$TEARDOWN_BASE/ibex-w85-nomarker1"
chmod 0700 "$TEARDOWN_BASE/ibex-w85-nomarker1"
printf 'services: {}\n' >"$TEARDOWN_BASE/ibex-w85-nomarker1/compose.override.yml"
teardown_refuses "a directory without a marker" "did not create it" "$WORK/render.json" --teardown nomarker1
[[ -d "$TEARDOWN_BASE/ibex-w85-nomarker1" ]] || fail "the unmarked directory was removed"

# An overlay that does not isolate the run is refused before `down -v`, even
# when the marker is well formed: `down -v` deletes by the overlay's names.
make_run badoverlay1 shipped-network
teardown_refuses "an overlay naming the shipped network" "not the isolated one" \
  "$WORK/render.json" --teardown badoverlay1
[[ -d "$TEARDOWN_BASE/ibex-w85-badoverlay1" ]] || fail "an unproven overlay still removed the directory"
[[ "$(stat -c %a "$TEARDOWN_BASE/ibex-w85-badoverlay1/render-teardown.json")" == "600" ]] ||
  fail "teardown wrote its credential-bearing render with a permissive mode"
[[ "$(stat -c %a "$TEARDOWN_BASE/ibex-w85-badoverlay1/render.log")" == "600" ]] ||
  fail "teardown wrote its render log with a permissive mode"

# The teardown path writes the same credential-bearing render, so it proves the
# directory is private before opening anything in it.
make_run publicmode1
chmod 0755 "$TEARDOWN_BASE/ibex-w85-publicmode1"
teardown_refuses "a run directory that is not private" "expected 0700" \
  "$WORK/render.json" --teardown publicmode1
[[ -d "$TEARDOWN_BASE/ibex-w85-publicmode1" ]] ||
  fail "a non-private run directory was removed"
[[ ! -e "$TEARDOWN_BASE/ibex-w85-publicmode1/render-teardown.json" ]] ||
  fail "teardown wrote into a run directory it had not proven private"

# Teardown derives the port from the marker, so an ambient value that disagrees
# cannot block removing a run that was created with another port.
make_run ambientport1
: >"$WORK/teardown.log"
STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$WORK/render.json" \
  IBEX_W85_EDGE_PORT=80 IBEX_W85_RUN_BASE="$TEARDOWN_BASE" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown ambientport1 >"$WORK/ambientport.log" 2>&1 ||
  { cat "$WORK/ambientport.log" >&2; fail "an ambient edge port blocked a teardown"; }
[[ ! -e "$TEARDOWN_BASE/ibex-w85-ambientport1" ]] ||
  fail "teardown left the ambient-port run behind"

# A run that never generated its .env cannot have started; teardown removes the
# directory without contacting the engine.
make_run noenv0001
rm -f "$TEARDOWN_BASE/ibex-w85-noenv0001/.env"
: >"$WORK/teardown.log"
STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$TEARDOWN_BASE" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown noenv0001 >"$WORK/noenv.log" 2>&1 ||
  { cat "$WORK/noenv.log" >&2; fail "a run without a .env could not be removed"; }
[[ ! -e "$TEARDOWN_BASE/ibex-w85-noenv0001" ]] || fail "the .env-less run was left behind"
if grep -q ' down ' "$WORK/teardown.log"; then
  fail "teardown contacted the engine for a run that never started"
fi

# A marker written before the port was recorded derives it from the run's own
# .env, so the run is not stranded: teardown still removes exactly that run.
make_run legacy01
sed -i '/^edge_port=/d' "$TEARDOWN_BASE/ibex-w85-legacy01/.w85-run"
: >"$WORK/teardown.log"
STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$WORK/render.json" \
  IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown legacy01 >"$WORK/legacy.log" 2>&1 ||
  { cat "$WORK/legacy.log" >&2; fail "a run without a recorded port could not be torn down"; }
[[ ! -e "$TEARDOWN_BASE/ibex-w85-legacy01" ]] ||
  fail "the legacy run was left behind"

# With no port in the marker and none in .env there is nothing to derive from.
make_run noport001
sed -i '/^edge_port=/d' "$TEARDOWN_BASE/ibex-w85-noport001/.w85-run"
: >"$TEARDOWN_BASE/ibex-w85-noport001/.env"
teardown_refuses "a run with no recorded port anywhere" "cannot determine" \
  "$WORK/render.json" --teardown noport001

# A recorded port that is not a canonical decimal is refused, not adopted.
make_run badport01
sed -i 's/^edge_port=.*/edge_port=08/' "$TEARDOWN_BASE/ibex-w85-badport01/.w85-run"
teardown_refuses "a marker recording a non-canonical port" "invalid edge port" \
  "$WORK/render.json" --teardown badport01

# A symlinked marker is refused before the port is read through it.
make_run linkmarker1
mv "$TEARDOWN_BASE/ibex-w85-linkmarker1/.w85-run" "$TEARDOWN_BASE/ibex-w85-linkmarker1/marker-target"
ln -s marker-target "$TEARDOWN_BASE/ibex-w85-linkmarker1/.w85-run"
teardown_refuses "a symlinked marker" "$NOT_REGULAR_FILE" \
  "$WORK/render.json" --teardown linkmarker1
[[ -f "$TEARDOWN_BASE/ibex-w85-linkmarker1/marker-target" ]] ||
  fail "the symlinked marker's target was removed"

# A directory written before the engine was recorded is refused with the
# migration message, on both the render and the teardown path.
make_run legacy02
sed -i '/^engine_/d' "$TEARDOWN_BASE/ibex-w85-legacy02/.w85-run"
if env STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$WORK/render.json" \
  IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown legacy02 >"$WORK/legacy02.log" 2>&1; then
  fail "a run without an engine record was torn down"
fi
grep -q 'earlier build' "$WORK/legacy02.log" ||
  { cat "$WORK/legacy02.log" >&2; fail "the pre-engine run was not refused with the migration message"; }

# Both ends of the permitted range are accepted when the run records them.
for boundary in 1024 65535; do
  id="bound$boundary"
  make_run "$id"
  sed -i "s/^edge_port=.*/edge_port=$boundary/" "$TEARDOWN_BASE/ibex-w85-$id/.w85-run"
  sed -i "s/^IBEX_EDGE_PORT=.*/IBEX_EDGE_PORT=$boundary/" "$TEARDOWN_BASE/ibex-w85-$id/.env"
  : >"$WORK/teardown.log"
  STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$WORK/render.json" \
    IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    bash "$LAUNCHER" --teardown "$id" >"$WORK/bound.log" 2>&1 ||
    { cat "$WORK/bound.log" >&2; fail "the boundary port $boundary was refused"; }
  [[ ! -e "$TEARDOWN_BASE/ibex-w85-$id" ]] || fail "the boundary run $boundary was left behind"
done

# A marker naming another project, another tree, or the shipped profile is
# refused, and nothing is deleted.
make_run wrongproj1
sed -i 's/^project=.*/project=ibex-w85-otherrun/' "$TEARDOWN_BASE/ibex-w85-wrongproj1/.w85-run"
teardown_refuses "a marker naming another project" "does not match" "$WORK/render.json" --teardown wrongproj1
[[ -d "$TEARDOWN_BASE/ibex-w85-wrongproj1" ]] || fail "a mismatched marker still removed the directory"

make_run wrongbase1
sed -i "s|^run_base=.*|run_base=/tmp/elsewhere|" "$TEARDOWN_BASE/ibex-w85-wrongbase1/.w85-run"
teardown_refuses "a marker naming another base" "pass --run-base" "$WORK/render.json" --teardown wrongbase1

make_run shipped1
sed -i "s|^project=.*|project=$SHIPPED_PROJECT|" "$TEARDOWN_BASE/ibex-w85-shipped1/.w85-run"
teardown_refuses "a marker naming the shipped project" "does not match" "$WORK/render.json" --teardown shipped1

# A symlinked run directory must not be operated through.
make_run symlink1
mkdir -p "$WORK/sym-teardown-target" "$WORK/sym-teardown-base"
chmod 0700 "$WORK/sym-teardown-base"
mv "$TEARDOWN_BASE/ibex-w85-symlink1" "$WORK/sym-teardown-target/run"
sed -i "s|^run_root=.*|run_root=$WORK/sym-teardown-base/ibex-w85-symlink1|" \
  "$WORK/sym-teardown-target/run/.w85-run"
sed -i "s|^run_base=.*|run_base=$WORK/sym-teardown-base|" "$WORK/sym-teardown-target/run/.w85-run"
ln -s ../sym-teardown-target/run "$WORK/sym-teardown-base/ibex-w85-symlink1"
if env STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$WORK/render.json" \
  IBEX_W85_RUN_BASE="$WORK/sym-teardown-base" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown symlink1 >"$WORK/sym-teardown.log" 2>&1; then
  fail "a symlinked run directory was torn down"
fi
grep -q 'symbolic link' "$WORK/sym-teardown.log" || {
  cat "$WORK/sym-teardown.log" >&2
  fail "the symlink teardown refusal did not name the cause"
}
[[ -d "$WORK/sym-teardown-target/run" ]] || fail "a symlinked run directory removed its target"

teardown_refuses "an invalid run id" "run id must match" "$WORK/render.json" --teardown Not_A_Run
teardown_refuses "a run that does not exist" "no run directory" "$WORK/render.json" --teardown absentrun1
pass "teardown refuses anything it did not create or cannot verify"

# A run is bound to the base it was created under. Copying it into another base
# gives a different derived project, so the copy is refused instead of being
# used to address the original run's resources.
make_run crossbase1
CROSS_BASE="$WORK/cross-base"
mkdir -p "$CROSS_BASE"
cp -a "$TEARDOWN_BASE/ibex-w85-crossbase1" "$CROSS_BASE/ibex-w85-crossbase1"
: >"$WORK/teardown.log"
if env STUB_LOG="$WORK/teardown.log" \
  STUB_RENDER_JSON="$CROSS_BASE/ibex-w85-crossbase1/render-fixture.json" \
  IBEX_W85_RUN_BASE="$CROSS_BASE" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown crossbase1 >"$WORK/crossbase.log" 2>&1; then
  fail "a run copied into another base was torn down"
fi
grep -q 'does not match' "$WORK/crossbase.log" ||
  { cat "$WORK/crossbase.log" >&2; fail "the cross-base copy was not refused by name"; }
if grep -q ' down ' "$WORK/teardown.log"; then
  fail "a cross-base teardown reached down"
fi
[[ -d "$TEARDOWN_BASE/ibex-w85-crossbase1" ]] ||
  fail "the original run was removed by a teardown from another base"
pass "a run is bound to its base and cannot be addressed from another"

# The recorded engine identity is checked: another front-end, or the same one
# with a different connection variable, is refused before anything is removed.
make_run enginemix1
cp "$WORK/render-compose" "$WORK/other-compose"
chmod 0755 "$WORK/other-compose"
: >"$WORK/teardown.log"
if env STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$WORK/render.json" \
  IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/other-compose" \
  bash "$LAUNCHER" --teardown enginemix1 >"$WORK/engine.log" 2>&1; then
  fail "a teardown through a different engine was accepted"
fi
grep -q 'different connection' "$WORK/engine.log" ||
  { cat "$WORK/engine.log" >&2; fail "the engine mismatch was not refused by name"; }
if grep -q ' down ' "$WORK/teardown.log"; then
  fail "a teardown reached down through a different engine"
fi

make_run enginemix2
: >"$WORK/teardown.log"
if env STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$WORK/render.json" \
  DOCKER_HOST=tcp://example.invalid:2375 \
  IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown enginemix2 >"$WORK/conn.log" 2>&1; then
  fail "a teardown with a different connection variable was accepted"
fi
grep -q 'different connection' "$WORK/conn.log" ||
  { cat "$WORK/conn.log" >&2; fail "the connection mismatch was not refused by name"; }
if grep -q 'example.invalid' "$TEARDOWN_BASE/ibex-w85-enginemix2/.w85-run"; then
  fail "an environment value was written into the marker"
fi
pass "a run records its engine and refuses a different engine or connection"

if ((compose_available)); then

# --- 7. edge-port reservations --------------------------------------------
#
# The port is claimed under an exclusive link in the run base, so two runs
# cannot choose the same port, and a closed claim is reclaimed.

port_dup="$(free_port)"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85dup0001 --edge-port "$port_dup" >"$WORK/dup-a.log" 2>&1 ||
  { cat "$WORK/dup-a.log" >&2; fail "the first duplicate-port run failed"; }
[[ -f "$W85_PORT_DIR/port-$port_dup.lock" ]] || fail "the edge port was not reserved"
if env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85dup0002 --edge-port "$port_dup" >"$WORK/dup-b.log" 2>&1; then
  fail "a second run claimed a port another run holds"
fi
grep -q 'reserved by run' "$WORK/dup-b.log" ||
  { cat "$WORK/dup-b.log" >&2; fail "the port collision was not refused by name"; }

port_busy="$(free_port)"
python3 - "$port_busy" <<'HOLD' &
import socket
import sys
import time

held = socket.socket()
held.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
held.bind(("0.0.0.0", int(sys.argv[1])))
held.listen(1)
time.sleep(20)
HOLD
holder=$!
sleep 1
if env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85busy001 --edge-port "$port_busy" >"$WORK/busy.log" 2>&1; then
  kill "$holder" 2>/dev/null || true
  fail "a port already bound on the host was accepted"
fi
kill "$holder" 2>/dev/null || true
wait "$holder" 2>/dev/null || true
grep -q 'already bound' "$WORK/busy.log" ||
  { cat "$WORK/busy.log" >&2; fail "the bound port was not refused by name"; }
pass "a reserved or already-bound edge port is refused"

# A claim whose run directory is gone is stale and must not block a new run.
port_stale="$(free_port)"
mkdir -p "$W85_PORT_DIR"
printf 'run_id=gone00001\nrun_base=%s\n' "$RUNS" >"$W85_PORT_DIR/port-$port_stale.lock"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85stale001 --edge-port "$port_stale" >"$WORK/stale.log" 2>&1 ||
  { cat "$WORK/stale.log" >&2; fail "a stale port claim blocked a new run"; }
pass "a stale port claim is reclaimed"

# Teardown releases the port it recorded, so the next run can use it.
port_rel="$(free_port)"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85rel0001 --edge-port "$port_rel" >"$WORK/rel-a.log" 2>&1 ||
  { cat "$WORK/rel-a.log" >&2; fail "the release run failed to create"; }
STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$RUNS/ibex-w85-w85rel0001/render-overlay.json" \
  IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown w85rel0001 >"$WORK/rel-b.log" 2>&1 ||
  { cat "$WORK/rel-b.log" >&2; fail "the release run could not be torn down"; }
[[ ! -e "$W85_PORT_DIR/port-$port_rel.lock" ]] || fail "teardown did not release the edge port"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85rel0002 --edge-port "$port_rel" >"$WORK/rel-c.log" 2>&1 ||
  { cat "$WORK/rel-c.log" >&2; fail "the released port could not be reused"; }
pass "teardown releases the port for the next run"

# Two launchers started together on one port: exactly one may win.
port_race="$(free_port)"
r1=0
r2=0
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85race0001 --edge-port "$port_race" >"$WORK/race-a.log" 2>&1 &
pid1=$!
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85race0002 --edge-port "$port_race" >"$WORK/race-b.log" 2>&1 &
pid2=$!
wait "$pid1" || r1=$?
wait "$pid2" || r2=$?
wins=0
((r1 == 0)) && wins=$((wins + 1))
((r2 == 0)) && wins=$((wins + 1))
[[ "$wins" == "1" ]] ||
  { cat "$WORK/race-a.log" "$WORK/race-b.log" >&2; fail "two concurrent runs both claimed one port"; }
pass "two concurrent runs cannot claim the same port"

# Two launchers for the *same* run id, each with its own port, started together:
# the per-run lock serialises them, so the first decides the run and the second
# is refused instead of re-deciding the port for a directory it did not create.
port_same_a="$(free_port)"
port_same_b="$(free_port)"
while [[ "$port_same_b" == "$port_same_a" ]]; do
  port_same_b="$(free_port)"
done
same_id=w85sameid01
s1=0
s2=0
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id "$same_id" --edge-port "$port_same_a" >"$WORK/same-a.log" 2>&1 &
same_pid1=$!
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id "$same_id" --edge-port "$port_same_b" >"$WORK/same-b.log" 2>&1 &
same_pid2=$!
wait "$same_pid1" || s1=$?
wait "$same_pid2" || s2=$?
same_wins=0
((s1 == 0)) && same_wins=$((same_wins + 1))
((s2 == 0)) && same_wins=$((same_wins + 1))
[[ "$same_wins" == "1" ]] ||
  { cat "$WORK/same-a.log" "$WORK/same-b.log" >&2; fail "two launchers for one run id exited $s1/$s2"; }
same_dir="$RUNS/ibex-w85-$same_id"
[[ -f "$same_dir/.w85-run" ]] || fail "the winning launcher's run directory was removed by the other"
[[ -f "$same_dir/.env" ]] || fail "the winning launcher's generated .env was removed by the other"
same_recorded="$(sed -n 's/^edge_port=//p' "$same_dir/.w85-run" | head -n1)"
[[ "$same_recorded" == "$port_same_a" || "$same_recorded" == "$port_same_b" ]] ||
  fail "the surviving run recorded a port neither launcher asked for"
if [[ "$s1" == "0" ]]; then
  grep -q 'refusing to change the edge port' "$WORK/same-b.log" ||
    { cat "$WORK/same-b.log" >&2; fail "the losing launcher did not refuse the run's recorded port"; }
else
  grep -q 'refusing to change the edge port' "$WORK/same-a.log" ||
    { cat "$WORK/same-a.log" >&2; fail "the losing launcher did not refuse the run's recorded port"; }
fi
pass "two concurrent launchers for one run id cannot both decide its layout"

# The registry is per-user and private, and a claim in it is host-global: two
# bases cannot hold the same port.
[[ "$(stat -c %a "$W85_PORT_DIR")" == "700" ]] || fail "the port registry is not private"
port_x="$(free_port)"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85xbase001 --edge-port "$port_x" >"$WORK/xbase-a.log" 2>&1 ||
  { cat "$WORK/xbase-a.log" >&2; fail "the first cross-base run failed"; }
mkdir -p "$WORK/base-two"
if env IBEX_W85_RUN_BASE="$WORK/base-two" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85xbase002 --edge-port "$port_x" >"$WORK/xbase-b.log" 2>&1; then
  fail "a second base claimed a port another base holds"
fi
grep -q 'reserved by run' "$WORK/xbase-b.log" ||
  { cat "$WORK/xbase-b.log" >&2; fail "the cross-base port collision was not refused by name"; }
pass "the port registry is private and a claim is host-global"

# A registry directory the launcher does not own, or one that is not already
# private, is refused rather than tightened.
mkdir -p "$WORK/loose-registry"
chmod 0755 "$WORK/loose-registry"
if env W85_PORT_DIR="$WORK/loose-registry" IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85loose01 --edge-port "$(free_port)" >"$WORK/loose.log" 2>&1; then
  fail "a non-private port registry was accepted"
fi
grep -q 'not a private directory' "$WORK/loose.log" ||
  { cat "$WORK/loose.log" >&2; fail "the non-private registry was not refused by name"; }
[[ "$(stat -c %a "$WORK/loose-registry")" == "755" ]] ||
  fail "the launcher changed the mode of a directory it does not own"
pass "a non-private port registry is refused, not tightened"

# --up proves the run, claims its port, repeats the full base-vs-overlay
# comparison, checks every secret file, and only then starts.
port_up="$(free_port)"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85up000001 --edge-port "$port_up" >"$WORK/up-create.log" 2>&1 ||
  { cat "$WORK/up-create.log" >&2; fail "the run for --up could not be created"; }
: >"$WORK/teardown.log"
STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --up w85up000001 >"$WORK/up.log" 2>&1 ||
  { cat "$WORK/up.log" >&2; fail "--up refused a valid run"; }
[[ "$(wc -l <"$WORK/teardown.log")" == "3" ]] ||
  { cat "$WORK/teardown.log" >&2; fail "--up did not run exactly base-config, overlay-config, up"; }
up_overlay="$RUNS/ibex-w85-w85up000001/compose.override.yml"
grep -q -- ' config --format json' <<<"$(sed -n 1p "$WORK/teardown.log")" ||
  fail "--up did not render first"
if grep -q -- "-f $up_overlay " <<<"$(sed -n 1p "$WORK/teardown.log")"; then
  fail "--up rendered the overlay before the shipped file"
fi
grep -q -- "-f $up_overlay " <<<"$(sed -n 2p "$WORK/teardown.log")" ||
  fail "--up did not render the overlay second"
grep -qE -- ' up -d --wait$' <<<"$(sed -n 3p "$WORK/teardown.log")" ||
  fail "--up did not start last: $(sed -n 3p "$WORK/teardown.log")"
[[ -f "$W85_PORT_DIR/port-$port_up.lock" ]] ||
  fail "a successful start did not keep its port claim"
for line in $(seq 1 3); do
  grep -q -- "-p $(python3 -c "import json;print(json.load(open('$RUNS/ibex-w85-w85up000001/render-overlay.json'))['name'])") " \
    <<<"$(sed -n "${line}p" "$WORK/teardown.log")" ||
    fail "--up call $line did not use the run's project"
done
# A copy of the run in another base is refused by name, before any Compose call.
mkdir -p "$WORK/base-two"
cp -a "$RUNS/ibex-w85-w85up000001" "$WORK/base-two/ibex-w85-w85up000001"
: >"$WORK/teardown.log"
if STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$WORK/base-two" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --up w85up000001 >"$WORK/up2.log" 2>&1; then
  fail "a run copied into another base was started"
fi
grep -qE 'does not match|pass --run-base' "$WORK/up2.log" ||
  { cat "$WORK/up2.log" >&2; fail "the cross-base start was not refused by name"; }
if grep -qE -- ' (up|down) ' "$WORK/teardown.log"; then
  fail "a cross-base start reached the engine"
fi

# A start that fails its own proof releases the claim it took, so the port is
# not stranded and a corrected overlay can be started or torn down later.
port_fail="$(free_port)"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85up000002 --edge-port "$port_fail" >"$WORK/upf-create.log" 2>&1 ||
  { cat "$WORK/upf-create.log" >&2; fail "the failed-start run could not be created"; }
sed -i "s|^    name: \".*\"$|    name: \"ibex-v1-single-node-internal\"|" \
  "$RUNS/ibex-w85-w85up000002/compose.override.yml"
: >"$WORK/teardown.log"
if STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --up w85up000002 >"$WORK/upf.log" 2>&1; then
  fail "a start with a shipped-network overlay succeeded"
fi
[[ ! -e "$W85_PORT_DIR/port-$port_fail.lock" ]] ||
  fail "a failed start left its port claim behind"
if grep -qE -- ' up ' "$WORK/teardown.log"; then
  fail "a start that failed its proof still called up"
fi

# A failed `compose up` keeps its claim: a partial stack may hold the port and
# only teardown may release it.
: >"$WORK/teardown.log"
if STUB_LOG="$WORK/teardown.log" STUB_UP_FAIL=1 IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --up w85up000001 >"$WORK/upfail.log" 2>&1; then
  fail "a failing compose up was reported as success"
fi
[[ -f "$W85_PORT_DIR/port-$port_up.lock" ]] ||
  fail "a failed compose up released the claim a partial stack may hold"
[[ -d "$RUNS/ibex-w85-w85up000001" ]] || fail "a failed compose up removed the run directory"

# Path proof precedes the marker read on the start path too.
make_run linksup001
mv "$TEARDOWN_BASE/ibex-w85-linksup001/.w85-run" "$TEARDOWN_BASE/ibex-w85-linksup001/marker-target"
ln -s marker-target "$TEARDOWN_BASE/ibex-w85-linksup001/.w85-run"
: >"$WORK/teardown.log"
if STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$TEARDOWN_BASE" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --up linksup001 >"$WORK/upsym.log" 2>&1; then
  fail "a symlinked marker was accepted by --up"
fi
grep -q "$NOT_REGULAR_FILE" "$WORK/upsym.log" ||
  { cat "$WORK/upsym.log" >&2; fail "--up did not refuse the symlinked marker by name"; }
[[ -f "$TEARDOWN_BASE/ibex-w85-linksup001/marker-target" ]] ||
  fail "the symlinked marker's target was removed"
if grep -qE -- ' (up|down) ' "$WORK/teardown.log"; then
  fail "--up reached the engine through a symlinked marker"
fi
pass "--up proves identity, claims the port and starts only after the full comparison"

# --- 8. staging and signal cleanup ----------------------------------------
#
# Staging uses mktemp, so nothing predictable is left behind and a transient
# failure cannot expose a partial file.

[[ -z "$(find "$a" -name '.stage.*' -print -quit)" ]] ||
  fail "a staging file survived a successful render"
[[ -z "$(find "$a" -name '*.tmp.*' -print -quit)" ]] ||
  fail "a predictable temporary file survived a successful render"

cat >"$WORK/slow-compose" <<'STUB'
#!/usr/bin/env bash
set -uo pipefail
: >"${STUB_STARTED:?}"
sleep 5
STUB
chmod 0755 "$WORK/slow-compose"
port_sig="$(free_port)"
STUB_STARTED="$WORK/sig.started" IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/slow-compose" \
  bash "$LAUNCHER" --render-only --run-id w85sig00001 --edge-port "$port_sig" >"$WORK/sig.log" 2>&1 &
sig_pid=$!
for _ in $(seq 1 60); do
  [[ -f "$WORK/sig.started" ]] && break
  sleep 1
done
[[ -f "$WORK/sig.started" ]] || { kill "$sig_pid" 2>/dev/null || true; fail "the signal run never reached Compose"; }
kill -TERM "$sig_pid" 2>/dev/null || true
sig_rc=0
wait "$sig_pid" || sig_rc=$?
[[ "$sig_rc" != "0" ]] || fail "a terminated run reported success"
[[ ! -e "$RUNS/ibex-w85-w85sig00001" ]] || fail "a terminated run left its directory behind"
[[ ! -e "$W85_PORT_DIR/port-$port_sig.lock" ]] || fail "a terminated run left its port claim behind"
pass "a terminated run removes its directory and its port claim"

fi

# --- 9. the launcher never routes through the shipped wrappers -------------

if grep -vE '^[[:space:]]*#' "$LAUNCHER" | grep -qE '(^|[^[:alnum:]_-])(make|dev-tool)([^[:alnum:]_-]|$)'; then
  fail "the launcher references make or dev-tool outside a comment"
fi
pass "the launcher does not route through make v1-* or dev-tool"

echo "w85 tenancy profile tests: PASS ($PASSED cases)"
