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
#   6. Starting the profile is refused, not half-implemented: `--up` exits
#      non-zero before any Compose call. A failed render removes the run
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

# Starting is not implemented. The refusal must arrive before any Compose call,
# which the empty stub log proves.
STUB_LOG="$WORK/up.log"
export STUB_LOG
: >"$STUB_LOG"
run_refuses "--up" "not implemented" --up
[[ ! -s "$STUB_LOG" ]] || fail "--up: a Compose command ran before the refusal"
pass "--up is refused before any Compose call"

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
project = f"ibex-w85-{run_id}"
SECRETS = ["auth.crt", "auth.key", "ca.crt", "edge.crt", "edge.key",
           "jwt_private.pem", "jwt_public.pem", "policy_private.pem",
           "policy_public_keys.json", "redis.conf"]

os.makedirs(os.path.join(run_root, "secrets"), exist_ok=True)
for key in SECRETS:
    open(os.path.join(run_root, "secrets", key), "w").close()

profile = os.path.join(repo_root, "infra", "compose", "v1-single-node")


def build(isolated):
    network = f"ibex-w85-{run_id}-internal" if isolated else "ibex-v1-single-node-internal"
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
elif mutation == "unrelated-change":
    render["services"]["edge"]["restart"] = "always"
elif mutation == "mount-count":
    render["services"]["postgres"]["volumes"].append(
        {"type": "bind", "source": "/tmp/extra", "target": "/extra"})
elif mutation != "none":
    raise SystemExit(f"unknown mutation: {mutation}")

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
fixture_case secret-wrong-file "sourced from a file with a different name"
fixture_case volume-unscoped "not scoped to this run's project"
fixture_case container-name "pins container_name"
fixture_case service-default-net "implicit default network"
fixture_case bootstrap-in-repo "bootstrap directory"
fixture_case pgbackrest-in-repo "pgBackRest directory"
fixture_case unrelated-change "not a run-isolation field"
fixture_case mount-count "mount count"
pass "every single-field corruption is refused with a specific finding"

# --- 3. a real render, when a Compose front-end exists ---------------------

compose_available=0
if [[ -n "${IBEX_W85_COMPOSE_CLI:-}" ]]; then
  compose_available=1
elif command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  compose_available=1
elif command -v podman >/dev/null 2>&1 && podman compose version >/dev/null 2>&1; then
  compose_available=1
fi

if ((!compose_available)); then
  skip "no Compose front-end with a reachable engine; the real-render cases did not run"
