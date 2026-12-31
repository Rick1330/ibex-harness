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
#      operator-material bind from the run directory, declares exactly the
#      profile's four volumes under the run's project, mounts only the run's own
#      byte-identical Caddyfile copy, keeps every service on the one internal
#      network (or on `edge`'s namespace) and pins no container name.
#   5. Comparing the isolated render with the shipped one, the only differences
#      are the network name, the ten secret files and the three bind sources
#      (pgBackRest, bootstrap, Caddyfile). The checker is fed one corrupted field
#      at a time and must refuse each.
#   6. Starting a run is a gate, not a command: `--up` proves the paths, the
#      marker, the base, the engine and the port, repeats the full base-vs-
#      overlay comparison and the secret check, records that it is about to
#      start, and only then calls `up` once. A failed proof releases a claim this
#      invocation created and keeps one it adopted; a failed render removes the
#      run directory it created instead of leaving generated keys behind.
#   7. Teardown re-proves the overlay it is about to hand to `down -v`, refuses
#      anything it did not create or cannot verify, and drives only the run's own
#      project and overlay. A run whose .env is gone but which recorded a start
#      attempt is preserved with its claim and refused, because the stack may
#      still exist; only a run known never to have tried to start is removed on
#      the strength of a missing .env.
#   8. No secret value is printed, a credential-bearing generator diagnostic is
#      never copied to the launcher's output, and the launcher never routes
#      through `make v1-*` or `infra/scripts/dev-tool.sh`, neither of which can
#      carry the overlay and the second of which forwards `-v` to `down`.
#
# The Compose-dependent cases are skipped with an explicit message when no
# Compose front-end is available; every negative case runs hermetically against
# fixtures. Nothing here starts a container, creates a network or volume, or
# reads the operator's secret material.
#
# Run directly: bash infra/scripts/test-w85-tenancy-profile.sh
set -euo pipefail
# The launcher refuses a run base another account can write to, so the harness
# pins its own umask: an ambient 0002 would make `mkdir -p` group-writable and
# every case would fail for the fixture's reason, not the launcher's.
umask 077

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

