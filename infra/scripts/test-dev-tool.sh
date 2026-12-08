#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "$ROOT_DIR/infra/tool-versions.conf"

out="$(IBEX_TEST_MODE=1 bash "$ROOT_DIR/infra/scripts/dev-tool.sh" check-tools 2>&1)" || {
  echo "$out"
  exit 1
}
grep -q 'GO_VERSION' <<<"$out"
grep -q 'PASS' <<<"$out"

if OTEL_EXPORTER_OTLP_ENDPOINT=http://injected.example \
   bash -c 'source "$1"; test -z "${OTEL_EXPORTER_OTLP_ENDPOINT:-}"' _ "$ROOT_DIR/infra/scripts/test-env.sh"; then
  :
else
  echo 'telemetry isolation test failed' >&2
  exit 1
fi

# ---------------------------------------------------------------------------
# Bootstrap bind directory: resolver, probe, plan and exit-path semantics.
#
# These tests stub the container provider and engine through PATH, so they never
# touch a real daemon, a real profile .env, or the operator's bootstrap
# directory. The stub provider renders the same interpolation the compose file
# uses (`${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap}`), so the ordinary and journey
# bind sources are asserted at the interpolation boundary.
# ---------------------------------------------------------------------------
DEV_TOOL="$ROOT_DIR/infra/scripts/dev-tool.sh"
JOURNEY="$ROOT_DIR/infra/scripts/v1-b2-journey.sh"
BOOT_LIB="$ROOT_DIR/infra/scripts/lib/v1-bootstrap-dir.sh"

TEST_TMP="$(mktemp -d "${TMPDIR:-/tmp}/ibex-devtool-test.XXXXXX")"
trap 'rm -rf "$TEST_TMP"' EXIT

t_fail() { printf 'dev-tool tests: FAIL: %s\n' "$*" >&2; exit 1; }

assert_eq() { [[ "$1" == "$2" ]] || t_fail "${3:-value}: got '$1', want '$2'"; }

assert_json_value() {
  local got
  got="$(python3 -c '
import json, sys
with open(sys.argv[1], encoding="utf-8") as handle:
    cur = json.load(handle)
for part in sys.argv[2].split("."):
    cur = cur.get(part) if isinstance(cur, dict) else None
if cur is None:
    print("")
elif isinstance(cur, bool):
    print("true" if cur else "false")
else:
    print(cur)
' "$1" "$2")"
  assert_eq "$got" "$3" "$2 in $1"
}

# --- resolver: default, accept, reject ------------------------------------

RES_ROOT="$TEST_TMP/resolver"
mkdir -p "$RES_ROOT"
export TMPDIR="$RES_ROOT"

resolve() {
  IBEX_V1_BOOTSTRAP_DIR="${1-}" bash -c 'source "$1"; v1_bootstrap_dir_resolve' _ "$BOOT_LIB"
}

default_dir="$(env -u IBEX_V1_BOOTSTRAP_DIR bash -c 'source "$1"; v1_bootstrap_dir_resolve' _ "$BOOT_LIB")" \
  || t_fail "the empty override did not resolve to the profile default"
assert_eq "$default_dir" "$ROOT_DIR/infra/compose/v1-single-node/bootstrap" "profile default"

accepted="$(resolve "$TMPDIR/boot")" || t_fail "a canonical directory inside TMPDIR was rejected"
assert_eq "$accepted" "$TMPDIR/boot" "accepted override"
assert_eq "$(stat -c %a "$TMPDIR/boot")" "700" "created bootstrap dir mode"

for bad in "/" "$HOME" "$HOME/rel path" "$HOME/x/../y" "$HOME//x" "$HOME/x:y" "$HOME/x,y" \
           "relative/dir" "$ROOT_DIR/infra/compose/v1-single-node/bootstrap"; do
  if resolve "$bad" >/dev/null 2>&1; then
    t_fail "the resolver accepted '$bad'"
  fi
done

mkdir -p "$TMPDIR/real"
ln -s "$TMPDIR/real" "$TMPDIR/link"
if resolve "$TMPDIR/link/boot" >/dev/null 2>&1; then
  t_fail "the resolver accepted a path through a symlink"