else
  RUNS="$WORK/runs"
  render_run() {
    local id="$1" log="$2"
    shift 2
    env IBEX_W85_RUN_BASE="$RUNS" "$@" bash "$LAUNCHER" --render-only --run-id "$id" >"$log" 2>&1
  }

  render_run w85aabbcc "$WORK/render-a.log" || {
    cat "$WORK/render-a.log" >&2
    fail "the launcher failed for run a"
  }
  render_run w85ddeeff "$WORK/render-b.log" || {
    cat "$WORK/render-b.log" >&2
    fail "the launcher failed for run b"
  }
  grep -q 'render check: OK' "$WORK/render-a.log" ||
    fail "run a did not report a passing render check"
  pass "the launcher renders and self-checks two runs"

  a="$RUNS/ibex-w85-w85aabbcc"
  b="$RUNS/ibex-w85-w85ddeeff"
  [[ "$(python3 -c "import json;print(json.load(open('$a/render-overlay.json'))['name'])")" == "ibex-w85-w85aabbcc" ]] ||
    fail "run a rendered the wrong project name"
  [[ "$(python3 -c "import json;print(json.load(open('$a/render-overlay.json'))['networks']['internal']['name'])")" == "ibex-w85-w85aabbcc-internal" ]] ||
    fail "run a rendered the wrong network name"
  [[ "$(python3 -c "import json;print(json.load(open('$b/render-overlay.json'))['name'])")" != "ibex-w85-w85aabbcc" ]] ||
    fail "both runs rendered the same project name"
  [[ "$(python3 -c "import json;print(json.load(open('$b/render-overlay.json'))['networks']['internal']['name'])")" != "ibex-w85-w85aabbcc-internal" ]] ||
    fail "both runs rendered the same network name"
  pass "two runs get distinct project and network names"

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
  render_run w85aabbcc "$WORK/render-a2.log" || {
    cat "$WORK/render-a2.log" >&2
    fail "re-running the same id failed"
  }
  after="$(sha256sum "$a/.env" | cut -d' ' -f1)"
  [[ "$before" == "$after" ]] || fail "re-running the same id rotated the run's .env"
  pass "re-running a run id keeps its material"

  # A run created with a custom port must keep it: a re-render without the flag
  # adopts the recorded port instead of rewriting .env and its CORS origin, and
  # an explicit conflicting port is refused rather than applied.
  env IBEX_W85_RUN_BASE="$RUNS" bash "$LAUNCHER" --render-only \
    --run-id w85port01 --edge-port 19443 >"$WORK/port-a.log" 2>&1 ||
    { cat "$WORK/port-a.log" >&2; fail "the custom-port render failed"; }
  p="$RUNS/ibex-w85-w85port01"
  grep -qx 'IBEX_EDGE_PORT=19443' "$p/.env" || fail "the custom port was not written to .env"
  grep -qx 'IBEX_ALLOWED_ORIGINS=https://localhost:19443' "$p/.env" ||
    fail "the CORS origin was not derived from the custom port"
  grep -qx 'edge_port=19443' "$p/.w85-run" || fail "the marker does not record the edge port"
  port_before="$(sha256sum "$p/.env" | cut -d' ' -f1)"
  env IBEX_W85_RUN_BASE="$RUNS" bash "$LAUNCHER" --render-only \
    --run-id w85port01 >"$WORK/port-b.log" 2>&1 ||
    { cat "$WORK/port-b.log" >&2; fail "a re-render without --edge-port failed"; }
  [[ "$port_before" == "$(sha256sum "$p/.env" | cut -d' ' -f1)" ]] ||
    fail "a re-render without --edge-port rewrote the run's .env"
  if env IBEX_W85_RUN_BASE="$RUNS" bash "$LAUNCHER" --render-only \
    --run-id w85port01 --edge-port 18443 >"$WORK/port-c.log" 2>&1; then
    fail "an explicit port that disagrees with the run's marker was accepted"
  fi
  grep -q 'refusing to change the edge port' "$WORK/port-c.log" ||
    { cat "$WORK/port-c.log" >&2; fail "the conflicting port was not refused by name"; }
  [[ "$port_before" == "$(sha256sum "$p/.env" | cut -d' ' -f1)" ]] ||
    fail "the refused re-render still rewrote the run's .env"
  env IBEX_W85_RUN_BASE="$RUNS" bash "$LAUNCHER" --render-only \
    --run-id w85port01 --edge-port 19443 >"$WORK/port-d.log" 2>&1 ||
    { cat "$WORK/port-d.log" >&2; fail "an explicit port equal to the record was refused"; }
  [[ "$port_before" == "$(sha256sum "$p/.env" | cut -d' ' -f1)" ]] ||
    fail "an explicit port equal to the record rewrote the run's .env"
  pass "a run keeps its edge port across re-renders and refuses a conflicting one"

  # An exported profile variable must not reach the render: the run's own .env
  # is the only source of its credentials.
  render_run w85ambient1 "$WORK/render-ambient.log" POSTGRES_PASSWORD=ambientoverride ||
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
    --run-id symrun01 >"$WORK/sym.log" 2>&1; then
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
  if env IBEX_W85_RUN_BASE="$RUNS" REDIS_PASSWORD=ambienttest \
    bash "$LAUNCHER" --render-only --run-id w85failgen1 >"$WORK/failgen.log" 2>&1; then
    fail "a generation conflict did not fail the run"
  fi
  [[ ! -e "$RUNS/ibex-w85-w85failgen1" ]] ||
    fail "a failed generation left its run directory behind"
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
  bash "$LAUNCHER" --render-only --run-id w85link01 >"$WORK/link.log" 2>&1; then
  fail "a symlinked render output was accepted"
fi
grep -q 'not a regular file' "$WORK/link.log" ||
  { cat "$WORK/link.log" >&2; fail "the symlinked output was not refused by name"; }
[[ "$(cat "$WORK/victim.txt")" == "keep" ]] || fail "the symlink target was truncated"