# free_port asks the kernel for an unused loopback port and records every port
# it hands out in this test run. The kernel can reuse an ephemeral port after
# the probe socket closes, so the allocation ledger keeps two renders in the
# same test from receiving the same port (and the launcher's port registry is
# checked too, in case an earlier claim already holds it).
free_port() {
  if [[ -z "${ALLOCATED_PORTS_FILE:-}" ]]; then
    echo "free_port: ALLOCATED_PORTS_FILE is not set" >&2
    return 1
  fi
  python3 - "$ALLOCATED_PORTS_FILE" "${W85_PORT_DIR:-}" <<'FREEPORT'
import os
import socket
import sys

alloc_file = sys.argv[1]
port_dir = sys.argv[2]

try:
    with open(alloc_file, "r", encoding="utf-8") as handle:
        used = {line.strip() for line in handle if line.strip()}
except FileNotFoundError:
    used = set()

held = []
chosen = None
try:
    for _ in range(200):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        held.append(probe)
        candidate = probe.getsockname()[1]
        if str(candidate) in used:
            continue
        if port_dir and os.path.exists(
            os.path.join(port_dir, "port-%d.lock" % candidate)
        ):
            continue
        chosen = candidate
        break
finally:
    for probe in held:
        probe.close()

if chosen is None:
    sys.stderr.write(
        "free_port: no unused loopback port found after 200 attempts\n"
    )
    sys.exit(1)

with open(alloc_file, "a", encoding="utf-8") as handle:
    handle.write("%d\n" % chosen)
    handle.flush()
    os.fsync(handle.fileno())
print(chosen)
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

# The Compose subcommand token the teardown assertions look for. Naming it once
# keeps the checks in step and stops the same literal being repeated in five
# places (SonarCloud shell:S1192).
DOWN_TOKEN=' down '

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
ALLOCATED_PORTS_FILE="$WORK/free-ports"
export ALLOCATED_PORTS_FILE
cleanup() {
  chmod -R u+rwX "$WORK" 2>/dev/null || true
  rm -rf -- "$WORK"
}
trap cleanup EXIT

# --- 0. free_port never hands out the same port twice in one run -----------

allocated_sample=()
for _ in $(seq 1 24); do
  allocated_sample+=("$(free_port)")
done
unique_ports="$(printf '%s\n' "${allocated_sample[@]}" | sort -u | wc -l)"
[[ "$unique_ports" -eq 24 ]] ||
  fail "free_port returned duplicates in one run ($unique_ports unique of 24)"
pass "free_port never returns a duplicate port within one test run"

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

# The volume contract is a fixed set, not a reading of whatever the profile
# happens to declare today: `down -v` deletes the volumes the render names, so a
# profile volume missing from the checker's list would pass while a renamed key
# removed the wrong data. Both lists must agree exactly.
python3 - "$COMPOSE_FILE" "$CHECKER" <<'PY' || fail "the checker's volume contract does not match the profile"
import re
import sys

compose_path, checker_path = sys.argv[1:]
with open(compose_path, encoding="utf-8") as handle:
    compose = handle.read()
block = compose.split("\nvolumes:\n", 1)[1].split("\nnetworks:\n", 1)[0]
declared = re.findall(r"^  ([A-Za-z0-9_.-]+):$", block, re.M)
with open(checker_path, encoding="utf-8") as handle:
    checker = handle.read()
match = re.search(r"^PROFILE_VOLUME_KEYS = \((.*?)\)", checker, re.M | re.S)
if match is None:
    print("the checker has no PROFILE_VOLUME_KEYS contract", file=sys.stderr)
    sys.exit(1)
keys = re.findall(r'"([^"]+)"', match.group(1))
if sorted(keys) != sorted(declared):
    print(f"profile declares {declared}, checker contract {keys}", file=sys.stderr)
    sys.exit(1)
if len(set(keys)) != len(keys):
    print("the checker's volume contract repeats a key", file=sys.stderr)
    sys.exit(1)
PY
pass "the checker's volume contract names exactly the profile's volumes"

# --- 2. the render checker against corrupted fixtures ---------------------
#
# Each fixture is one field away from a valid pair. The checker must accept the
# clean pair and refuse every corruption with a message naming the property.

cat >"$WORK/fixture.py" <<'PY'
import errno, json, os, sys

run_root, repo_root, mutation, outdir = sys.argv[1:5]
run_id = sys.argv[5] if len(sys.argv) > 5 else "fixture01"
project = sys.argv[6] if len(sys.argv) > 6 else f"ibex-w85-{run_id}"
SECRETS = ["auth.crt", "auth.key", "ca.crt", "edge.crt", "edge.key",
           "jwt_private.pem", "jwt_public.pem", "policy_private.pem",
           "policy_public_keys.json", "redis.conf"]
VOLUMES = ["postgres-data", "redis-data", "tei-cache", "objectstore-data"]

os.makedirs(os.path.join(run_root, "secrets"), exist_ok=True)
for key in SECRETS:
    open(os.path.join(run_root, "secrets", key), "w").close()

profile = os.path.join(repo_root, "infra", "compose", "v1-single-node")
committed_caddyfile = os.path.join(profile, "edge", "Caddyfile")


def build(isolated):
    network = f"{project}-internal" if isolated else "ibex-v1-single-node-internal"
    secrets_dir = os.path.join(run_root, "secrets") if isolated else os.path.join(profile, "secrets")
    bootstrap = os.path.join(run_root, "bootstrap") if isolated else os.path.join(profile, "bootstrap")
    pgbackrest = os.path.join(run_root, "pgbackrest") if isolated else os.path.join(repo_root, "infra", "backup", "pgbackrest")
    caddyfile = os.path.join(run_root, "caddy", "Caddyfile") if isolated else committed_caddyfile
    return {
        "name": project,
        "networks": {"internal": {"name": network}},
        "secrets": {key: {"file": os.path.join(secrets_dir, key)} for key in SECRETS},
        "volumes": {key: {"name": f"{project}_{key}"} for key in VOLUMES},
        "services": {
            "edge": {
                "networks": {"internal": None},
                "volumes": [{"type": "bind",
                             "source": caddyfile,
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
elif mutation == "volume-renamed":
    # A same-prefix rename passes a prefix test, and `down -v` would then remove
    # a volume the stack never filled while the filled one survives.
    render["volumes"]["postgres-data"]["name"] = f"{project}_postgres-data2"
elif mutation == "volume-extra":
    render["volumes"]["operator-data"] = {"name": f"{project}_operator-data"}
elif mutation == "volume-missing":
    del render["volumes"]["redis-data"]
elif mutation == "caddy-repo-source":
    # The overlay still binds the repository's shared file with `:Z`.
    render["services"]["edge"]["volumes"][0]["source"] = committed_caddyfile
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
elif mutation in ("caddy-altered", "caddy-missing", "caddy-symlink", "caddy-hardlink"):
    # The Caddyfile copy is a file on disk, not a rendered field: mutated below.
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
caddy_dir = os.path.join(run_root, "caddy")
os.makedirs(caddy_dir, exist_ok=True)
caddy_copy = os.path.join(caddy_dir, "Caddyfile")
with open(committed_caddyfile, "rb") as source:
    committed = source.read()
with open(caddy_copy, "wb") as target:
    target.write(committed)
if mutation == "caddy-altered":
    # One byte away from the committed file, still a regular file.
    with open(caddy_copy, "r+b") as handle:
        first = handle.read(1)
        handle.seek(0)
        handle.write(b"#" if first != b"#" else b"x")
elif mutation == "caddy-missing":
    os.remove(caddy_copy)
elif mutation == "caddy-symlink":
    # The link resolves to a byte-identical file, so only the link test refuses it.
    os.remove(caddy_copy)
    os.symlink(committed_caddyfile, caddy_copy)
elif mutation == "caddy-hardlink":
    # A hard link: a regular file, identical bytes, the run's own path -- but the
    # committed inode itself, which `:Z` would relabel. Only possible on one
    # filesystem; the caller skips the case when the link cannot be created.
    os.remove(caddy_copy)
    try:
        os.link(committed_caddyfile, caddy_copy)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        print("EXDEV: cannot hardlink across filesystems", file=sys.stderr)
        sys.exit(3)

json.dump(base, open(os.path.join(outdir, "base.json"), "w"))
json.dump(render, open(os.path.join(outdir, "render.json"), "w"))
PY

check_fixture() {
  local dir="$1" run_id="${2:-fixture01}" repo_root="${3:-$ROOT_DIR}"
  python3 "$CHECKER" \
    --base "$dir/base.json" --render "$dir/render.json" \
    --project "ibex-w85-$run_id" --network "ibex-w85-$run_id-internal" \
    --run-root "$dir/run" \
    --secrets-dir "$dir/run/secrets" \
    --bootstrap-dir "$dir/run/bootstrap" \
    --pgbackrest-dir "$dir/run/pgbackrest" \
    --repo-root "$repo_root" \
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
fixture_case volume-unscoped "not this run's own"
fixture_case volume-renamed "not this run's own"
fixture_case volume-extra "not part of the profile"
fixture_case volume-missing "does not declare the profile volume 'redis-data'"
fixture_case container-name "pins container_name"
fixture_case service-default-net "implicit default network"
fixture_case bootstrap-in-repo "bootstrap directory"
fixture_case pgbackrest-in-repo "pgBackRest directory"
fixture_case pgbackrest-shadow "expected this run's own directory"
fixture_case pgbackrest-moved "does not bind-mount the pgBackRest configuration directory"
fixture_case caddy-second-service "not the run's own copy"
fixture_case caddy-repo-source "not the run's own copy"
fixture_case caddy-altered "not byte-identical"
fixture_case caddy-missing "no Caddyfile copy"
fixture_case caddy-symlink "symbolic link"
fixture_case bind-outside "outside the run directory"
fixture_case bind-profile "outside the run directory"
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
  local dir="$1" mode="${2:-teardown}" repo_root="${3:-$ROOT_DIR}"
  local -a extra=()
  [[ "$mode" == "render" ]] || extra=(--skip-secret-existence)
  python3 "$CHECKER" \
    --render "$dir/render.json" \
    --project "ibex-w85-fixture01" --network "ibex-w85-fixture01-internal" \
    --run-root "$dir/run" \
    --secrets-dir "$dir/run/secrets" \
    --bootstrap-dir "$dir/run/bootstrap" \
    --pgbackrest-dir "$dir/run/pgbackrest" \
    --repo-root "$repo_root" \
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
grep -q "service 'helper' binds a Caddyfile that is not the run's own copy" \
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
grep -q 'outside the run directory' "$WORK/fixture-bind-outside/nobase.log" ||
  { cat "$WORK/fixture-bind-outside/nobase.log" >&2; fail "teardown mode did not name the foreign bind"; }
if check_fixture_no_base "$WORK/fixture-extra-secret" >"$WORK/fixture-extra-secret/nobase.log" 2>&1; then
  fail "teardown mode accepted an undeclared secret"
fi
pass "teardown mode refuses a foreign bind and an undeclared secret without a base diff"

# The volume set and the Caddyfile provenance are enforced without a base too:
# `down -v` deletes the volumes this render names, and the overlay mounts the
# Caddyfile this render names.
for mutation in volume-renamed volume-extra volume-missing \
  caddy-altered caddy-missing caddy-symlink caddy-repo-source; do
  dir="$WORK/fixture-$mutation"
  if check_fixture_no_base "$dir" >"$dir/nobase.log" 2>&1; then
    fail "the teardown-shaped check accepted '$mutation'"
  fi
done
pass "the volume set and the Caddyfile copy are proved without a base diff"

# A hard link is a regular file with identical bytes at the run's own path, so a
# content-only or realpath-only proof accepts it -- yet it is the operator's
# inode, and `:Z` would relabel the shared file. The fixture builds its own
# "repository" inside the test tree, because a link across filesystems is
# impossible (EXDEV) and this case must actually run on a host whose run base and
# checkout are on different filesystems, as they are here.
HARDLINK_REPO="$WORK/hardlink-repo"
mkdir -p "$HARDLINK_REPO/infra/compose/v1-single-node/edge" \
  "$HARDLINK_REPO/infra/compose/v1-single-node/secrets" \
  "$HARDLINK_REPO/infra/backup/pgbackrest"
cp "$ROOT_DIR/infra/compose/v1-single-node/edge/Caddyfile" \
  "$HARDLINK_REPO/infra/compose/v1-single-node/edge/Caddyfile"
hardlink_dir="$WORK/fixture-caddy-hardlink"
mkdir -p "$hardlink_dir/run"
hardlink_rc=0
python3 "$WORK/fixture.py" "$hardlink_dir/run" "$HARDLINK_REPO" caddy-hardlink \
  "$hardlink_dir" 2>"$hardlink_dir/fixture.log" || hardlink_rc=$?
if [[ "$hardlink_rc" == "3" ]]; then
  skip "cannot hardlink the committed Caddyfile on this filesystem (EXDEV); the hardlink case did not run"
elif [[ "$hardlink_rc" != "0" ]]; then
  cat "$hardlink_dir/fixture.log" >&2
  fail "the hardlink fixture could not be built"
else
  if check_fixture "$hardlink_dir" fixture01 "$HARDLINK_REPO" \
    >"$hardlink_dir/render.log" 2>&1; then
    fail "the render check accepted a hard link to the committed Caddyfile"
  fi
  grep -q 'hard link' "$hardlink_dir/render.log" || {
    cat "$hardlink_dir/render.log" >&2
    fail "the hard link was not refused by name in render mode"
  }
  if check_fixture_no_base "$hardlink_dir" teardown "$HARDLINK_REPO" \
    >"$hardlink_dir/nobase.log" 2>&1; then
    fail "the teardown-shaped check accepted a hard link to the committed Caddyfile"
  fi
  grep -q 'hard link' "$hardlink_dir/nobase.log" || {
    cat "$hardlink_dir/nobase.log" >&2
    fail "the hard link was not refused by name in teardown mode"
  }
  pass "a hard link to the committed Caddyfile is refused in render and teardown modes"
fi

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
# anything; `up` can fail on purpose and can emit engine output, which the
# launcher must not print; `config` answers with STUB_RENDER_JSON when a fixture is
# set (STUB_BASE_JSON answers the shipped-file render separately, so a render can
# be proved with no engine at all) and otherwise delegates to the real engine, so
# renders are real and the engine identity is stable across creation and teardown.
cat >"$WORK/render-compose" <<'STUB'
#!/usr/bin/env bash
set -uo pipefail
printf '%s\n' "$*" >>"${STUB_LOG:?}"
# Compose global options take a value, so the subcommand is the first argument
# after them. Matching the flattened "$*" would let a path that contains
# ' down ' decide the branch; each argument keeps its boundary here.
args=("$@")
sub=""
files=()
i=0
while ((i < ${#args[@]})); do
  case "${args[i]}" in
    -p|--project-name|--env-file|--profile|--project-directory) i=$((i + 2)) ;;
    -f|--file)
      files+=("${args[i + 1]:-}")
      i=$((i + 2))
      ;;
    --*=*|-*) i=$((i + 1)) ;;
    *)
      sub="${args[i]}"
      break
      ;;
  esac
done
case "$sub" in
  down) exit 0 ;;
  up)
    if [[ -n "${STUB_UP_LOG:-}" ]]; then
      printf '%s\n' "$STUB_UP_LOG"
    fi
    exit "${STUB_UP_FAIL:-0}"
    ;;
  config)
    if [[ -n "${STUB_BASE_JSON:-}" ]]; then
      for candidate in "${files[@]}"; do
        case "$candidate" in
          *compose.override.yml)
            cat "$STUB_RENDER_JSON"
            exit 0
            ;;
        esac
      done
      cat "$STUB_BASE_JSON"
      exit 0
    fi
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

# --- 3a. the Compose stub matches a subcommand, not a flattened string ------
#
# A checkout path can contain a word such as ' down '. The stub is called with
# the same argument shape the launcher uses, so a path stays one argument and the
# subcommand is decided by position: `config` must render and `up` must start,
# whatever the path around them says.
HWA_DIR="$WORK/check out/my down dir"
mkdir -p "$HWA_DIR"
printf '{"name":"hwa-base"}\n' >"$WORK/hwa-base.json"
printf '{"name":"hwa-render"}\n' >"$WORK/hwa-render.json"
if ! STUB_LOG="$WORK/hwa.log" STUB_BASE_JSON="$WORK/hwa-base.json" \
  STUB_RENDER_JSON="$WORK/hwa-render.json" \
  "$WORK/render-compose" -p hwa -f "$HWA_DIR/compose.yml" \
  --env-file "$HWA_DIR/.env" config --format json >"$WORK/hwa-base.out" 2>"$WORK/hwa-base.err"; then
  cat "$WORK/hwa-base.err" >&2
  fail "the stub failed a config call whose path contains ' down '"
fi
cmp -s "$WORK/hwa-base.out" "$WORK/hwa-base.json" || {
  cat "$WORK/hwa-base.out" >&2
  fail "the stub did not treat a path containing ' down ' as one argument"
}
STUB_LOG="$WORK/hwa.log" STUB_BASE_JSON="$WORK/hwa-base.json" \
  STUB_RENDER_JSON="$WORK/hwa-render.json" \
  "$WORK/render-compose" -p hwa -f "$HWA_DIR/compose.yml" \
  -f "$HWA_DIR/compose.override.yml" config --format json \
  >"$WORK/hwa-overlay.out" 2>"$WORK/hwa-overlay.err" || {
  cat "$WORK/hwa-overlay.err" >&2
  fail "the stub failed an overlay render whose path contains ' down '"
}
cmp -s "$WORK/hwa-overlay.out" "$WORK/hwa-render.json" || {
  cat "$WORK/hwa-overlay.out" >&2
  fail "the stub did not select the overlay by its file argument"
}
# `up` must reach the up branch: its own non-zero status is what proves it.
hwa_rc=0
env STUB_LOG="$WORK/hwa.log" STUB_UP_FAIL=42 \
  "$WORK/render-compose" --project-name=hwa -f "$HWA_DIR/compose.yml" \
  up -d --wait >"$WORK/hwa-up.out" 2>&1 || hwa_rc=$?
[[ "$hwa_rc" == 42 ]] || {
  cat "$WORK/hwa-up.out" >&2
  fail "the stub treated 'up' as another subcommand (exit $hwa_rc)"
}
pass "the Compose stub reads the subcommand as one argument, not a flattened string"

# The committed Caddyfile is never a mount source once the overlay mounts the
# run's own copy, so no render may rewrite or relabel it. Captured before the
# first render and compared after the last one.
REPO_CADDYFILE="$ROOT_DIR/infra/compose/v1-single-node/edge/Caddyfile"
caddy_repo_hash="$(sha256sum "$REPO_CADDYFILE" | cut -d' ' -f1)"
caddy_repo_mode="$(stat -c %a "$REPO_CADDYFILE")"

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
    [[ "$(stat -c %a "$dir/caddy")" == "700" ]] || fail "$dir/caddy is not mode 700"
    [[ "$(stat -c %a "$dir/caddy/Caddyfile")" == "600" ]] ||
      fail "$dir/caddy/Caddyfile is not mode 600"
    cmp -s "$dir/caddy/Caddyfile" "$REPO_CADDYFILE" ||
      fail "$dir/caddy/Caddyfile is not a copy of the committed Caddyfile"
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
        "IBEX_CREDENTIALS_MASTER_KEY", "IBEX_MEMORY_CREDENTIAL_KEY",
        "PGBACKREST_REPO1_CIPHER_PASS"]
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

  # A generation failure must not print the generator's diagnostics. The value it
  # refuses is an endpoint, and an endpoint is routinely a DSN with `user:pass@`
  # in it: the run's own .env is the only input a re-render reads, so the
  # sentinel is placed there exactly as a hand edit would. It is not a real
  # credential, and this case fails if either the launcher or the generator
  # repeats it.
  sentinel_id=w85sentinl1
  sentinel_port="$(free_port)"
  render_run "$sentinel_id" "$WORK/sentinel-create.log" "$sentinel_port" ||
    { cat "$WORK/sentinel-create.log" >&2; fail "the sentinel run could not be rendered"; }
  sentinel_dir="$RUNS/ibex-w85-$sentinel_id"
  sed -i 's|^IBEX_OBJECTSTORE_ENDPOINT=.*|IBEX_OBJECTSTORE_ENDPOINT=https://sentinel-user:sentinel-pass@sentinel-host/%40|' \
    "$sentinel_dir/.env"
  if env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    bash "$LAUNCHER" --render-only --run-id "$sentinel_id" >"$WORK/sentinel.log" 2>&1; then
    fail "a credential-bearing endpoint was accepted into the pgBackRest config"
  fi
  grep -q 'secret generation failed' "$WORK/sentinel.log" ||
    { cat "$WORK/sentinel.log" >&2; fail "the generation failure was not reported"; }
  for leaked in sentinel-user sentinel-pass; do
    if grep -q -- "$leaked" "$WORK/sentinel.log"; then
      cat "$WORK/sentinel.log" >&2
      fail "the launcher printed the generator's credential-bearing diagnostic ($leaked)"
    fi
    if grep -q -- "$leaked" "$sentinel_dir/generate.log" 2>/dev/null; then
      fail "the generator wrote the credential-bearing endpoint into its log ($leaked)"
    fi
  done
  grep -q 'generate.log' "$WORK/sentinel.log" ||
    { cat "$WORK/sentinel.log" >&2; fail "the failure did not name the log to read instead"; }
  [[ -d "$sentinel_dir" ]] ||
    fail "a failed re-render removed the run directory it did not create"
  pass "a generation failure names the log instead of printing credential-bearing diagnostics"
fi

# --- 3b. properties the launcher owns, proved with no engine ----------------
#
# The mode the container needs and the refusal to print a credential-bearing
# diagnostic are decided by the launcher and the generator, not by the engine, so
# they are proved here against the JSON stub. Skipping them when no Compose
# front-end is installed would leave the one directory the container must reach
# untested on exactly the host a fresh clone most likely is.

# stub_fixture writes the shipped-file and isolated render pair for one run id,
# then removes the run directory it had to create for the paths to be real, so the
# launcher creates a fresh one.
stub_fixture() {
  local id="$1" base="$WORK/stub-$1"
  mkdir -p "$base"
  python3 "$WORK/fixture.py" "$base/ibex-w85-$id" "$ROOT_DIR" none "$base" "$id" \
    "ibex-w85-$id-$(run_key "$base" "$id")"
  rm -rf "$base/ibex-w85-$id"
}

# stub_render runs one render-only invocation whose two Compose renders come from
# the fixture pair. The port is supplied only for a run that does not exist yet:
# a re-render adopts the recorded one.
stub_render() {
  local id="$1" base="$WORK/stub-$1"
  local -a args=(--render-only --run-id "$id")
  if [[ ! -d "$base/ibex-w85-$id" ]]; then
    args+=(--edge-port "$(free_port)")
  fi
  env IBEX_W85_RUN_BASE="$base" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
    STUB_LOG="$base/compose.log" STUB_BASE_JSON="$base/base.json" \
    STUB_RENDER_JSON="$base/render.json" \
    bash "$LAUNCHER" "${args[@]}" >"$base/render.log" 2>&1
}

stub_fixture pgmode0001
stub_render pgmode0001 || {
  cat "$WORK/stub-pgmode0001/render.log" >&2
  fail "a stub-backed render failed"
}
pgmode_dir="$WORK/stub-pgmode0001/ibex-w85-pgmode0001"
# The one directory the postgres container must traverse: the host uid that the
# image's uid 999 maps to is not this user, so search is granted on this directory
# alone. Every other directory stays private.
[[ "$(stat -c %a "$pgmode_dir/pgbackrest")" == "711" ]] ||
  fail "the pgBackRest directory is not mode 711, so the postgres container cannot reach pgbackrest.conf"
[[ "$(stat -c %a "$pgmode_dir")" == "700" ]] ||
  fail "granting container traversal widened the run directory"
[[ "$(stat -c %a "$pgmode_dir/secrets")" == "700" ]] ||
  fail "granting container traversal widened the secrets directory"
pass "the pgBackRest directory is traversable while the run and secrets stay private (no engine)"

# The run keeps its own Caddyfile copy, and the overlay mounts that copy: the
# operator's committed file must be untouched, with the same bytes and mode.
[[ "$(stat -c %a "$pgmode_dir/caddy")" == "700" ]] ||
  fail "the run's Caddyfile directory is not mode 700"
[[ "$(stat -c %a "$pgmode_dir/caddy/Caddyfile")" == "600" ]] ||
  fail "the run's Caddyfile copy is not mode 600"
cmp -s "$pgmode_dir/caddy/Caddyfile" "$REPO_CADDYFILE" ||
  fail "the run's Caddyfile copy is not byte-identical to the committed file"
grep -qF -- "$pgmode_dir/caddy/Caddyfile:/etc/caddy/Caddyfile:ro,Z" \
  "$pgmode_dir/compose.override.yml" ||
  fail "the overlay does not mount the run's own Caddyfile copy"
[[ "$(sha256sum "$REPO_CADDYFILE" | cut -d' ' -f1)" == "$caddy_repo_hash" ]] ||
  fail "a render rewrote the committed Caddyfile"
[[ "$(stat -c %a "$REPO_CADDYFILE")" == "$caddy_repo_mode" ]] ||
  fail "a render changed the mode of the committed Caddyfile"
pass "a render stages a private byte-identical Caddyfile copy and leaves the committed file untouched"

# The printed teardown command must be pasteable: the absolute script path and
# the base this run used, so the operator's shell selects the same run from any
# directory. Evaluated as shell, it must resolve to exactly those words.
teardown_cmd="$(sed -n 's/^  teardown  //p' "$WORK/stub-pgmode0001/render.log" | head -n1)"
[[ -n "$teardown_cmd" ]] || fail "a render did not print a teardown command"
printf '%s\n' "$teardown_cmd" >"$WORK/teardown-line.sh"
bash -n "$WORK/teardown-line.sh" || fail "the printed teardown command is not valid shell"
teardown_argv=()
eval "teardown_argv=( $teardown_cmd )"
[[ "${teardown_argv[0]}" == /* ]] ||
  fail "the teardown command uses a bare script name: ${teardown_argv[0]}"
[[ "$(realpath -m -- "${teardown_argv[0]}")" == "$(realpath -m -- "$LAUNCHER")" ]] ||
  fail "the teardown command names another script: ${teardown_argv[0]}"
[[ "$(printf '%s\n' "${teardown_argv[@]:1}")" == "$(printf '%s\n' --teardown pgmode0001 --run-base "$WORK/stub-pgmode0001")" ]] ||
  fail "the teardown command does not select the same run and base: $teardown_cmd"
pass "the printed teardown command names the absolute script and the run's own base"

# An endpoint that carries userinfo would be written into the 0644 stanza config,
# which is the premise 0711 rests on. The generator must refuse it without
# printing it, and the value must reach no log the launcher prints, and must never
# be written into the 0644 stanza config that 0711 depends on.
#
# Three shapes carry a credential: with a scheme, with a `/` inside the password
# (which a userinfo-shaped pattern stops before), and with no scheme at all.
endpoint_case() {
  local id="$1" value="$2" shape="$3" dir log leaked
  stub_fixture "$id"
  stub_render "$id" || {
    cat "$WORK/stub-$id/render.log" >&2
    fail "the endpoint run '$id' could not be rendered"
  }
  dir="$WORK/stub-$id/ibex-w85-$id"
  sed -i "s|^IBEX_OBJECTSTORE_ENDPOINT=.*|IBEX_OBJECTSTORE_ENDPOINT=$value|" "$dir/.env"
  if stub_render "$id"; then
    fail "an endpoint carrying a credential was accepted into the pgBackRest config ($id)"
  fi
  log="$WORK/stub-$id/render.log"
  grep -q 'secret generation failed' "$log" ||
    { cat "$log" >&2; fail "the endpoint refusal did not fail the run ($id)"; }
  grep -q 'IBEX_OBJECTSTORE_ENDPOINT' "$dir/generate.log" ||
    fail "the refusal did not name the variable ($id)"
  for leaked in sentinel-user sentinel-pass; do
    if grep -q -- "$leaked" "$log"; then
      cat "$log" >&2
      fail "the launcher printed the credential-bearing endpoint ($id, $leaked)"
    fi
    if grep -q -- "$leaked" "$dir/generate.log" 2>/dev/null; then
      fail "the generator wrote the credential-bearing endpoint into its log ($id, $leaked)"
    fi
    if grep -q -- "$leaked" "$dir/pgbackrest/pgbackrest.conf" 2>/dev/null; then
      fail "the credential-bearing endpoint reached the world-readable stanza config ($id, $leaked)"
    fi
  done
  pass "an object-store endpoint $shape is refused without being printed"
}

endpoint_case endpoint01 's3://sentinel-user:sentinel-pass@objectstore:9000' "with credentials in its userinfo"
endpoint_case endpoint02 's3://sentinel-user:pa/ss@objectstore:9000' "whose password contains a slash"
endpoint_case endpoint03 'sentinel-user:sentinel-pass@objectstore:9000' "with credentials and no scheme"

# --- 3d. provider selection is a capability proof, not a banner ------------
#
# `podman compose version` answers even when the front-end delegates to
# standalone podman-compose, which then rejects `config --format json`. These
# cases install fake providers on PATH and leave IBEX_W85_COMPOSE_CLI unset, so
# selection runs for real; no engine, daemon or container is involved.

PROVIDERS="$WORK/providers"
mkdir -p "$PROVIDERS"
cat >"$PROVIDERS/fake-podman" <<'STUB'
#!/usr/bin/env bash
printf 'podman %s\n' "$*" >>"${FAKE_LOG:-/dev/null}"
[[ "${1:-}" == compose ]] || exit 1
shift
# Global options take values, so the subcommand is the first remaining word.
args=("$@")
sub=""
i=0
while ((i < ${#args[@]})); do
  case "${args[i]}" in
    -p|--project-name|-f|--file|--env-file|--profile|--project-directory) i=$((i + 2)) ;;
    --*=*|-*) i=$((i + 1)) ;;
    *)
      sub="${args[i]}"
      break
      ;;
  esac
done
case "$sub" in
  version)
    if [[ "${FAKE_VERSION_SLEEP:-0}" == "1" ]]; then sleep 30; fi
    printf '%s\n' "${FAKE_VERSION_TEXT:-compose version 9.9.9}"
    exit "${FAKE_VERSION_RC:-0}"
    ;;
  up|down) exit 0 ;;
  config)
    if [[ "${FAKE_CONFIG:-ok}" == "sleep" ]]; then sleep 30; exit 0; fi
    if [[ "${FAKE_CONFIG:-ok}" == "ok" ]]; then
      printf '{"services":{}}\n'
      exit 0
    fi
    printf 'fake podman: unrecognized arguments: --format\n' >&2
    exit 2
    ;;
esac
exit 1
STUB
cat >"$PROVIDERS/fake-docker" <<'STUB'
#!/usr/bin/env bash
printf 'docker %s\n' "$*" >>"${FAKE_LOG:-/dev/null}"
case "${1:-}" in
  info)
    if [[ "${FAKE_DOCKER_INFO_SLEEP:-0}" == "1" ]]; then sleep 30; fi
    exit "${FAKE_DOCKER_INFO_RC:-1}" ;;
  compose)
    shift
    case "${1:-}" in
      version) exit "${FAKE_DOCKER_VERSION_RC:-1}" ;;
      up|down) exit 0 ;;
      config)
        if [[ "${FAKE_DOCKER_CONFIG:-ok}" == "ok" ]]; then
          printf '{"services":{}}\n'
          exit 0
        fi
        printf 'fake docker: unrecognized arguments: --format\n' >&2
        exit 2
        ;;
    esac
    ;;
esac
exit 1
STUB
chmod 0755 "$PROVIDERS/fake-podman" "$PROVIDERS/fake-docker"

# provider_stubs installs one case's fake front-ends on their own PATH dir, with
# a private run base beside it, so a case cannot reach another's stubs or state.
provider_stubs() {
  local name="$1"
  mkdir -p "$PROVIDERS/$name" "$PROVIDERS/base-$name"
  cp "$PROVIDERS/fake-podman" "$PROVIDERS/$name/podman"
  cp "$PROVIDERS/fake-docker" "$PROVIDERS/$name/docker"
  chmod 0755 "$PROVIDERS/$name/podman" "$PROVIDERS/$name/docker"
}

# provider_run runs the launcher with one case's stubs ahead of the real tools.
# The fake providers shadow any installed docker/podman, so the engine a case
# names is the only one selection can reach.
provider_run() {
  local name="$1" runtime="$2"
  shift 2
  env -u IBEX_W85_COMPOSE_CLI PATH="$PROVIDERS/$name:/usr/bin:/bin" \
    IBEX_RUNTIME="$runtime" IBEX_W85_RUN_BASE="$PROVIDERS/base-$name" \
    W85_PORT_DIR="$PROVIDERS/ports-$name" \
    "$@" bash "$LAUNCHER" --render-only --run-id "prov$name" \
    --edge-port "$(free_port)" >"$PROVIDERS/$name.out" 2>&1
}

# A refusal that happens after the layout exists has already created a directory
# the run owns and claimed a port; the capability proof is meant to run before
# any of that. Asserted for both refusal paths, not just inferred from the code.
assert_refused_before_layout() {
  local name="$1" out="$2"
  [[ -z "$(ls -A "$PROVIDERS/base-$name")" ]] ||
    fail "the provider refusal created a run directory ($name)"
  [[ ! -e "$PROVIDERS/ports-$name" ]] ||
    fail "the provider refusal created a port registry ($name)"
  if grep -qF 'removed the failed run directory' "$out"; then
    cat "$out" >&2
    fail "the provider refusal ran after the layout existed ($name)"
  fi
}

# (a) A standalone podman-compose front-end answers `version` with its own
# banner and implements up/down, but its parser rejects `config --format json`.
# Auto mode must refuse it with the capability and the override, not with a
# parse error raised after the run directory exists.
provider_stubs standalone
standalone_rc=0
provider_run standalone auto \
  FAKE_LOG="$PROVIDERS/standalone.log" FAKE_CONFIG=fail \
  FAKE_VERSION_TEXT='podman-compose version 1.6.0' || standalone_rc=$?
[[ "$standalone_rc" != 0 ]] || fail "a standalone podman-compose front-end was accepted"
grep -qF "'config --format json'" "$PROVIDERS/standalone.out" ||
  { cat "$PROVIDERS/standalone.out" >&2; fail "the refusal did not name the missing JSON render"; }
grep -qF 'set IBEX_W85_COMPOSE_CLI to a working front-end' "$PROVIDERS/standalone.out" ||
  fail "the refusal did not name the override as the escape hatch"
grep -qF 'podman compose --env-file /dev/null -p ibex-w85-probe -f - config --format json' \
  "$PROVIDERS/standalone.log" ||
  fail "the provider was not probed for a JSON render"
assert_refused_before_layout standalone "$PROVIDERS/standalone.out"
pass "a standalone podman-compose provider is refused by capability, not by its banner"

# (b) The same refusal under explicit IBEX_RUNTIME=podman: version and both
# lifecycle probes answer, and only the JSON render is missing.
provider_stubs noconfig
noconfig_rc=0
provider_run noconfig podman \
  FAKE_LOG="$PROVIDERS/noconfig.log" FAKE_CONFIG=fail || noconfig_rc=$?
[[ "$noconfig_rc" != 0 ]] ||
  fail "a provider that cannot render JSON was accepted under IBEX_RUNTIME=podman"
grep -qF "'config --format json'" "$PROVIDERS/noconfig.out" ||
  { cat "$PROVIDERS/noconfig.out" >&2; fail "the explicit-podman refusal did not name the missing render"; }
grep -qF 'podman compose up --help' "$PROVIDERS/noconfig.log" ||
  fail "the 'up' capability was not probed"
grep -qF 'podman compose down --help' "$PROVIDERS/noconfig.log" ||
  fail "the 'down' capability was not probed"
assert_refused_before_layout noconfig "$PROVIDERS/noconfig.out"
pass "a podman provider with version and up/down but no JSON render is refused"

# (c1) Auto mode falls back to podman when the docker daemon is unreachable,
# and the run proceeds past selection only through the podman front-end. The
# stub's JSON is not a real render, so the run fails at the render check; the
# call log is what proves selection. The probe runs from a directory whose .env
# is malformed: it must not read the caller's .env, or an unrelated file would
# be reported as a provider limitation.
provider_stubs autofallback
mkdir -p "$WORK/bad-env"
printf 'this is not a valid env line\n' >"$WORK/bad-env/.env"
auto_rc=0
(
  cd "$WORK/bad-env"
  provider_run autofallback auto \
    FAKE_LOG="$PROVIDERS/autofallback.log" FAKE_CONFIG=ok \
    FAKE_DOCKER_VERSION_RC=0 FAKE_DOCKER_INFO_RC=1
) || auto_rc=$?
grep -qF 'docker info' "$PROVIDERS/autofallback.log" ||
  fail "auto mode did not probe the docker daemon before falling back"
grep -qF 'podman compose -p ' "$PROVIDERS/autofallback.log" ||
  { cat "$PROVIDERS/autofallback.out" >&2; fail "auto mode did not fall back to a working podman front-end"; }
if grep -qF 'docker compose -p ' "$PROVIDERS/autofallback.log"; then
  fail "auto mode drove the docker front-end whose daemon was unreachable"
fi
[[ "$auto_rc" != 0 ]] || fail "a stub render was reported as a passing run"
if grep -qF 'does not support' "$PROVIDERS/autofallback.out"; then
  cat "$PROVIDERS/autofallback.out" >&2
  fail "auto mode refused a capable podman provider at the capability gate"
fi
pass "auto mode falls back to a working podman provider when docker is unreachable"

# (c2) Neither front-end works: docker's plugin/daemon is missing and podman
# compose does not answer `version`. Selection must refuse, not invent one.
provider_stubs nonework
none_rc=0
provider_run nonework auto \
  FAKE_LOG="$PROVIDERS/nonework.log" FAKE_VERSION_RC=1 || none_rc=$?
[[ "$none_rc" != 0 ]] || fail "selection succeeded with no working front-end"
grep -qF 'no supported Compose front-end found' "$PROVIDERS/nonework.out" ||
  { cat "$PROVIDERS/nonework.out" >&2; fail "the refusal did not name the missing front-end"; }
pass "auto mode refuses when neither docker nor podman provides a usable front-end"

# (d) A provider that blocks on the render probe is bounded: the probe times out
# and the launcher refuses, instead of hanging with no diagnostic. The harness's
# own 20s bound is the alarm: rc 124 means the launcher never returned.
provider_stubs hang
hang_rc=0
timeout 20 env -u IBEX_W85_COMPOSE_CLI PATH="$PROVIDERS/hang:/usr/bin:/bin" \
  IBEX_RUNTIME=podman IBEX_W85_RUN_BASE="$PROVIDERS/base-hang" \
  W85_PORT_DIR="$PROVIDERS/ports-hang" \
  FAKE_LOG="$PROVIDERS/hang.log" FAKE_CONFIG=sleep \
  bash "$LAUNCHER" --render-only --run-id "provhang" --edge-port "$(free_port)" \
  >"$PROVIDERS/hang.out" 2>&1 || hang_rc=$?
[[ "$hang_rc" != 0 ]] || fail "a provider that hangs on the render probe was accepted"
[[ "$hang_rc" != 124 ]] || fail "the launcher hung on the provider probe instead of timing it out"
grep -qF "'config --format json'" "$PROVIDERS/hang.out" ||
  { cat "$PROVIDERS/hang.out" >&2; fail "the timed-out probe was not reported as the missing render"; }
assert_refused_before_layout hang "$PROVIDERS/hang.out"
pass "a provider that hangs on the render probe is bounded and refused"

# (g) The docker front-end gets the same proof: one that answers version/info
# but rejects the JSON render must be refused by capability, before the layout.
provider_stubs dockerprobe
docker_rc=0
provider_run dockerprobe docker \
  FAKE_LOG="$PROVIDERS/dockerprobe.log" \
  FAKE_DOCKER_VERSION_RC=0 FAKE_DOCKER_INFO_RC=0 FAKE_DOCKER_CONFIG=fail || docker_rc=$?
[[ "$docker_rc" != 0 ]] ||
  fail "a docker front-end that cannot render JSON was accepted under IBEX_RUNTIME=docker"
grep -qF "'config --format json'" "$PROVIDERS/dockerprobe.out" ||
  { cat "$PROVIDERS/dockerprobe.out" >&2; fail "the docker refusal did not name the missing JSON render"; }
grep -qF 'docker compose --env-file /dev/null -p ibex-w85-probe -f - config --format json' \
  "$PROVIDERS/dockerprobe.log" ||
  fail "the docker front-end was not probed for a JSON render"
assert_refused_before_layout dockerprobe "$PROVIDERS/dockerprobe.out"
pass "a docker front-end that answers version but not the JSON render is refused"

# (h) A capable provider selected explicitly must pass the gate and proceed to the
# real render path. The stub's JSON is not a real render, so the run stops at the
# checker; the proof is that no capability refusal fired and a render was called.
provider_stubs capable
capable_rc=0
provider_run capable podman \
  FAKE_LOG="$PROVIDERS/capable.log" FAKE_CONFIG=ok || capable_rc=$?
[[ "$capable_rc" != 0 ]] || fail "a stub render was reported as a passing run"
if grep -qF 'does not support' "$PROVIDERS/capable.out"; then
  cat "$PROVIDERS/capable.out" >&2
  fail "a capable provider was refused by the capability gate"
fi
grep -qF 'podman compose --env-file /dev/null -p ibex-w85-probe -f - config --format json' \
  "$PROVIDERS/capable.log" ||
  fail "the capable provider was not probed"
grep -qF 'podman compose -p ' "$PROVIDERS/capable.log" ||
  { cat "$PROVIDERS/capable.log" >&2; fail "selection did not proceed to a render call"; }
pass "an explicitly selected capable podman provider passes the gate and reaches the render"

# (i) A front-end that hangs on `version` is bounded and refused with a hang
# diagnostic, not left to block the launcher.
provider_stubs hangversion
hv_rc=0
timeout 20 env -u IBEX_W85_COMPOSE_CLI PATH="$PROVIDERS/hangversion:/usr/bin:/bin" \
  IBEX_RUNTIME=podman IBEX_W85_RUN_BASE="$PROVIDERS/base-hangversion" \
  W85_PORT_DIR="$PROVIDERS/ports-hangversion" \
  FAKE_LOG="$PROVIDERS/hangversion.log" FAKE_VERSION_SLEEP=1 \
  bash "$LAUNCHER" --render-only --run-id "provhangv" --edge-port "$(free_port)" \
  >"$PROVIDERS/hangversion.out" 2>&1 || hv_rc=$?
[[ "$hv_rc" != 0 ]] || fail "a front-end that hangs on version was accepted"
[[ "$hv_rc" != 124 ]] || fail "the launcher hung on compose version instead of timing it out"
grep -qF 'did not answer within 5s' "$PROVIDERS/hangversion.out" ||
  { cat "$PROVIDERS/hangversion.out" >&2; fail "the hanging version probe was not reported as a timeout"; }
assert_refused_before_layout hangversion "$PROVIDERS/hangversion.out"
pass "a front-end that hangs on compose version is bounded and refused"

# (j) A hung `docker info` is bounded and auto mode falls through to podman,
# rather than blocking on the docker daemon.
provider_stubs hanginfo
hi_rc=0
timeout 25 env -u IBEX_W85_COMPOSE_CLI PATH="$PROVIDERS/hanginfo:/usr/bin:/bin" \
  IBEX_RUNTIME=auto IBEX_W85_RUN_BASE="$PROVIDERS/base-hanginfo" \
  W85_PORT_DIR="$PROVIDERS/ports-hanginfo" \
  FAKE_LOG="$PROVIDERS/hanginfo.log" FAKE_CONFIG=ok \
  FAKE_DOCKER_VERSION_RC=0 FAKE_DOCKER_INFO_SLEEP=1 \
  bash "$LAUNCHER" --render-only --run-id "provhangi" --edge-port "$(free_port)" \
  >"$PROVIDERS/hanginfo.out" 2>&1 || hi_rc=$?
[[ "$hi_rc" != 124 ]] || fail "the launcher hung on docker info instead of timing it out"
grep -qF 'docker info' "$PROVIDERS/hanginfo.log" ||
  fail "the docker daemon probe was not attempted"
grep -qF 'podman compose -p ' "$PROVIDERS/hanginfo.log" ||
  { cat "$PROVIDERS/hanginfo.out" >&2; fail "auto mode did not fall through to podman after the bounded docker info"; }
pass "a hung docker info is bounded and auto mode falls through to podman"

# (k) A host without `timeout` must fail closed with the diagnostic visible to
# the operator. The probe call sites redirect stderr, so the check lives before
# them; this drives the real launcher on a PATH that has every needed tool
# except `timeout`.
nt_bin="$WORK/notimeout-bin"
mkdir -p "$nt_bin"
for tool in /usr/bin/* /bin/*; do
  [[ -e "$tool" ]] || continue
  name="$(basename -- "$tool")"
  [[ "$name" == "timeout" ]] && continue
  ln -sf -- "$tool" "$nt_bin/$name" 2>/dev/null || true
done
notimeout_rc=0
env -u IBEX_W85_EDGE_PORT PATH="$nt_bin" IBEX_W85_COMPOSE_CLI=/bin/true \
  IBEX_W85_RUN_BASE="$WORK/runs" /bin/bash "$LAUNCHER" --render-only \
  --run-id notimeout1 --edge-port "$(free_port)" \
  >"$WORK/notimeout.out" 2>&1 || notimeout_rc=$?
[[ "$notimeout_rc" != 0 ]] || fail "the launcher ran without the timeout utility"
grep -qF "the 'timeout' utility is required" "$WORK/notimeout.out" ||
  { cat "$WORK/notimeout.out" >&2; fail "the missing-timeout refusal was not visible"; }
pass "the launcher refuses to run when the timeout utility is unavailable"

# (e) A value outside the INI-safe class must be refused by the class check (not
# by the '@' check) and must not be echoed into any log or the stanza config.
stub_fixture endpoint04
stub_render endpoint04 || {
  cat "$WORK/stub-endpoint04/render.log" >&2
  fail "the unsafe-value run could not be rendered"
}
dir="$WORK/stub-endpoint04/ibex-w85-endpoint04"
sed -i 's|^IBEX_OBJECTSTORE_ENDPOINT=.*|IBEX_OBJECTSTORE_ENDPOINT=object store:9000|' "$dir/.env"
if stub_render endpoint04; then
  fail "an unsafe pgBackRest value was accepted"
fi
grep -q "refusing unsafe pgBackRest config value for 'endpoint'" "$WORK/stub-endpoint04/render.log" ||
  { cat "$WORK/stub-endpoint04/render.log" >&2; fail "the class refusal did not name the field"; }
if grep -qF 'object store' "$WORK/stub-endpoint04/render.log" "$dir/generate.log" 2>/dev/null; then
  fail "the unsafe value was printed"
fi
if grep -qF 'object store' "$dir/pgbackrest/pgbackrest.conf" 2>/dev/null; then
  fail "the unsafe value reached the world-readable stanza config"
fi
pass "a pgBackRest value outside the INI-safe class is refused without being printed"

# (f) The run base is the one directory the run inherits. A base another account
# can write to lets it rename the run directory and redirect generated secret
# material, so a 0777 non-sticky base must be refused before any layout exists.
shared="$WORK/shared-base"
mkdir -p "$shared"
chmod 0777 "$shared"
shared_rc=0
env -u IBEX_W85_COMPOSE_CLI IBEX_W85_RUN_BASE="$shared" \
  bash "$LAUNCHER" --render-only --run-id sharedbase1 --edge-port "$(free_port)" \
  >"$WORK/shared-base.out" 2>&1 || shared_rc=$?
[[ "$shared_rc" != 0 ]] || fail "a world-writable run base was accepted"
grep -qF 'writable by another account' "$WORK/shared-base.out" ||
  { cat "$WORK/shared-base.out" >&2; fail "the run-base refusal did not explain the privacy requirement"; }
[[ -z "$(ls -A "$shared")" ]] || fail "the refused run base was written to"
pass "a world-writable run base is refused before any layout exists"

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
# material remains instead of claiming it was removed. The freeze is a mode
# change, which root ignores, so the case proves nothing when run as root.
if ((EUID == 0)); then
  skip "cleanup-failure case is invalid as root"
else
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
  # The failure hint must not promise a removal the trap could not complete.
  grep -q 'unless that removal itself fails' "$WORK/freeze.out" ||
    { cat "$WORK/freeze.out" >&2; fail "the failure hint did not qualify the removal it could not complete"; }
  if grep -q 'removed the failed run directory' "$WORK/freeze.out"; then
    cat "$WORK/freeze.out" >&2
    fail "a failed removal was reported as a successful removal"
  fi
  [[ -d "$freeze_dir" ]] || fail "the failure message and the run directory disagree"
  chmod 0700 "$freeze_dir"
  pass "a failed cleanup keeps the non-zero status and says the material remains"
fi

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
# A directory can also be the wreck of a creation interrupted between mkdir and
# the marker write, so the refusal names the exact removal that resolves it.
grep -q 'rm -rf' "$WORK/adoptnml.log" ||
  { cat "$WORK/adoptnml.log" >&2; fail "the unmarked directory refusal did not name the manual removal"; }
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
grep -q 'expected 0700' "$WORK/adoptmode.log" ||
  { cat "$WORK/adoptmode.log" >&2; fail "the non-private marked directory was not refused by name"; }
[[ "$(stat -c %a "$TEARDOWN_BASE/ibex-w85-adoptmode1")" == "755" ]] ||
  fail "the launcher tightened a directory it did not create"
[[ "$marker_before" == "$(sha256sum "$TEARDOWN_BASE/ibex-w85-adoptmode1/.w85-run" | cut -d' ' -f1)" ]] ||
  fail "the launcher rewrote the marker of a directory it did not create"
pass "a reused run directory is adopted only when it is private and marked for this run"

# The owner/mode proof precedes the marker read on the render path. This marker
# would fail the port parse if it were read, so a 'expected 0700' refusal proves
# the directory was judged before its contents were.
make_run ordermode1
chmod 0755 "$TEARDOWN_BASE/ibex-w85-ordermode1"
sed -i 's/^edge_port=.*/edge_port=08/' "$TEARDOWN_BASE/ibex-w85-ordermode1/.w85-run"
if env IBEX_W85_RUN_BASE="$TEARDOWN_BASE" IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
  bash "$LAUNCHER" --render-only --run-id ordermode1 >"$WORK/ordermode.log" 2>&1; then
  fail "a non-private run directory was read and adopted"
fi
grep -q 'expected 0700' "$WORK/ordermode.log" ||
  { cat "$WORK/ordermode.log" >&2; fail "the directory's owner/mode was not proved before its marker was read"; }
pass "an existing run directory is proved private before its marker or .env is read"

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
  if grep -q -- "$DOWN_TOKEN" "$WORK/teardown.log"; then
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

# The Caddyfile copy is part of what `down -v` obeys. A copy that was edited,
# removed, replaced by a link or left out of the overlay is refused, exactly as
# in the render mode: teardown never repairs the material it is about to obey.
caddy_teardown_cases=(
  "caddy-altered|not byte-identical"
  "caddy-missing|no Caddyfile copy"
  # The launcher's own path proof refuses a link before the render check runs;
  # the checker's link rule is proved against the fixture, without a base.
  "caddy-symlink|not a regular file"
  "caddy-repo-source|not the run's own copy"
)
caddy_index=0
for caddy_case in "${caddy_teardown_cases[@]}"; do
  caddy_index=$((caddy_index + 1))
  caddy_mutation="${caddy_case%%|*}"
  caddy_expected="${caddy_case#*|}"
  caddy_id="caddycase0$caddy_index"
  make_run "$caddy_id" "$caddy_mutation"
  teardown_refuses "a $caddy_mutation run" "$caddy_expected" \
    "$WORK/render.json" --teardown "$caddy_id"
  [[ -d "$TEARDOWN_BASE/ibex-w85-$caddy_id" ]] ||
    fail "a refused teardown still removed the $caddy_mutation run"
done
pass "teardown refuses a tampered Caddyfile copy instead of obeying it"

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

# A run that never generated its .env and recorded no start attempt cannot have
# started; teardown removes the directory without contacting the engine.
make_run noenv0001
rm -f "$TEARDOWN_BASE/ibex-w85-noenv0001/.env"
: >"$WORK/teardown.log"
STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$TEARDOWN_BASE" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown noenv0001 >"$WORK/noenv.log" 2>&1 ||
  { cat "$WORK/noenv.log" >&2; fail "a run without a .env could not be removed"; }
[[ ! -e "$TEARDOWN_BASE/ibex-w85-noenv0001" ]] || fail "the .env-less run was left behind"
if grep -q -- "$DOWN_TOKEN" "$WORK/teardown.log"; then
  fail "teardown contacted the engine for a run that never started"
fi
grep -q 'no start was recorded' "$WORK/noenv.log" ||
  { cat "$WORK/noenv.log" >&2; fail "the never-started run was not reported as never started"; }
pass "a run with no .env and no start record is removed as never started"

# The durable start-attempt marker is what separates "never started" from "may
# have started". Without .env this script can no longer render the project it
# would have to remove, so teardown refuses: the directory and the claim stay,
# and the refusal names the exact manual removal.
make_run stopattm1
rm -f "$TEARDOWN_BASE/ibex-w85-stopattm1/.env"
printf 'run_id=stopattm1\nedge_port=18443\n' >"$TEARDOWN_BASE/ibex-w85-stopattm1/.w85-start-attempt"
chmod 0600 "$TEARDOWN_BASE/ibex-w85-stopattm1/.w85-start-attempt"
install -d -m 0700 "$W85_PORT_DIR"
printf 'run_id=stopattm1\nrun_base=%s\n' "$TEARDOWN_BASE" >"$W85_PORT_DIR/port-18443.lock"
: >"$WORK/teardown.log"
if env STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$TEARDOWN_BASE" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown stopattm1 >"$WORK/stopattm.log" 2>&1; then
  fail "a run that recorded a start attempt was torn down without its .env"
fi
grep -q -- '.w85-start-attempt' "$WORK/stopattm.log" ||
  { cat "$WORK/stopattm.log" >&2; fail "the attempt-marker refusal did not name the marker"; }
grep -q 'rm -rf' "$WORK/stopattm.log" ||
  { cat "$WORK/stopattm.log" >&2; fail "the refusal did not name the manual removal"; }
# The recovery must list every resource kind by label and need no Compose file:
# `ps` without `-a` hides stopped containers, and volumes outlive `rm -rf`.
for needle in 'ps -a --filter label=com.docker.compose.project=' \
  'volume ls --filter label=com.docker.compose.project=' \
  'network ls --filter label=com.docker.compose.project='; do
  grep -qF -- "$needle" "$WORK/stopattm.log" ||
    { cat "$WORK/stopattm.log" >&2; fail "the recovery message omits '$needle'"; }
done
[[ -d "$TEARDOWN_BASE/ibex-w85-stopattm1" ]] ||
  fail "a run that may have started was removed anyway"
[[ -f "$W85_PORT_DIR/port-18443.lock" ]] ||
  fail "a refused teardown released the claim the run may still need"
if grep -q -- "$DOWN_TOKEN" "$WORK/teardown.log"; then
  fail "a teardown with no .env reached the engine"
fi
rm -f "$W85_PORT_DIR/port-18443.lock"
pass "a run that recorded a start attempt is preserved, with its claim, until removed by hand"

# The recovery commands must reach the daemon the run recorded, so the wrapper
# and the engine's global options are kept and only the trailing `compose` word is
# dropped. A command that fell back to the default connection could print an empty
# list and send the operator to remove the directory while resources remain.
# The refusal now sanitises the engine command before printing it, so the
# extracted snippet must carry the sanitiser too.
refuse_src="$(sed -n '/^sanitise_diagnostic()/,/^}/p' "$LAUNCHER")"$'\n'"$(sed -n '/^refuse_unproven_teardown()/,/^}/p' "$LAUNCHER")"
[[ -n "$refuse_src" ]] || fail "the launcher has no unproven-teardown refusal"
recovery_for() {
  PROJECT=ibex-w85-probe-abc RUN_ROOT=/nonexistent ATTEMPT_NAME=.w85-start-attempt \
    bash -c "$refuse_src"$'\n''COMPOSE_CLI=("$@")'$'\n''refuse_unproven_teardown' _ "$@" 2>&1 || true
}
for spec in 'docker|--context|test|compose' 'podman|--remote|compose' \
  'sudo|-n|podman|compose' 'docker|compose|--ansi|never'; do
  IFS='|' read -r -a cli <<<"$spec"
  out="$(recovery_for "${cli[@]}")"
  # The engine invocation is everything before the first `compose` word, so a
  # Compose option after it is dropped with the subcommand.
  exp=()
  for word in "${cli[@]}"; do
    [[ "$(basename -- "$word")" == "compose" ]] && break
    exp+=("$word")
  done
  prefix="${exp[*]}"
  [[ -n "$prefix" ]] || fail "the recovery fixture produced an empty engine prefix: $spec"
  grep -qF -- "$prefix ps -a --filter label=com.docker.compose.project=ibex-w85-probe-abc" <<<"$out" ||
    { printf '%s\n' "$out" >&2; fail "the recovery command dropped the engine connection: $spec"; }
  if grep -qF -- 'compose ps' <<<"$out"; then
    printf '%s\n' "$out" >&2
    fail "the recovery command kept the compose subcommand: $spec"
  fi
done
pass "the recovery commands keep the engine prefix and its global options"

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
if grep -q -- "$DOWN_TOKEN" "$WORK/teardown.log"; then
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
if grep -q -- "$DOWN_TOKEN" "$WORK/teardown.log"; then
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

# mkdir and chmod both follow a symbolic link, so a lock (or registry) directory
# that merely *resolves* to a directory is not one this invocation created. The
# target is deliberately not private: a launcher that tightened it through the
# link would leave 0700 behind, so asserting 755 is a real assertion.
mkdir -p "$WORK/lock-target"
chmod 0755 "$WORK/lock-target"
ln -s "$WORK/lock-target" "$WORK/lock-link"
if env W85_LOCK_DIR="$WORK/lock-link" IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85locklnk1 --edge-port "$(free_port)" \
  >"$WORK/locklink.log" 2>&1; then
  fail "a symlinked lock directory was accepted"
fi
grep -q 'not a private directory' "$WORK/locklink.log" ||
  { cat "$WORK/locklink.log" >&2; fail "the symlinked lock directory was not refused by name"; }
[[ "$(stat -c %a "$WORK/lock-target")" == "755" ]] ||
  fail "the launcher changed the mode of the target of a symlinked lock directory"
pass "a lock directory reached through a symlink is refused, not followed"

# A filesystem that accepts flock and ignores it would let two launchers act on
# one run at the same time. The launcher proves exclusion with a second
# descriptor, so a flock that always succeeds is refused rather than trusted.
mkdir -p "$WORK/noop-bin"
cat >"$WORK/noop-bin/flock" <<'STUB'
#!/usr/bin/env bash
exit 0
STUB
chmod 0755 "$WORK/noop-bin/flock"
if env PATH="$WORK/noop-bin:$PATH" IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85noopflk1 --edge-port "$(free_port)" \
  >"$WORK/noopflock.log" 2>&1; then
  fail "a flock that does not exclude was accepted"
fi
grep -q 'did not exclude a second process' "$WORK/noopflock.log" ||
  { cat "$WORK/noopflock.log" >&2; fail "a non-excluding flock was not refused by name"; }
pass "a filesystem that accepts flock but does not enforce it is refused"

# The lock and the port registry must resolve to one path per user, whatever
# session runs the launcher. A cron job or `su` session has no XDG_RUNTIME_DIR and
# may have a different HOME, so a path derived from either would let an `--up` and
# a `--teardown` for one run take two different locks and act at the same time.
# The resolver reads the account's home from the password database instead.
coord_src="$(sed -n '/^stable_home()/,/^}/p;/^component_is_private()/,/^}/p;/^ancestor_is_safe()/,/^}/p;/^ancestors_are_safe()/,/^}/p;/^coord_path_proof()/,/^}/p;/^coord_root()/,/^}/p' "$LAUNCHER")"
[[ -n "$coord_src" ]] || fail "the launcher has no coordination-path resolver"
coord_probe="$(printf '%s\ncoord_root\n' "$coord_src")"

# The comparison needs an account home the resolver itself accepts. When the host
# has none (a bare uid, or a home that is linked or writable by another account)
# the property cannot be observed here, so the case skips and names the failed
# precondition instead of letting `coord_root` abort the suite under `set -e`.
coord_home=""
if command -v getent >/dev/null 2>&1; then
  coord_home="$(getent passwd "$EUID" 2>/dev/null | cut -d: -f6)" || coord_home=""
fi
if [[ -z "$coord_home" ]]; then
  skip "no password-database home for this uid; the coordination path cannot be proved environment-independent"
elif ! bash -c "$coord_src"$'\n'"component_is_private '$coord_home'"; then
  skip "the account home is not a private directory; the coordination path cannot be proved here"
else
  coord_a="$(env -u XDG_RUNTIME_DIR HOME=/nonexistent bash -c "$coord_probe")" ||
    fail "the coordination path could not be resolved for a home that passed its own predicate"
  coord_b="$(env -u XDG_RUNTIME_DIR -u HOME bash -c "$coord_probe")" ||
    fail "the coordination path could not be resolved with HOME unset"
  coord_c="$(env XDG_RUNTIME_DIR="$WORK/xdg-runtime" HOME=/nonexistent bash -c "$coord_probe")" ||
    fail "the coordination path could not be resolved with XDG_RUNTIME_DIR set"
  [[ "$coord_a" == "$coord_b" ]] ||
    fail "the coordination path depends on HOME ($coord_a vs $coord_b)"
  [[ "$coord_a" == "$coord_c" ]] ||
    fail "the coordination path depends on XDG_RUNTIME_DIR ($coord_a vs $coord_c)"
  [[ "$coord_a" == */.local/state/ibex-w85 ]] ||
    fail "the coordination path is not the per-user state directory: $coord_a"
  pass "the lock and registry root ignores HOME and XDG_RUNTIME_DIR"

# A relative home is refused rather than resolved against the caller's directory:
# resolving it would make the coordination root depend on where the command was
# started, which is the per-session split this root exists to remove.
if bash -c "$coord_src"$'\n''stable_home() { printf relative/home; }; coord_root' 2>/dev/null; then
  fail "a relative home was accepted"
fi
pass "a relative home is refused, not resolved against the working directory"
fi

# Every component of the chain is proved, not only the home: a directory another
# account can write to could be renamed, taking the lock file with it.
mkdir -p "$WORK/home-private" "$WORK/home-group" "$WORK/home-world"
chmod 0700 "$WORK/home-private"
chmod 0770 "$WORK/home-group"
chmod 0777 "$WORK/home-world"
ln -s "$WORK/home-private" "$WORK/home-link"
component_src="$(sed -n '/^component_is_private()/,/^}/p' "$LAUNCHER")"
[[ -n "$component_src" ]] || fail "the launcher has no component privacy predicate"
if ! bash -c "$component_src"$'\n'"component_is_private '$WORK/home-private'"; then
  fail "a private directory was refused"
fi
if bash -c "$component_src"$'\n'"component_is_private '$WORK/home-group'"; then
  fail "a group-writable directory was accepted"
fi
if bash -c "$component_src"$'\n'"component_is_private '$WORK/home-world'"; then
  fail "a world-writable directory was accepted"
fi
if bash -c "$component_src"$'\n'"component_is_private '$WORK/home-link'"; then
  fail "a symlinked directory was accepted"
fi
if bash -c "$component_src"$'\n'"component_is_private relative/path"; then
  fail "a relative path was accepted"
fi
pass "the coordination chain refuses a group/world-writable, linked or relative component"

# The chain is proved BEFORE anything is created: mkdir -p follows a link, so a
# linked `.local` would otherwise have `state/ibex-w85` created inside its target
# and only be refused afterwards.
make_src="$(sed -n '/^private_dir_ok()/,/^}/p;/^component_is_private()/,/^}/p;/^ancestor_is_safe()/,/^}/p;/^ancestors_are_safe()/,/^}/p;/^coord_path_proof()/,/^}/p;/^make_coord_root()/,/^}/p' "$LAUNCHER")"
[[ -n "$make_src" ]] || fail "the launcher has no coordination-root creator"

mkdir -p "$WORK/fake-home" "$WORK/link-target"
chmod 0700 "$WORK/fake-home"
chmod 0700 "$WORK/link-target"
ln -s "$WORK/link-target" "$WORK/fake-home/.local"
if bash -c "$make_src"$'\n'"make_coord_root '$WORK/fake-home/.local/state/ibex-w85'"; then
  fail "a coordination root below a linked .local was accepted"
fi
[[ -z "$(find "$WORK/link-target" -mindepth 1 -print -quit)" ]] ||
  fail "the launcher created directories inside a symlink target"
pass "a linked ancestor is refused before anything is created"

rm -f "$WORK/fake-home/.local"
mkdir -p "$WORK/fake-home/.local"
chmod 0775 "$WORK/fake-home/.local"
if bash -c "$make_src"$'\n'"make_coord_root '$WORK/fake-home/.local/state/ibex-w85'"; then
  fail "a coordination root below a group-writable .local was accepted"
fi
[[ ! -e "$WORK/fake-home/.local/state" ]] ||
  fail "the launcher created state below an ancestor another account can write"
pass "a group-writable ancestor is refused before anything is created"

# Renaming a directory needs write on its *parent*, so an ancestor above the home
# matters as much as the home itself.
mkdir -p "$WORK/bad-parent/inner-home"
chmod 0775 "$WORK/bad-parent"
chmod 0700 "$WORK/bad-parent/inner-home"
if bash -c "$make_src"$'\n'"make_coord_root '$WORK/bad-parent/inner-home/.local/state/ibex-w85'"; then
  fail "a home below a group-writable ancestor was accepted"
fi
[[ ! -e "$WORK/bad-parent/inner-home/.local" ]] ||
  fail "the launcher created state below an ancestor another account can write"
pass "an ancestor another account can write is refused"

# The walk stops at the first missing component, so it is only sound because it
# runs again after creation: a component that appears in between is proved, not
# assumed. This runs the walk twice around a component that appears as a link.
proof_src="$(sed -n '/^component_is_private()/,/^}/p;/^ancestor_is_safe()/,/^}/p;/^ancestors_are_safe()/,/^}/p;/^coord_path_proof()/,/^}/p' "$LAUNCHER")"
[[ -n "$proof_src" ]] || fail "the launcher has no coordination-path proof"
mkdir -p "$WORK/walk-home"
chmod 0700 "$WORK/walk-home"
bash -c "$proof_src"$'\n'"coord_path_proof '$WORK/walk-home' '$WORK/walk-home/.local/state/ibex-w85'" ||
  fail "the walk refused a chain whose components do not exist yet"
mkdir -p "$WORK/walk-home/.local"
chmod 0755 "$WORK/walk-home/.local"
ln -s "$WORK/link-target" "$WORK/walk-home/.local/state"
if bash -c "$proof_src"$'\n'"coord_path_proof '$WORK/walk-home' '$WORK/walk-home/.local/state/ibex-w85'"; then
  fail "the second walk accepted a component that appeared as a link"
fi
pass "the walk refuses a component that appears between proofs"

# A directory owned by another unprivileged account can be renamed by that
# account whatever its mode, even with the sticky bit: the owner check is what
# closes that, and a fake `stat` lets it be proved without a second account.
mkdir -p "$WORK/owner-bin" "$WORK/foreign-dir"
chmod 0755 "$WORK/foreign-dir"
cat >"$WORK/owner-bin/stat" <<'STUB'
#!/usr/bin/env bash
case "$*" in
  *%u*) printf '4242\n' ;;
  *%a*) printf '755\n' ;;
  *) exec "$(command -p -v stat)" "$@" ;;