fi

# A non-ASCII component must be refused in every locale. Under en_US.UTF-8 the
# collation ranges in the pattern admit bytes like 'é' unless the match is
# pinned to the C locale, so exercise the resolver under en_US.UTF-8 and assert
# both the refusal and the stated charset. Skip when that locale is not
# installed: a locale without the collation quirk would not exercise the pin.
utf8_locale="$(locale -a 2>/dev/null | grep -iE '^en_US\.utf-?8$' | head -n1 || true)"
if [[ -n "$utf8_locale" ]]; then
  if unicode_err="$(LC_ALL="$utf8_locale" resolve "$TMPDIR/uni-é" 2>&1 >/dev/null)"; then
    t_fail "the resolver accepted a non-ASCII path under $utf8_locale"
  fi
  [[ "$unicode_err" == *"ASCII letters"* ]] \
    || t_fail "the non-ASCII rejection did not state the permitted charset: $unicode_err"
fi

# --- rendered config: ordinary vs journey, and a failing config -----------

mkdir -p "$TEST_TMP/bin" "$TEST_TMP/bin-fail" "$TEST_TMP/tmp"
: >"$TEST_TMP/env"

cat >"$TEST_TMP/bin/docker" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
if [[ " $* " == *" compose version "* ]]; then
  echo "Docker Compose version v9.9.9"
  exit 0
fi
if [[ " $* " == *" config "* ]]; then
  printf '{"name":"ibex-stub","services":{"bootstrap":{"volumes":[{"type":"bind","source":"%s","target":"/run/ibex"}]}},"networks":{"internal":{"name":"stub-internal"}}}\n' "${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap}"
  exit 0
fi
printf 'stub docker: unsupported: %s\n' "$*" >&2
exit 1
STUB
chmod +x "$TEST_TMP/bin/docker"

cat >"$TEST_TMP/bin-fail/docker" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
if [[ " $* " == *" compose version "* ]]; then
  echo "Docker Compose version v9.9.9"
  exit 0
fi
printf 'stub docker: config failed\n' >&2
exit 1
STUB
chmod +x "$TEST_TMP/bin-fail/docker"

lib_root="$TEST_TMP/libroot"
mkdir -p "$lib_root"
journey_boot="$TEST_TMP/tmp/journey-boot"
common_env=(IBEX_RUNTIME=docker IBEX_V1_ENV_FILE="$TEST_TMP/env" TMPDIR="$TEST_TMP/tmp" V1_BOOTSTRAP_LIB_ROOT="$lib_root")