mkdir -p "$HARDENING/ibex-w85-w85fifo01"
mkfifo "$HARDENING/ibex-w85-w85fifo01/render.log"
if timeout 20 env IBEX_W85_RUN_BASE="$HARDENING" IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
  bash "$LAUNCHER" --render-only --run-id w85fifo01 >"$WORK/fifo.log" 2>&1; then
  fail "a fifo at a redirected output was accepted"
fi
grep -q 'not a regular file' "$WORK/fifo.log" ||
  { cat "$WORK/fifo.log" >&2; fail "the fifo was not refused by name"; }
mkdir -p "$HARDENING/ibex-w85-w85dir01/render-base.json"
if timeout 20 env IBEX_W85_RUN_BASE="$HARDENING" IBEX_W85_COMPOSE_CLI="$WORK/never-compose" \
  bash "$LAUNCHER" --render-only --run-id w85dir01 >"$WORK/dirout.log" 2>&1; then
  fail "a directory at a redirected output was accepted"
fi
grep -q 'not a regular file' "$WORK/dirout.log" ||
  { cat "$WORK/dirout.log" >&2; fail "the directory at an output was not refused by name"; }
pass "a symlink, fifo or directory at a redirected output is refused before it is opened"

# --- 5. teardown scoping --------------------------------------------------

# The stub answers a render with a fixture, and records every call, so teardown
# can be exercised without an engine.
cat >"$WORK/render-compose" <<'STUB'
#!/usr/bin/env bash
set -uo pipefail
printf '%s\n' "$*" >>"${STUB_LOG:?}"
case " $* " in
  *" config "*) cat "${STUB_RENDER_JSON:?}" ;;
esac
exit 0
STUB
chmod 0755 "$WORK/render-compose"

TEARDOWN_BASE="$WORK/teardown"
mkdir -p "$TEARDOWN_BASE"

# make_run writes a run directory the way the launcher does, with a render the
# checker will accept unless a mutation says otherwise.
make_run() {
  local id="$1" mutation="${2:-none}"
  local dir="$TEARDOWN_BASE/ibex-w85-$id"
  mkdir -p "$dir"
  chmod 0700 "$dir"
  python3 "$WORK/fixture.py" "$dir" "$ROOT_DIR" "$mutation" "$WORK" "$id"
  cp "$WORK/render.json" "$dir/compose.override.yml"
  printf 'IBEX_EDGE_PORT=18443\n' >"$dir/.env"
  {
    printf 'run_id=%s\n' "$id"
    printf 'project=ibex-w85-%s\n' "$id"
    printf 'network=ibex-w85-%s-internal\n' "$id"
    printf 'run_base=%s\n' "$TEARDOWN_BASE"
    printf 'run_root=%s\n' "$dir"
    printf 'edge_port=18443\n'
  } >"$dir/.w85-run"
  chmod 0600 "$dir/.w85-run"
}

make_run teardown1
: >"$WORK/teardown.log"
STUB_LOG="$WORK/teardown.log" STUB_RENDER_JSON="$WORK/render.json" \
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
  grep -q -- "-p ibex-w85-teardown1 " <<<"$line" || fail "teardown did not select the run's project: $line"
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
mkdir -p "$WORK/bad"
python3 "$WORK/fixture.py" "$TEARDOWN_BASE/ibex-w85-badoverlay1" "$ROOT_DIR" shipped-network "$WORK/bad" badoverlay1
teardown_refuses "an overlay naming the shipped network" "not the isolated one" \
  "$WORK/bad/render.json" --teardown badoverlay1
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
teardown_refuses "a symlinked marker" "not a regular file" \
  "$WORK/render.json" --teardown linkmarker1
[[ -f "$TEARDOWN_BASE/ibex-w85-linkmarker1/marker-target" ]] ||
  fail "the symlinked marker's target was removed"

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

# --- 6. the launcher never routes through the shipped wrappers -------------

if grep -vE '^[[:space:]]*#' "$LAUNCHER" | grep -qE '(^|[^[:alnum:]_-])(make|dev-tool)([^[:alnum:]_-]|$)'; then
  fail "the launcher references make or dev-tool outside a comment"
fi
pass "the launcher does not route through make v1-* or dev-tool"

echo "w85 tenancy profile tests: PASS ($PASSED cases)"