esac
STUB
chmod 0755 "$WORK/owner-bin/stat"
if env PATH="$WORK/owner-bin:$PATH" bash -c "$proof_src"$'\n'"ancestor_is_safe '$WORK/foreign-dir'"; then
  fail "an ancestor owned by another account was accepted"
fi
pass "an ancestor owned by another account is refused"

# A component that is a symlink is refused wherever it sits in the chain, and the
# refusal happens before anything is created inside the target.
chmod 0755 "$WORK/fake-home/.local"
mkdir -p "$WORK/state-target"
chmod 0700 "$WORK/state-target"
mkdir -p "$WORK/fake-home/.local/state"
chmod 0755 "$WORK/fake-home/.local/state"
mv "$WORK/fake-home/.local/state" "$WORK/fake-home/.local/state-moved"
ln -s "$WORK/state-target" "$WORK/fake-home/.local/state"
if bash -c "$make_src"$'\n'"make_coord_root '$WORK/fake-home/.local/state/ibex-w85'"; then
  fail "a replaced coordination ancestor was accepted"
fi
[[ -z "$(find "$WORK/state-target" -mindepth 1 -print -quit)" ]] ||
  fail "the launcher created directories inside a replaced ancestor"
rm -f "$WORK/fake-home/.local/state"
mv "$WORK/fake-home/.local/state-moved" "$WORK/fake-home/.local/state"
pass "a replaced ancestor is refused, not followed"