journey_bind="$(PATH="$TEST_TMP/bin:$PATH" env "${common_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$journey_boot" \
  bash "$DEV_TOOL" v1 bootstrap-binds)" || t_fail "bootstrap-binds failed for the journey directory"
assert_eq "$journey_bind" "$(printf '/run/ibex\t%s' "$journey_boot")" "journey bind source"

ordinary_bind="$(PATH="$TEST_TMP/bin:$PATH" env -u IBEX_V1_BOOTSTRAP_DIR "${common_env[@]}" \
  bash "$DEV_TOOL" v1 bootstrap-binds)" || t_fail "bootstrap-binds failed for the ordinary profile"
assert_eq "$ordinary_bind" "$(printf '/run/ibex\t%s' './bootstrap')" "ordinary bind source"

resolved="$(PATH="$TEST_TMP/bin:$PATH" env "${common_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$journey_boot" \
  bash "$DEV_TOOL" v1 bootstrap-dir)" || t_fail "bootstrap-dir failed"
assert_eq "$resolved" "$journey_boot" "bootstrap-dir output"

network_plan="$(PATH="$TEST_TMP/bin:$PATH" env "${common_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$journey_boot" \
  bash "$DEV_TOOL" v1 network-plan)" || t_fail "network-plan failed"
assert_eq "$network_plan" "$(printf 'internal\t%s' 'stub-internal')" "network plan"

image_plan="$(PATH="$TEST_TMP/bin:$PATH" env "${common_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$journey_boot" \
  bash "$DEV_TOOL" v1 image-plan)" || t_fail "image-plan failed"
assert_eq "$image_plan" "$(printf 'bootstrap\t\t0')" "image plan"

if PATH="$TEST_TMP/bin-fail:$PATH" env "${common_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$journey_boot" \
   bash "$DEV_TOOL" v1 bootstrap-binds >/dev/null 2>&1; then
  t_fail "bootstrap-binds succeeded although compose config failed"
fi

# --- teardown: an unusable override must not strand a running stack --------

# A stub that records the compose subcommand and succeeds for down/stop. The
# point is that `v1 down` reaches compose even when the bootstrap override is
# invalid; `v1 up` must still refuse.
mkdir -p "$TEST_TMP/bin-down"
cat >"$TEST_TMP/bin-down/docker" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
if [[ " $* " == *" compose version "* ]]; then
  echo "Docker Compose version v9.9.9"
  exit 0
fi
if [[ " $* " == *" down "* || " $* " == *" stop "* ]]; then
  printf '%s\n' "$*" >>"${STUB_CALLS:?}"
  exit 0
fi
printf 'stub docker: unsupported: %s\n' "$*" >&2
exit 1
STUB
chmod +x "$TEST_TMP/bin-down/docker"

: >"$TEST_TMP/calls-down"
STUB_CALLS="$TEST_TMP/calls-down" PATH="$TEST_TMP/bin-down:$PATH" \
  env "${common_env[@]}" IBEX_V1_BOOTSTRAP_DIR="relative/dir" \
  bash "$DEV_TOOL" v1 down >"$TEST_TMP/down.out" 2>"$TEST_TMP/down.err" \
  || t_fail "v1 down refused an unusable bootstrap override instead of proceeding"
grep -q 'Falling back to the profile default' "$TEST_TMP/down.err" \
  || t_fail "v1 down did not say it fell back to the profile default"
grep -q -- ' down' "$TEST_TMP/calls-down" \
  || t_fail "v1 down did not reach compose down"

if PATH="$TEST_TMP/bin-down:$PATH" env "${common_env[@]}" IBEX_V1_BOOTSTRAP_DIR="relative/dir" \
   bash "$DEV_TOOL" v1 up >/dev/null 2>&1; then
  t_fail "v1 up accepted an unusable bootstrap override; starting must still refuse"
fi

# --- read-pat NAME: a named PAT in the bootstrap directory ------------------

read_pat_env=(IBEX_RUNTIME=docker TMPDIR="$TEST_TMP/tmp" V1_BOOTSTRAP_LIB_ROOT="$lib_root")
pat_dir="$TEST_TMP/tmp/patdir"
mkdir -p "$pat_dir"
printf 'ibex_pat_test_value\n' >"$pat_dir/org-b.pat"
chmod 0600 "$pat_dir/org-b.pat"
named_pat="$(PATH="$TEST_TMP/bin:$PATH" env "${read_pat_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$pat_dir" \
  bash "$DEV_TOOL" v1 read-pat org-b.pat)" || t_fail "read-pat org-b.pat failed"
assert_eq "$named_pat" "ibex_pat_test_value" "named read-pat value"
if PATH="$TEST_TMP/bin:$PATH" env "${read_pat_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$pat_dir" \
   bash "$DEV_TOOL" v1 read-pat "../escape.pat" >/dev/null 2>&1; then
  t_fail "read-pat accepted a path, not a plain file name"
fi

# Standalone podman-compose has no `config --format json`; it prints YAML. The
# plan helpers must fall back to YAML and use podman-compose's '_' separator.
mkdir -p "$TEST_TMP/bin-podman"
cat >"$TEST_TMP/bin-podman/podman" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == info ]]; then
  echo false
  exit 0
fi
if [[ "${1:-}" == compose ]]; then
  exit 1
fi
exit 0
STUB
chmod +x "$TEST_TMP/bin-podman/podman"
cat >"$TEST_TMP/bin-podman/podman-compose" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
if [[ " $* " == *" config --format json "* ]]; then
  echo "podman-compose: unrecognized arguments: --format" >&2
  exit 1
fi
if [[ " $* " == *" config "* ]]; then
  cat <<YAML
name: ibex-stub
services:
  bootstrap:
    build: .
    volumes:
      - type: bind
        source: ${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap}
        target: /run/ibex
networks:
  internal:
    name: stub-internal
YAML
  exit 0
fi
exit 1
STUB
chmod +x "$TEST_TMP/bin-podman/podman-compose"

podman_env=(IBEX_RUNTIME=podman IBEX_PODMAN_SUDO=0 IBEX_V1_ENV_FILE="$TEST_TMP/env" TMPDIR="$TEST_TMP/tmp" V1_BOOTSTRAP_LIB_ROOT="$lib_root")
podman_bind="$(PATH="$TEST_TMP/bin-podman:$PATH" env "${podman_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$journey_boot" \
  bash "$DEV_TOOL" v1 bootstrap-binds)" || t_fail "bootstrap-binds failed on the podman-compose YAML path"
assert_eq "$podman_bind" "$(printf '/run/ibex\t%s' "$journey_boot")" "podman-compose YAML bind source"
podman_plan="$(PATH="$TEST_TMP/bin-podman:$PATH" env "${podman_env[@]}" IBEX_V1_BOOTSTRAP_DIR="$journey_boot" \
  bash "$DEV_TOOL" v1 image-plan)" || t_fail "image-plan failed on the podman-compose YAML path"
assert_eq "$podman_plan" "$(printf 'bootstrap\tibex-stub_bootstrap\t1')" "podman-compose YAML image plan"

# --- journey probes: a failed probe blocks, an empty success proceeds ------

stub_dir="$TEST_TMP/stub"
mkdir -p "$stub_dir"
printf '#!/usr/bin/env bash\nexit 1\n' >"$stub_dir/engine-fail"
printf '#!/usr/bin/env bash\nexit 0\n' >"$stub_dir/engine-empty"
chmod +x "$stub_dir/engine-fail" "$stub_dir/engine-empty"

run_probe() {
  local dir="$1" probe="$2"; shift 2
  mkdir -p "$dir/tmp" "$dir/out"
  printf '{}' >"$dir/tmp/state.json"
  V1_B2_JOURNEY_LIB_ONLY=1 JOURNEY_SCRIPT="$JOURNEY" PROBE_STATE="$dir/tmp/state.json" PROBE_LOG="$dir/log" \
  PROBE_TMP="$dir/tmp" PROBE_OUT="$dir/out" PROBE_NAME="$probe" \
    bash -c '
      cmd=("$@")
      set --
      source "$JOURNEY_SCRIPT"
      STATE_FILE="$PROBE_STATE"; LOG_FILE="$PROBE_LOG"; TMP_DIR="$PROBE_TMP"; OUT_DIR="$PROBE_OUT"
      v1_probe probe_value "$PROBE_NAME" "${cmd[@]}"
      printf "%s" "$probe_value"
    ' _ "$@"
}

for spec in "ps|ps|blocked-ps|ps" \
            "volume|volume-ls|blocked-volume-ls|volume ls" \
            "network|network-inspect|blocked-network-inspect|network inspect net"; do
  IFS='|' read -r name probe expected command <<<"$spec"
  dir="$TEST_TMP/probe-$name"
  # shellcheck disable=SC2086
  if run_probe "$dir" "$probe" "$stub_dir/engine-fail" $command >/dev/null 2>&1; then
    t_fail "a failed '$probe' probe did not block"
  fi
  assert_json_value "$dir/tmp/state.json" outcome "$expected"
done

empty_out="$(run_probe "$TEST_TMP/probe-empty" ps "$stub_dir/engine-empty" ps)" \
  || t_fail "a successful but empty ps probe blocked"
assert_eq "$empty_out" "" "successful empty probe output"

# --- exit path: publication, teardown and PASS -----------------------------

run_finish() {
  local dir="$1" started="$2" down_rc="$3" out_dir="$4" pass_lines="$5"
  mkdir -p "$dir/tmp"
  printf '{}' >"$dir/tmp/state.json"
  V1_B2_JOURNEY_LIB_ONLY=1 JOURNEY_SCRIPT="$JOURNEY" FIN_STATE="$dir/tmp/state.json" FIN_LOG="$dir/log" FIN_TMP="$dir/tmp" \
  FIN_OUT="$out_dir" FIN_STARTED="$started" FIN_DOWN_RC="$down_rc" FIN_PASS="$pass_lines" \
    bash -c '
      source "$JOURNEY_SCRIPT"
      STATE_FILE="$FIN_STATE"; LOG_FILE="$FIN_LOG"; TMP_DIR="$FIN_TMP"; OUT_DIR="$FIN_OUT"
      STARTED_BY_US="$FIN_STARTED"
      PASS_LINES=()
      if [[ -n "$FIN_PASS" ]]; then
        mapfile -t PASS_LINES <<<"$FIN_PASS"
      fi
      dev_tool() {
        if [[ "$1" == v1 && "$2" == down ]]; then
          return "$FIN_DOWN_RC"
        fi
        return 0
      }
      artifact_set outcome "\"pass\""
      finish
    ' _
}

# teardown failure: non-zero exit, primary outcome preserved, no PASS.
mkdir -p "$TEST_TMP/fin-teardown/out"
rc=0
run_finish "$TEST_TMP/fin-teardown" 1 1 "$TEST_TMP/fin-teardown/out" "PASS: v1 B2 journey" \
  >"$TEST_TMP/fin-teardown/stdout" 2>"$TEST_TMP/fin-teardown/stderr" || rc=$?
assert_eq "$rc" "1" "teardown failure exit code"
if grep -qx 'PASS: v1 B2 journey' "$TEST_TMP/fin-teardown/stdout"; then
  t_fail "PASS was printed although teardown failed"
fi
assert_json_value "$TEST_TMP/fin-teardown/out/run.json" outcome "pass"
assert_json_value "$TEST_TMP/fin-teardown/out/run.json" teardown.down_clean "false"
assert_json_value "$TEST_TMP/fin-teardown/out/run.json" exit_status "1"

# PASS: once, only after teardown succeeded and the record was re-read.
mkdir -p "$TEST_TMP/fin-pass/out"
rc=0
run_finish "$TEST_TMP/fin-pass" 1 0 "$TEST_TMP/fin-pass/out" "$(printf 'PASS: v1 B2 journey\n  detail')" \
  >"$TEST_TMP/fin-pass/stdout" 2>"$TEST_TMP/fin-pass/stderr" || rc=$?
assert_eq "$rc" "0" "PASS exit code"
assert_eq "$(grep -c '^PASS: v1 B2 journey$' "$TEST_TMP/fin-pass/stdout")" "1" "PASS line count"
assert_json_value "$TEST_TMP/fin-pass/out/run.json" outcome "pass"
assert_json_value "$TEST_TMP/fin-pass/out/run.json" teardown.down_clean "true"
# Reserve reconciliation: the plan's 3 GiB and the measured 2 GiB floor are both
# recorded, so the applied value is justified rather than assumed.
assert_json_value "$TEST_TMP/fin-pass/out/run.json" reserve_reconciliation.plan_mb "3072"
assert_json_value "$TEST_TMP/fin-pass/out/run.json" reserve_reconciliation.default_mb "2048"
[[ ! -e "$TEST_TMP/fin-pass/tmp" ]] || t_fail "private state was not removed after a successful publication"

# publication failure: non-zero, blocked-evidence, no PASS, private state kept.
mkdir -p "$TEST_TMP/fin-pub"
rc=0
run_finish "$TEST_TMP/fin-pub" 0 0 "$TEST_TMP/fin-pub/missing/out" "" \
  >"$TEST_TMP/fin-pub/stdout" 2>"$TEST_TMP/fin-pub/stderr" || rc=$?
assert_eq "$rc" "1" "publication failure exit code"
grep -q 'BLOCKED \[evidence\]' "$TEST_TMP/fin-pub/stderr" \
  || t_fail "publication failure did not report blocked-evidence"
if grep -q 'PASS: v1 B2 journey' "$TEST_TMP/fin-pub/stdout"; then
  t_fail "PASS was printed although publication failed"
fi
[[ -f "$TEST_TMP/fin-pub/tmp/state.json" ]] || t_fail "private state was removed after a publication failure"

echo 'dev-tool tests: PASS'