bash -c "$make_src"$'\n'"make_coord_root '$WORK/fake-home/.local/state/ibex-w85'" ||
  fail "a coordination root under a proved chain could not be created"
[[ "$(stat -c %a "$WORK/fake-home/.local/state/ibex-w85")" == "700" ]] ||
  fail "the coordination root was not created private"
pass "the coordination root is created private under a proved chain"

# A leaf that is itself a link is refused by the proof, and the target keeps both
# its mode and its content. The root carries the exact suffix the resolver
# produces, so the suffix guard cannot decide the case.
mkdir -p "$WORK/leaf-home/.local/state" "$WORK/link-target2"
chmod 0700 "$WORK/leaf-home"
# Pinned explicitly: the ambient umask may make `mkdir -p` group-writable, and
# then the walk would refuse the fixture for the wrong reason.
chmod 0755 "$WORK/leaf-home/.local" "$WORK/leaf-home/.local/state"
chmod 0755 "$WORK/link-target2"
printf 'sentinel\n' >"$WORK/link-target2/marker"
ln -s "$WORK/link-target2" "$WORK/leaf-home/.local/state/ibex-w85"
if bash -c "$make_src"$'\n'"make_coord_root '$WORK/leaf-home/.local/state/ibex-w85'"; then
  fail "a symlinked coordination root was accepted"
fi
[[ "$(stat -c %a "$WORK/link-target2")" == "755" ]] ||
  fail "the launcher changed the mode of the target of a symlinked coordination root"
[[ -f "$WORK/link-target2/marker" ]] ||
  fail "the launcher removed the content of the target of a symlinked coordination root"
pass "a symlinked coordination root is refused, and its target is untouched"

# The leaf is proved again after creation and before the mode change: a mkdir
# that leaves a symlink at the leaf is refused there, so chmod never follows it.
mkdir -p "$WORK/stub-bin" "$WORK/swap-home" "$WORK/swap-target"
chmod 0700 "$WORK/swap-home"
# The target is deliberately 0755: a chmod that followed the injected link would
# tighten it, so the assertion is a real one.
chmod 0755 "$WORK/swap-target"
cat >"$WORK/stub-bin/mkdir" <<'STUB'
#!/usr/bin/env bash
command -p mkdir "$@" || exit 1
last="${!#}"
rmdir "$last" 2>/dev/null || true
ln -s "${STUB_SWAP_TARGET:?}" "$last"
STUB
chmod 0755 "$WORK/stub-bin/mkdir"
if env PATH="$WORK/stub-bin:$PATH" STUB_SWAP_TARGET="$WORK/swap-target" \
  bash -c "$make_src"$'\n'"make_coord_root '$WORK/swap-home/.local/state/ibex-w85'" 2>/dev/null; then
  fail "a leaf replaced by a link after mkdir was accepted"
fi
[[ "$(stat -c %a "$WORK/swap-target")" == "755" ]] ||
  fail "the mode change followed a link created after mkdir"
pass "a leaf replaced by a link after mkdir is refused before the mode change"

# The post-creation walk is what catches a component swapped while the
# directories are being made. A chmod that repoints `.local` at a prepared tree
# leaves a path that `private_dir_ok` alone would accept, so only the second walk
# refuses it.
mkdir -p "$WORK/swap2-home" "$WORK/swap2-target/state/ibex-w85"
chmod 0700 "$WORK/swap2-home"
chmod 0700 "$WORK/swap2-target/state/ibex-w85"
# A stub directory of its own: the mkdir stub above would otherwise turn the leaf
# into a link and the `-L` check would decide the case instead of the second walk.
mkdir -p "$WORK/stub-bin2"
cat >"$WORK/stub-bin2/chmod" <<'STUB'
#!/usr/bin/env bash
home="${STUB_SWAP_HOME:?}"
rm -rf "${home:?}/.local" 2>/dev/null || true
ln -s "${STUB_SWAP_TARGET:?}" "$home/.local"
exec "$(command -p -v chmod)" "$@"
STUB
chmod 0755 "$WORK/stub-bin2/chmod"
if env PATH="$WORK/stub-bin2:$PATH" STUB_SWAP_HOME="$WORK/swap2-home" \
  STUB_SWAP_TARGET="$WORK/swap2-target" \
  bash -c "$make_src"$'\n'"make_coord_root '$WORK/swap2-home/.local/state/ibex-w85'" 2>/dev/null; then
  fail "a component swapped during creation was accepted"
fi
pass "a component swapped during creation is refused by the second walk"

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
# The start is durably recorded before Compose runs, so a later lost .env cannot
# make this run look like one that never started.
[[ "$(stat -c %a "$RUNS/ibex-w85-w85up000001/.w85-start-attempt")" == "600" ]] ||
  fail "the start-attempt record is not mode 0600"
grep -qx 'run_id=w85up000001' "$RUNS/ibex-w85-w85up000001/.w85-start-attempt" ||
  fail "the start-attempt record does not name the run"
grep -q '^start_attempted=20' "$RUNS/ibex-w85-w85up000001/.w85-start-attempt" ||
  fail "the start-attempt record does not record the attempt"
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
# The engine's own output goes to a private log, not to the terminal.
[[ -f "$RUNS/ibex-w85-w85up000001/start.log" ]] ||
  fail "a successful start wrote no start log"
[[ "$(stat -c %a "$RUNS/ibex-w85-w85up000001/start.log")" == "600" ]] ||
  fail "the start log is not mode 0600"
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

# A start that fails its own proof releases only a claim this invocation created.
# This run was rendered earlier, so the retry adopts the claim: a partial stack
# from an earlier attempt may hold the port, so the reservation survives the
# failed proof and only teardown releases it.
port_fail="$(free_port)"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85up000002 --edge-port "$port_fail" >"$WORK/upf-create.log" 2>&1 ||
  { cat "$WORK/upf-create.log" >&2; fail "the failed-start run could not be created"; }
fail_dir="$RUNS/ibex-w85-w85up000002"
cp "$fail_dir/compose.override.yml" "$WORK/upf-good.yml"
sed -i "s|^    name: \".*\"$|    name: \"$SHIPPED_NETWORK\"|" "$fail_dir/compose.override.yml"
: >"$WORK/teardown.log"
if STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --up w85up000002 >"$WORK/upf.log" 2>&1; then
  fail "a start with a shipped-network overlay succeeded"
fi
[[ -f "$W85_PORT_DIR/port-$port_fail.lock" ]] ||
  fail "a failed proof released a claim the start adopted"
if grep -qE -- ' up ' "$WORK/teardown.log"; then
  fail "a start that failed its proof still called up"
fi
# The attempt marker is written only on the path that reaches `compose up`.
[[ ! -e "$fail_dir/.w85-start-attempt" ]] ||
  fail "a start that failed its proof recorded a start attempt"

# A claim this invocation created is still released: the registry was cleared, so
# the retry's own claim is the only thing holding the port.
port_new="$(free_port)"
env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85up000003 --edge-port "$port_new" >"$WORK/upn-create.log" 2>&1 ||
  { cat "$WORK/upn-create.log" >&2; fail "the second failed-start run could not be created"; }
new_dir="$RUNS/ibex-w85-w85up000003"
rm -f "$W85_PORT_DIR/port-$port_new.lock"
sed -i "s|^    name: \".*\"$|    name: \"$SHIPPED_NETWORK\"|" "$new_dir/compose.override.yml"
: >"$WORK/teardown.log"
if STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --up w85up000003 >"$WORK/upn.log" 2>&1; then
  fail "a start with a shipped-network overlay succeeded without a prior claim"
fi
[[ ! -e "$W85_PORT_DIR/port-$port_new.lock" ]] ||
  fail "a failed proof left behind the claim this invocation created"

# The reservation the retry adopted is released by teardown once the overlay is
# fixed, not by any failed start. The stale render from the failed attempt is
# discarded, so the teardown's own proof runs against the repaired overlay.
cp "$WORK/upf-good.yml" "$fail_dir/compose.override.yml"
rm -f "$fail_dir/render-overlay.json"
: >"$WORK/teardown.log"
STUB_LOG="$WORK/teardown.log" IBEX_W85_RUN_BASE="$RUNS" \
  IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --teardown w85up000002 >"$WORK/upf-teardown.log" 2>&1 ||
  { cat "$WORK/upf-teardown.log" >&2; fail "the retained run could not be torn down"; }
[[ ! -e "$fail_dir" ]] || fail "teardown left the retained run behind"
[[ ! -e "$W85_PORT_DIR/port-$port_fail.lock" ]] ||
  fail "teardown did not release the claim a failed proof retained"
pass "a failed proof releases only a claim it created; an adopted claim survives until teardown"

# A failed `compose up` keeps its claim: a partial stack may hold the port and
# only teardown may release it. The engine's output is what `--wait` prints the
# failing services' logs from, and those quote interpolated values, so it must
# reach the 0600 log and never the terminal.
start_dsn='postgres://tenant:pa/ss@postgres:5432/ibex'
: >"$WORK/teardown.log"
if STUB_LOG="$WORK/teardown.log" STUB_UP_FAIL=1 STUB_UP_LOG="wait failed for $start_dsn" \
  IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --up w85up000001 >"$WORK/upfail.log" 2>&1; then
  fail "a failing compose up was reported as success"
fi
[[ -f "$W85_PORT_DIR/port-$port_up.lock" ]] ||
  fail "a failed compose up released the claim a partial stack may hold"
[[ -d "$RUNS/ibex-w85-w85up000001" ]] || fail "a failed compose up removed the run directory"
[[ "$(stat -c %a "$RUNS/ibex-w85-w85up000001/start.log")" == "600" ]] ||
  fail "the failing start log is not mode 0600"
grep -qF -- "$start_dsn" "$RUNS/ibex-w85-w85up000001/start.log" ||
  fail "the failing start log did not keep the engine's output"
if grep -qF -- 'pa/ss' "$WORK/upfail.log"; then
  cat "$WORK/upfail.log" >&2
  fail "the launcher printed the engine's credential-bearing output"
fi
grep -q 'start.log' "$WORK/upfail.log" ||
  { cat "$WORK/upfail.log" >&2; fail "the failed start did not name the log to read"; }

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

# A run directory that is a symbolic link is refused before anything is staged,
# and cleanup must not follow the link: a `.stage.*` file in the target belongs to
# whoever put it there. The glob that ran here before deleted it.
mkdir -p "$WORK/foreign-target"
chmod 0700 "$WORK/foreign-target"
printf 'sentinel\n' >"$WORK/foreign-target/.stage.keep"
ln -s "$WORK/foreign-target" "$RUNS/ibex-w85-w85stagelink"
if env IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id w85stagelink --edge-port "$(free_port)" \
  >"$WORK/stagelink.log" 2>&1; then
  fail "a symlinked run directory was accepted"
fi
[[ -f "$WORK/foreign-target/.stage.keep" ]] ||
  { cat "$WORK/stagelink.log" >&2; fail "cleanup deleted a .stage.* file in a directory it refused"; }
rm -f "$RUNS/ibex-w85-w85stagelink"
pass "cleanup removes only the stage files this invocation created"

# A failure message must not send the operator to a log the exit trap deletes. A
# run created here is removed when it cannot be proven, so its log goes with it
# and the sanitised tail is the diagnostic; an adopted run keeps its directory,
# so naming the log there is correct.
created_id=w85logcreat1
# STUB_REAL_COMPOSE is exported when a real front-end exists; emptying it keeps
# this failure deterministic instead of delegating to that front-end.
if env STUB_REAL_COMPOSE= IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id "$created_id" --edge-port "$(free_port)" \
  >"$WORK/logcreated.log" 2>&1; then
  fail "a render with no stub JSON was accepted"
fi
grep -q 'the shipped render failed' "$WORK/logcreated.log" ||
  { cat "$WORK/logcreated.log" >&2; fail "the render failure was not reported"; }
grep -q 'removed with the failed run directory' "$WORK/logcreated.log" ||
  { cat "$WORK/logcreated.log" >&2; fail "the failure did not say the log is removed with the run directory"; }
if grep -q 'render\.log' "$WORK/logcreated.log"; then
  cat "$WORK/logcreated.log" >&2
  fail "the failure named a log inside the directory it removed"
fi
[[ ! -e "$RUNS/ibex-w85-$created_id" ]] ||
  fail "the failed run directory was left behind"
pass "a failure for a run created here does not name a log it removes"

adopted_id=w85logadopt1
render_run "$adopted_id" "$WORK/logadopt-create.log" "$(free_port)" ||
  { cat "$WORK/logadopt-create.log" >&2; fail "the adopted run could not be created"; }
if env STUB_REAL_COMPOSE= IBEX_W85_RUN_BASE="$RUNS" IBEX_W85_COMPOSE_CLI="$WORK/render-compose" \
  bash "$LAUNCHER" --render-only --run-id "$adopted_id" >"$WORK/logadopted.log" 2>&1; then
  fail "a render with no stub JSON was accepted for an adopted run"
fi
grep -q 'the full log is at' "$WORK/logadopted.log" ||
  { cat "$WORK/logadopted.log" >&2; fail "an adopted run's failure did not name the log it keeps"; }
[[ -d "$RUNS/ibex-w85-$adopted_id" ]] ||
  fail "a failed re-render removed a directory it did not create"
pass "a failure for an adopted run still names the log it keeps"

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

# --- 9. diagnostics redaction ---------------------------------------------
#
# The end-to-end case above proves the generator no longer prints a
# credential-bearing value. This one proves the launcher's own redactor, which is
# the layer that protects the output if any future generator message carries a
# value again: URL userinfo, PATs, Basic and Bearer credentials, `name=value`
# credentials and long token-shaped runs are removed.

redactor_src="$(sed -n '/^sanitise_diagnostic()/,/^}/p' "$LAUNCHER")"
[[ -n "$redactor_src" ]] || fail "the launcher has no diagnostic redactor"
redacted="$(
  SANITISER="$redactor_src" bash -c '
    eval "$SANITISER"
    # The JWT is assembled from short pieces so no run of source text here is a
    # complete token: a scanner that reads the file matches the literal, while the
    # runtime argument is byte-identical to the one accepted before.
    jwt="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"".eyJzdWIiOiJ0ZW5hbnQifQ"".c2ln"
    sanitise_diagnostic "dsn postgres://tenant:pa/ss@postgres:5432/ibex pat ibex_pat_2a4f-9b1c_7d3e auth Authorization: Basic dXNlcjpwYXNzd29yZA== bearer Authorization: Bearer $jwt kv token=s3cr3tvalue secret IBEX_OBJECTSTORE_SECRET_KEY=abc123 var IBEX_RUNTIME_DB_PASSWORD path /tmp/w85-tenancy-profile.sh token abcdefghijklmnopqrstuvwxyz0123456789"
  '
)"
# A password may contain `/`, so the userinfo match has to run to the last `@` of
# the non-space run; stopping at the first `/` left `pa/ss` in place.
if [[ "$redacted" == *"tenant"* || "$redacted" == *"pa/ss"* ]]; then
  fail "the redactor kept URL userinfo with a slash in the password: $redacted"
fi
[[ "$redacted" == *"postgres://redacted@postgres:5432/ibex"* ]] ||
  fail "the redactor did not keep the DSN shape: $redacted"
# A PAT carries `-` and `_` after its prefix, which the generic token rule cannot
# see, so the prefix is matched explicitly.
if [[ "$redacted" == *"2a4f-9b1c_7d3e"* ]]; then
  fail "the redactor kept a PAT payload: $redacted"
fi
[[ "$redacted" == *"ibex_pat_[redacted]"* ]] ||
  fail "the redactor did not keep the PAT shape: $redacted"
# A Basic credential is base64 and short enough to escape the long-token rule.
if [[ "$redacted" == *"dXNlcjpwYXNzd29yZA=="* ]]; then
  fail "the redactor kept an HTTP Basic credential: $redacted"
fi
[[ "$redacted" == *"Basic [redacted]"* ]] ||
  fail "the redactor did not keep the Basic shape: $redacted"
# A Bearer credential is a JWT: the dotted payload must not survive whole or in
# parts, and the scheme must remain readable.
for leaked in eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9 .eyJzdWIiOiJ0ZW5hbnQifQ. c2ln; do
  if [[ "$redacted" == *"$leaked"* ]]; then
    fail "the redactor kept a Bearer token: $redacted"
  fi
done
[[ "$redacted" == *"Bearer [redacted]"* ]] ||
  fail "the redactor did not keep the Bearer shape: $redacted"
# A `name=value` credential loses the value and keeps the name the operator has
# to read; a bare variable name carries no value and is untouched.
for leaked in s3cr3tvalue abc123; do
  if [[ "$redacted" == *"$leaked"* ]]; then
    fail "the redactor kept a name=value credential ($leaked): $redacted"
  fi
done
[[ "$redacted" == *"token=[redacted]"* ]] ||
  fail "the redactor did not keep the name=value shape: $redacted"
[[ "$redacted" == *"IBEX_OBJECTSTORE_SECRET_KEY=[redacted]"* ]] ||
  fail "the redactor removed a variable name instead of only its value: $redacted"
if [[ "$redacted" == *"abcdefghijklmnopqrstuvwxyz0123456789"* ]]; then
  fail "the redactor kept a long token: $redacted"
fi
# The words the operator has to read must survive: a long variable name and a
# normal path are not secrets, and redacting them would turn every useful Compose
# diagnostic to noise.
[[ "$redacted" == *"IBEX_RUNTIME_DB_PASSWORD"* ]] ||
  fail "the redactor removed a variable name: $redacted"
[[ "$redacted" == *"/tmp/w85-tenancy-profile.sh"* ]] ||
  fail "the redactor removed a normal path: $redacted"
pass "the diagnostic redactor strips userinfo, PATs, Basic/Bearer and name=value credentials and long tokens"

# --- 10. the launcher never routes through the shipped wrappers ------------

if grep -vE '^[[:space:]]*#' "$LAUNCHER" | grep -qE '(^|[^[:alnum:]_-])(make|dev-tool)([^[:alnum:]_-]|$)'; then
  fail "the launcher references make or dev-tool outside a comment"
fi
pass "the launcher does not route through make v1-* or dev-tool"

# --- 11. memory credential entry generator shape/hygiene -------------------

bash "$ROOT_DIR/infra/scripts/test-gen-v1-memory-credential.sh"
pass "memory credential entry generator emits one validated JSON entry"

echo "w85 tenancy profile tests: PASS ($PASSED cases)"
