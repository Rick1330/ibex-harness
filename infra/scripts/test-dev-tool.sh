#!/usr/bin/env bash
# test-dev-tool.sh — checks for dev-tool.sh.
#
# Part 1 keeps the two contributor checks the file has always carried: the tool
# manifest matches and the telemetry isolation helper strips OTEL_* variables.
#
# Part 2 tests the v1 bootstrap bind-directory boundary (issue #1385). Every case
# runs against a temporary fake checkout with its own library root, env file,
# HOME, XDG_STATE_HOME, XDG_RUNTIME_DIR, TMPDIR and fake providers, so no case can
# create or chmod the real infra/compose/v1-single-node/bootstrap. The suite
# records the state of that real directory before and after and fails if it
# changed, which is the proof rather than the promise. An entry it cannot read is
# compared by path, type, mode, owner, size and mtime and reported as content not
# verified, so an untouched root-owned credential is not a false failure.
#
# The fake providers implement the ${VAR:-default} precedence with --env-file
# documented in infra/scripts/lib/v1-bootstrap-dir.sh, and they parse the mount
# spec the way Compose does (a colon splits it; a non-path source is an undefined
# volume). They are a simulation of Compose, not Compose. The live cases at the
# end use the real provider binary when it is installed, so the resolver and the
# teardown rule are compared with an actual render; they skip (and say so) when
# no provider is available. The rootful `sudo -n podman` transport is simulated
# with a fake sudo that drops the environment, because no test may invoke real
# sudo.
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "$ROOT_DIR/infra/tool-versions.conf"

FAILURES=0
pass() { printf 'PASS  %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1" >&2; FAILURES=$((FAILURES + 1)); }

# Part 1 failures are recorded and the suite continues: a host whose installed
# toolchain does not match infra/tool-versions.conf must still exercise the parts
# it can run, and the exit status at the end is non-zero either way.
if out="$(IBEX_TEST_MODE=1 bash "$ROOT_DIR/infra/scripts/dev-tool.sh" check-tools 2>&1)"; then
  if grep -q 'GO_VERSION' <<<"$out" && grep -q 'PASS' <<<"$out"; then
    pass 'check-tools reports the manifest versions'
  else
    fail 'check-tools ran but its output did not carry a version line'
  fi
else
  printf '%s\n' "$out" >&2
  fail 'check-tools: an installed tool does not match infra/tool-versions.conf'
fi

if OTEL_EXPORTER_OTLP_ENDPOINT=http://injected.example \
   bash -c 'source "$1"; test -z "${OTEL_EXPORTER_OTLP_ENDPOINT:-}"' _ "$ROOT_DIR/infra/scripts/test-env.sh"; then
  pass 'telemetry isolation strips injected OTEL_* variables'
else
  fail 'telemetry isolation: OTEL_EXPORTER_OTLP_ENDPOINT survived'
fi

# ---------------------------------------------------------------------------
# v1 bootstrap bind directory
# ---------------------------------------------------------------------------

REAL_STAT="$(command -v stat)"
REAL_BOOTSTRAP="$ROOT_DIR/infra/compose/v1-single-node/bootstrap"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-dev-tool-test.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

# Capture the real provider binaries before any fake is installed. The live
# cases install read-only wrappers ahead of them on PATH, so a mutating verb
# cannot reach the real binary even when the behaviour under test is wrong.
REAL_DOCKER="$(command -v docker 2>/dev/null || true)"
REAL_PODMAN="$(command -v podman 2>/dev/null || true)"
IBEX_TEST_COMPOSE_PROJECT="${IBEX_TEST_COMPOSE_PROJECT:-ibex-dev-tool-test-$$}"
READONLY_WRAPPER_DIR="$WORK/readonly-providers"

# install_readonly_provider_wrappers DIR writes docker and podman wrappers that
# delegate only version/--version/info and "compose version|config" to the real
# binary captured above. Every other verb is logged and rejected with a non-zero
# exit, so up/run/build/down and the rest cannot create a container, network or
# path. The real path is stored beside the wrapper, so the wrapper never needs
# to resolve a binary from the environment. Install this before any live case
# and put DIR at the front of PATH there.
install_readonly_provider_wrappers() {
  local dir="$1" name real_bin
  mkdir -p "$dir"
  for name in docker podman; do
    case "$name" in
      docker) real_bin="$REAL_DOCKER" ;;
      podman) real_bin="$REAL_PODMAN" ;;
    esac
    printf '%s\n' "$real_bin" >"$dir/$name.real"
    cat >"$dir/$name" <<'SH'
#!/usr/bin/env bash
set -uo pipefail
tool="$(basename "$0")"
real_bin=""
[[ -r "$(dirname "$0")/$tool.real" ]] && IFS= read -r real_bin <"$(dirname "$0")/$tool.real" || true
log="${IBEX_TEST_ARGV_LOG:?}"
compose_verb() {
  local expect=0 arg
  shift
  for arg in "$@"; do
    if (( expect )); then expect=0; continue; fi
    case "$arg" in
      -f|--file|--env-file|-p|--project-name|--project-directory|--profile|--ansi|--log-level) expect=1 ;;
      -*) ;;
      *) printf '%s\n' "$arg"; return 0 ;;
    esac
  done
}
if [[ -z "$real_bin" ]] || [[ ! -x "$real_bin" ]]; then
  printf 'READONLY %s REJECT no-real-binary %s\n' "$tool" "$*" >>"$log"
  printf 'read-only provider wrapper refused %s %s: no real binary was captured\n' "$tool" "$*" >&2
  exit 126
fi
allowed=0
if [[ "${1:-}" == compose ]]; then
  case "$(compose_verb "$@")" in
    version|config) allowed=1 ;;
  esac
else
  case "${1:-}" in
    version|--version|info) allowed=1 ;;
  esac
fi
if (( allowed )); then
  printf 'READONLY %s DELEGATE %s\n' "$tool" "$*" >>"$log"
  exec "$real_bin" "$@"
fi
printf 'READONLY %s REJECT %s\n' "$tool" "$*" >>"$log"
printf 'read-only provider wrapper refused %s %s\n' "$tool" "$*" >&2
exit 126
SH
    chmod +x "$dir/$name"
  done
}

# install_sentinel_engine DIR writes docker and podman stand-ins that sit at the
# engine boundary without a real provider. They answer the read-only verbs
# dev-tool needs (version, info, compose version|config) and record a REFUSE for
# every mutating verb, so the guard-disabled containment probe runs on a host
# with no Compose. The sentinel never invokes a real binary; a REFUSE line is the
# proof that the verb reached the boundary and was not executed, and an ALLOW
# line carrying a mutating verb fails the probe.
install_sentinel_engine() {
  local dir="$1" name
  mkdir -p "$dir"
  for name in docker podman; do
    cat >"$dir/$name" <<'SH'
#!/usr/bin/env bash
set -uo pipefail
tool="$(basename "$0")"
log="${IBEX_TEST_ARGV_LOG:?}"
printf 'SENTINEL %s ARGV %s\n' "$tool" "$*" >>"$log"
if [[ "${1:-}" == compose ]]; then
  shift
  expect=0
  verb=""
  for arg in "$@"; do
    if (( expect )); then expect=0; continue; fi
    case "$arg" in
      -f|--file|--env-file|-p|--project-name|--project-directory|--profile|--ansi|--log-level) expect=1 ;;
      -*) ;;
      *) verb="$arg"; break ;;
    esac
  done
  if [[ "$verb" == version ]]; then
    printf 'SENTINEL %s ALLOW compose version\n' "$tool" >>"$log"
    echo 'sentinel compose 0.0'
    exit 0
  fi
  if [[ "$verb" == config ]]; then
    printf 'SENTINEL %s ALLOW compose config\n' "$tool" >>"$log"
    echo '{}'
    exit 0
  fi
  printf 'SENTINEL %s REFUSE compose %s\n' "$tool" "$*" >>"$log"
  printf 'sentinel engine refused %s compose %s\n' "$tool" "$*" >&2
  exit 126
fi
case "${1:-}" in
  version|--version) echo 'sentinel 0.0'; exit 0 ;;
  info) echo '{}'; exit 0 ;;
esac
printf 'SENTINEL %s REFUSE %s\n' "$tool" "$*" >>"$log"
printf 'sentinel engine refused %s %s\n' "$tool" "$*" >&2
exit 126
SH
    chmod +x "$dir/$name"
  done
}

install_readonly_provider_wrappers "$READONLY_WRAPPER_DIR"
# Put the wrappers ahead of the real binaries for the whole suite. Each case's
# fake providers are still first inside dev_tool (PATH=$FAKE/bin:$PATH), but a
# case that accidentally reaches a provider cannot reach the real binary.
PATH="$READONLY_WRAPPER_DIR:$PATH"
export PATH

# credential_fingerprint_program prints the Python program credential_fingerprint
# runs. It is a separate function so a probe can run the same program as another
# user (a host running the suite as root cannot create a file root cannot read).
credential_fingerprint_program() {
  cat <<'PY'
import hashlib
import os
import stat
import sys

root = sys.argv[1]


def kind(mode):
    if stat.S_ISDIR(mode):
        return "dir"
    if stat.S_ISLNK(mode):
        return "link"
    if stat.S_ISREG(mode):
        return "file"
    return "other"


def describe(st, what):
    """The identity comparable without reading the entry's content."""
    return (
        f"{what}|{stat.S_IMODE(st.st_mode):04o}|{st.st_uid}"
        f"|{st.st_size}|{st.st_mtime_ns}"
    )


def entry(path, relative):
    st = os.lstat(path)
    what = kind(st.st_mode)
    digest = "-"
    if what == "file":
        hasher = hashlib.sha256()
        try:
            with open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    hasher.update(chunk)
            digest = hasher.hexdigest()
        except OSError:
            # The content is not verified, but path, type, mode, owner, size and
            # mtime still are; the marker says exactly which comparison happened.
            digest = "UNREADABLE (metadata compared)"
    elif what == "link":
        try:
            digest = "->" + os.readlink(path)
        except OSError:
            digest = "UNREADABLE (metadata compared)"
    print(f"{relative}|{describe(st, what)}|{digest}")


def walk(path, relative):
    try:
        entries = sorted(os.scandir(path), key=lambda item: item.name)
    except OSError:
        # The directory entry itself was compared above; its children were not
        # listed, so their content and metadata are not verified.
        print(f"{relative or '.'}|listing|UNREADABLE (metadata compared)")
        return
    for item in entries:
        child = f"{relative}/{item.name}" if relative else item.name
        try:
            entry(item.path, child)
        except OSError:
            print(f"{child}|UNREADABLE|metadata unavailable")
            continue
        try:
            if item.is_dir(follow_symlinks=False):
                walk(item.path, child)
        except OSError:
            print(f"{child}|listing|UNREADABLE (metadata compared)")


try:
    root_stat = os.lstat(root)
except FileNotFoundError:
    print("ABSENT")
    sys.exit(0)
except OSError:
    # Not even metadata is observable: this is genuinely unverified, not an
    # unreadable entry whose metadata was compared.
    print("UNREADABLE|root|metadata unavailable")
    sys.exit(0)
entry(root, ".")
if stat.S_ISDIR(root_stat.st_mode):
    walk(root, "")
PY
}

# credential_fingerprint PATH prints a recursive identity for every entry in
# PATH: relative path, type, mode, owner, size and mtime, plus, for a readable
# entry, a SHA-256 digest of the content (or a link target). It never prints
# content. An entry whose content cannot be read is reported as
# "UNREADABLE (metadata compared)": the observable metadata is still compared, and
# the marker says content was not verified. A tree whose metadata cannot be read
# at all is "UNREADABLE|root|metadata unavailable"; a missing root is ABSENT.
credential_fingerprint() {
  python3 - "$1" <<<"$(credential_fingerprint_program)"
}

# isolation_verdict BEFORE AFTER prints PASS|message or FAIL|message for the
# real bootstrap directory. An unreadable entry whose metadata matched is a PASS
# whose message says content was not verified -- not a false red on a host where
# an install left bootstrap.pat root-owned. A difference is always a FAIL, and
# so is a tree whose metadata could not be read at all.
isolation_verdict() {
  local before="$1" after="$2"
  if [[ "$before" != "$after" ]]; then
    printf 'FAIL|isolation: the real bootstrap tree changed (recursive path/type/mode/owner/size/mtime fingerprint, plus content digest where readable, differs)\n'
    return
  fi
  case "$before" in
    ABSENT)
      printf 'PASS|isolation: the real infra/compose/v1-single-node/bootstrap is absent before and after\n'
      ;;
    *'UNREADABLE|metadata unavailable'* | 'UNREADABLE|root|metadata unavailable')
      printf 'FAIL|isolation: the real bootstrap tree could not be read, so it was not verified (not reported as unchanged)\n'
      ;;
    *'UNREADABLE (metadata compared)'*)
      printf 'PASS|isolation: the observable real bootstrap tree matched in path, type, mode, owner, size and mtime; one or more entries could not be read or listed, so content was NOT verified (UNREADABLE (metadata compared))\n'
      ;;
    *)
      printf 'PASS|isolation: the real bootstrap tree is unchanged (recursive path/type/mode/owner/size/mtime fingerprint and content digest)\n'
      ;;
  esac
}

# snapshot_state prints a deterministic listing of every directory a case may
# touch, with mode, size and mtime, so "nothing was created or modified" is
# checkable instead of asserted.
snapshot_state() {
  local root
  for root in "$FAKE/repo" "$FAKE/tmp" "$FAKE/home" "$FAKE/state" "$FAKE/run"; do
    if [[ -e "$root" ]]; then
      (cd "$root" && find . -mindepth 1 -printf "%p|%y|%m|%s|%T@\n" 2>/dev/null | sort | sed "s|^|$root|")
    fi
  done
}

FOREIGN_OWNER_PATH=""

write_fake_docker() {
  cat >"$FAKE/bin/docker" <<'SH'
#!/usr/bin/env bash
# Fake Docker CLI and Compose provider.
#
# It records every invocation and renders `compose config` with Compose's
# precedence for ${VAR:-default} plus --env-file: a set process value wins, an
# empty one takes the project default, and the env file is consulted only when
# the process does not set the variable. FAKE_RENDER_SOURCE overrides the answer
# so a deliberately wrong render can be tested.
set -euo pipefail
printf 'docker %s\n' "$*" >>"${IBEX_TEST_ARGV_LOG:?}"
printf 'docker-env IBEX_V1_BOOTSTRAP_DIR=%s\n' "${IBEX_V1_BOOTSTRAP_DIR-<unset>}" >>"${IBEX_TEST_ARGV_LOG:?}"
printf 'docker-path %s\n' "${PATH-<unset>}" >>"${IBEX_TEST_ARGV_LOG:?}"
if [[ "${1:-}" == "info" ]]; then
  echo true
  exit 0
fi
if [[ "${1:-}" != "compose" ]]; then
  echo "fake docker: unsupported: ${1:-}" >&2
  exit 1
fi
shift
file="" envfile="" command="" token=""
while (( $# )); do
  case "$1" in
    -f) file="$2"; shift 2 ;;
    --env-file)
      envfile="$2"
      # Record the bytes the provider reads, because dev-tool removes the
      # interpolation file on exit: a test can then assert the file's content
      # instead of only its path. A multi-line file becomes several log lines,
      # so an exact whole-line match is also a one-line assertion.
      if [[ -f "$2" ]]; then
        printf 'docker-envfile %s\n' "$(cat -- "$2")" >>"${IBEX_TEST_ARGV_LOG:?}"
        # Compose gives the last --env-file precedence. Track the effective
        # token so a test can prove the extra file overrides the profile .env.
        tok="$(python3 "$IBEX_TEST_DOTENV" IBEX_MEMORY_API_TOKEN <"$2" 2>/dev/null || true)"
        if [[ -n "$tok" ]]; then token="$tok"; fi
      fi
      shift 2
      ;;
    -p | --project-name) shift 2 ;;
    *) command="$1"; shift; break ;;
  esac
done

printf 'docker-envfile-token %s\n' "${token:-<unset>}" >>"${IBEX_TEST_ARGV_LOG:?}"
# Compose gives a set process value precedence over every --env-file. Record
# the token the provider would actually receive so a test can prove an
# inherited export does not shadow the private org-B env file.
if [[ -n "${IBEX_MEMORY_API_TOKEN+x}" ]]; then
  printf 'docker-effective-token %s\n' "${IBEX_MEMORY_API_TOKEN:-<empty>}" >>"${IBEX_TEST_ARGV_LOG:?}"
else
  printf 'docker-effective-token %s\n' "${token:-<unset>}" >>"${IBEX_TEST_ARGV_LOG:?}"
fi

# mount_literal prints the value Compose interpolates before it parses the short
# syntax: a set process value wins even when empty (empty means the compose
# file's ./bootstrap wins through :-), the last --env-file is consulted only when
# the process does not set the variable, and otherwise the compose file's own
# ./bootstrap is used.
mount_literal() {
  local from_file=""
  if [[ -z "${IBEX_V1_BOOTSTRAP_DIR+set}" && -n "$envfile" && -f "$envfile" ]]; then
    from_file="$(python3 "$IBEX_TEST_DOTENV" IBEX_V1_BOOTSTRAP_DIR <"$envfile")"
  fi
  if [[ -n "${IBEX_V1_BOOTSTRAP_DIR+set}" ]]; then
    printf '%s\n' "${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap}"
  else
    printf '%s\n' "${from_file:-./bootstrap}"
  fi
}

# mount_source prints the source Compose renders from that literal. An absolute
# literal is rendered unchanged; a relative one is resolved against the compose
# file's directory. Resolution happens after parsing, so a ':' in the checkout
# path survives here, while a ':' in the literal is rejected by
# reject_mount_source before this runs.
mount_source() {
  local literal project
  literal="$(mount_literal)"
  project="$(cd "$(dirname "$file")" && pwd)"
  case "$literal" in
    /*) printf '%s\n' "$literal" ;;
    *) printf '%s\n' "$project/${literal#./}" ;;
  esac
}

# reject_mount_source VALUE exits 1 with the message Compose gives when
# VALUE:/run/ibex:Z does not parse as the short-syntax mount the profile uses: a
# value with ':' splits the spec ("too many colons"), and a value Compose does
# not treat as a path becomes a named volume ("undefined volume"). Compose
# parses the spec for `down` and `stop` as well as for `up` (v5.3.1), so a stub
# that accepted any string here would let a case pass while the real provider
# rejects the teardown.
reject_mount_source() {
  local source_value="$1"
  if [[ "$source_value" == *:* ]]; then
    echo "invalid spec: $source_value:/run/ibex:Z: too many colons" >&2
    exit 1
  fi
  case "$source_value" in
    /* | . | .. | ./* | ../* | '~' | '~/'*) ;;
    *)
      echo "service \"bootstrap\" refers to undefined volume $source_value: invalid compose project" >&2
      exit 1
      ;;
  esac
}

case "$command" in
  version)
    echo 'fake compose 0.0'
    exit 0
    ;;
  config)
    yaml_only=0
    if [[ -e "$(dirname "$0")/compose-yaml-only" ]]; then
      yaml_only=1
    fi
    format=yaml
    if (( ! yaml_only )); then
      for arg in "$@"; do
        if [[ "$arg" == "json" ]]; then
          format=json
        fi
      done
    fi
    if [[ -n "${FAKE_COMPOSE_CONFIG_JSON:-}" ]]; then
      printf '%s\n' "$FAKE_COMPOSE_CONFIG_JSON"
      exit 0
    fi
    reject_mount_source "$(mount_literal)"
    source_value="$(mount_source)"
    source_value="${FAKE_RENDER_SOURCE:-$source_value}"
    if (( yaml_only )); then
      cat <<'YAML'
name: ibex-fake
services:
  proxy:
    build:
      context: .
YAML
      exit 0
    fi
    if [[ "$format" == "json" ]]; then
      python3 - "$source_value" <<'PY'
import json
import sys

print(json.dumps({"services": {"bootstrap": {"volumes": [
    {"type": "bind", "source": sys.argv[1], "target": "/run/ibex", "bind": {"selinux": "Z"}}
]}}}))
PY
    else
      cat <<YAML
name: ibex-fake
services:
  bootstrap:
    image: busybox:1.36
    volumes:
      - type: bind
        source: $source_value
        target: /run/ibex
        bind:
          selinux: Z
YAML
    fi
    exit 0
    ;;
  build | up | run | logs)
    exit 0
    ;;
  ps)
    if [[ "${FAKE_PS_FAIL:-0}" == 1 ]]; then
      exit 1
    fi
    if [[ "$*" == *--all* || "$*" == *" -a "* || "$*" == *" -aq"* ]]; then
      printf '%s\n' "${FAKE_PS_ALL:-}"
    else
      printf '%s\n' "${FAKE_PS_RUNNING:-}"
    fi
    exit 0
    ;;
  exec)
    if [[ "${FAKE_EXEC_FAIL:-0}" == 1 ]]; then
      exit 1
    fi
    # The journey and dev-tool read the container's effective PG settings. A
    # harness value proves the query path does not trust .env. The two id
    # lookups answer with UUIDs so `v1 ids` can be tested end to end.
    if [[ "$*" == *POSTGRES_USER* && "$*" == *printf* ]]; then
      if [[ "${FAKE_PG_EMPTY:-0}" == 1 ]]; then
        printf '\n'
      else
        printf '%s\t%s\n' "${FAKE_PG_USER:-ibex}" "${FAKE_PG_DB:-ibex}"
      fi
    elif [[ "$*" == *"FROM ibex_core.organizations"* ]]; then
      printf '%s\n' "${FAKE_ORG_ID:-11111111-1111-4111-8111-111111111111}"
    elif [[ "$*" == *"FROM ibex_core.agents"* ]]; then
      printf '%s\n' "${FAKE_AGENT_ID:-22222222-2222-4222-8222-222222222222}"
    fi
    exit 0
    ;;
  down | stop)
    # Teardown parses the same mount spec, so forwarding a value the real
    # provider rejects fails here the way it fails in Compose instead of passing.
    reject_mount_source "$(mount_literal)"
    exit 0
    ;;
  *)
    echo "fake compose: unsupported command $command" >&2
    exit 1
    ;;
esac
SH
  chmod +x "$FAKE/bin/docker"
}

write_fake_podman() {
  cat >"$FAKE/bin/podman" <<'SH'
#!/usr/bin/env bash
# Fake podman. It records the variable it actually received, so a test can prove
# the value arrived in the engine's environment rather than only in an argument.
set -euo pipefail
printf 'podman %s\n' "$*" >>"${IBEX_TEST_ARGV_LOG:?}"
printf 'podman-env IBEX_V1_BOOTSTRAP_DIR=%s\n' "${IBEX_V1_BOOTSTRAP_DIR-<unset>}" >>"${IBEX_TEST_ARGV_LOG:?}"
case "${1:-}" in
  compose)
    if [[ -e "$(dirname "$0")/podman-no-compose-version" && "${2:-}" == "version" ]]; then
      exit 1
    fi
    shift
    exec "$(dirname "$0")/docker" compose "$@"
    ;;
  info)
    echo false
    exit 0
    ;;
  run)
    # Only the PAT reader's protected fallback invokes `podman run` directly;
    # Compose commands are forwarded to the docker fake above. Printing the
    # token proves the fallback read is the path that produced the value.
    printf 'rootful-fallback-token\n'
    exit 0
    ;;
  *)
    echo "fake podman: unsupported: $*" >&2
    exit 1
    ;;
esac
SH
  chmod +x "$FAKE/bin/podman"
}

write_fake_podman_compose() {
  cat >"$FAKE/bin/podman-compose" <<'SH'
#!/usr/bin/env bash
# Standalone podman-compose prints YAML config and ignores --format json. It is
# enough for the image-plan contract: the plan must synthesize the project
# prefixed build image with the provider's effective separator. It records the
# env-file path, mode and parsed contents the provider would read, since
# dev-tool removes a merged temp file on exit.
set -euo pipefail
printf 'podman-compose %s\n' "$*" >>"${IBEX_TEST_ARGV_LOG:?}"
env_files=()
command=""
while (( $# )); do
  case "$1" in
    --env-file)
      env_files+=("$2")
      shift 2 ;;
    -f | --file | -p | --project-name | --project-directory | --profile | --ansi | --log-level)
      shift 2 ;;
    -*)
      shift ;;
    *)
      command="$1"; shift; break ;;
  esac
done
if (( ${#env_files[@]} > 0 )); then
  effective="${env_files[${#env_files[@]} - 1]}"
  printf 'podman-compose-envfile-count %s\n' "${#env_files[@]}" >>"${IBEX_TEST_ARGV_LOG:?}"
  printf 'podman-compose-envfile-path %s\n' "$effective" >>"${IBEX_TEST_ARGV_LOG:?}"
  if [[ -f "$effective" ]]; then
    printf 'podman-compose-envfile-mode %s\n' "$(stat -c %a -- "$effective" 2>/dev/null || echo absent)" >>"${IBEX_TEST_ARGV_LOG:?}"
    printf 'podman-compose-envfile-begin\n' >>"${IBEX_TEST_ARGV_LOG:?}"
    cat -- "$effective" >>"${IBEX_TEST_ARGV_LOG:?}"
    printf 'podman-compose-envfile-end\n' >>"${IBEX_TEST_ARGV_LOG:?}"
    tok="$(python3 "$IBEX_TEST_DOTENV" IBEX_MEMORY_API_TOKEN <"$effective" 2>/dev/null || true)"
    printf 'podman-compose-envfile-token %s\n' "${tok:-<unset>}" >>"${IBEX_TEST_ARGV_LOG:?}"
    boot="$(python3 "$IBEX_TEST_DOTENV" IBEX_V1_BOOTSTRAP_DIR <"$effective" 2>/dev/null || true)"
    printf 'podman-compose-envfile-bootstrap %s\n' "${boot:-<unset>}" >>"${IBEX_TEST_ARGV_LOG:?}"
  fi
fi
case "$command" in
  config)
    if [[ " $* " == *" --format json "* ]]; then
      echo 'podman-compose config: unrecognized arguments: --format json' >&2
      exit 1
    fi
    if [[ -e "$(dirname "$0")/podman-compose-bootstrap-service" ]]; then
      cat <<YAML
name: ibex-fake
services:
  proxy:
    build:
      context: .
  bootstrap:
    image: busybox:1.36
    volumes:
      - type: bind
        source: ${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap}
        target: /run/ibex
YAML
    else
      cat <<'YAML'
name: ibex-fake
services:
  proxy:
    build:
      context: .
YAML
    fi
    ;;
  *)
    exit 0
    ;;
esac
SH
  chmod +x "$FAKE/bin/podman-compose"
}

write_fake_sudo() {
  cat >"$FAKE/bin/sudo" <<'SH'
#!/usr/bin/env bash
# Fake `sudo -n`. Like the real thing, it drops the environment: only PATH, HOME,
# TMPDIR and the harness log variable survive. A value can therefore reach the
# engine only through the explicit `env VAR=value` argument dev-tool adds, which
# is exactly what the rootful transport test asserts.
set -euo pipefail
printf 'sudo %s\n' "$*" >>"${IBEX_TEST_ARGV_LOG:?}"
if [[ "${1:-}" != "-n" ]]; then
  echo 'fake sudo: expected -n' >&2
  exit 1
fi
shift
# IBEX_TEST_DOTENV is harness plumbing for the fake provider, not a product
# variable: IBEX_V1_BOOTSTRAP_DIR is deliberately not among them, so it can only
# arrive through the explicit `env VAR=value` argument.
exec env -i "PATH=$PATH" "HOME=$HOME" "TMPDIR=${TMPDIR:-}" "IBEX_TEST_ARGV_LOG=${IBEX_TEST_ARGV_LOG:?}" \
  "IBEX_TEST_DOTENV=${IBEX_TEST_DOTENV:?}" "$@"
SH
  chmod +x "$FAKE/bin/sudo"
}

new_case() {
  local name="$1"
  FAKE="$WORK/$name"
  rm -rf "$FAKE"
  mkdir -p "$FAKE/repo/infra/scripts/lib" "$FAKE/repo/infra/compose/v1-single-node" \
    "$FAKE/bin" "$FAKE/home" "$FAKE/state" "$FAKE/run" "$FAKE/tmp"
  cp "$ROOT_DIR/infra/scripts/dev-tool.sh" "$FAKE/repo/infra/scripts/dev-tool.sh"
  cp "$ROOT_DIR/infra/scripts/lib/dotenv.py" "$FAKE/repo/infra/scripts/lib/dotenv.py"
  cp "$ROOT_DIR/infra/scripts/lib/v1-bootstrap-dir.sh" "$FAKE/repo/infra/scripts/lib/v1-bootstrap-dir.sh"
  cp "$ROOT_DIR/infra/scripts/lib/compose_image_plan.py" "$FAKE/repo/infra/scripts/lib/compose_image_plan.py"
  cp "$ROOT_DIR/infra/tool-versions.conf" "$FAKE/repo/infra/tool-versions.conf"
  printf 'IBEX_EDGE_PORT=8443\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
  # The same interpolation the profile uses, small enough for the real provider to
  # render in the live cases.
  cat >"$FAKE/repo/infra/compose/v1-single-node/compose.yml" <<'YAML'
services:
  bootstrap:
    image: busybox:1.36
    volumes:
      - ${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap}:/run/ibex:Z
YAML
  write_fake_docker
  write_fake_podman
  write_fake_sudo
  unset IBEX_V1_BOOTSTRAP_DIR IBEX_PODMAN_SUDO IBEX_CONTAINER_CLI FAKE_RENDER_SOURCE \
    V1_BOOTSTRAP_MODE TEST_V1_SKIP_BUILD IBEX_COMPOSE_EXTRA_ENV_FILE FAKE_PG_USER \
    FAKE_PG_DB FAKE_PS_ALL FAKE_PS_RUNNING FAKE_COMPOSE_CONFIG_JSON FAKE_PS_FAIL \
    FAKE_EXEC_FAIL FAKE_PG_EMPTY IBEX_MEMORY_API_TOKEN PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT \
    PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT
  OMIT_HOME=0
  PROVIDER=docker
  DEV_TOOL_PATH="$FAKE/repo/infra/scripts/dev-tool.sh"
  DEV_TOOL_SCRIPT=""
  DEFAULT_DIR="$FAKE/repo/infra/compose/v1-single-node/bootstrap"
}

# dev_tool runs the fake checkout's dev-tool with an explicit environment. The
# override is forwarded deliberately, including "unset", so a case can never
# inherit the caller's shell value by accident. HOME is forwarded unless
# OMIT_HOME=1, which drops it so a unit that configures only XDG_STATE_HOME or
# TMPDIR can be exercised (the `-u` must precede every assignment).
dev_tool() {
  # Unset ambient routing first, then pin a project name unique to this run, so
  # a case can neither join an existing Compose project nor create one under a
  # shared name. Options must precede assignments for env(1).
  # `-u V1_BOOTSTRAP_LIB_ROOT` pins the library root: the library prefers an
  # exported value over the checkout it sits in, so a developer's export would
  # resolve the copied dev-tool against the real repository and the case would
  # operate on the real bootstrap directory. Dropping it lets the copy under test
  # derive its own root from its location, which is what a run without the export
  # does - including a case that symlinks or moves the copy. The pin is asserted
  # by the `lib root` case below.
  local -a env_args=(-u COMPOSE_PROJECT_NAME -u DOCKER_HOST -u DOCKER_CONTEXT
    -u CONTAINER_HOST -u CONTAINER_CONNECTION -u PODMAN_HOST -u PODMAN_CONNECTION
    -u V1_BOOTSTRAP_LIB_ROOT -u IBEX_CONTAINER_CLI)
  local -a assignments=()
  if [[ -z "${IBEX_V1_BOOTSTRAP_DIR+set}" ]]; then
    env_args+=(-u IBEX_V1_BOOTSTRAP_DIR)
  fi
  if [[ "${OMIT_HOME:-0}" == 1 ]]; then
    env_args+=(-u HOME)
  else
    assignments+=("HOME=$FAKE/home")
  fi
  assignments+=(
    "PATH=$FAKE/bin:$PATH"
    # Pin the build switch: IBEX_V1_SKIP_BUILD is a product variable, and a
    # developer's export must not decide whether `v1 up` builds. The build-order
    # case exports it and asserts the build still ran, which is what makes this
    # pin load-bearing rather than cosmetic. TEST_V1_SKIP_BUILD is suite-internal:
    # new_case unsets it, so only a call site can set it.
    "IBEX_V1_SKIP_BUILD=${TEST_V1_SKIP_BUILD:-0}"
    "COMPOSE_PROJECT_NAME=$IBEX_TEST_COMPOSE_PROJECT"
    "XDG_STATE_HOME=$FAKE/state"
    "XDG_RUNTIME_DIR=$FAKE/run"
    "TMPDIR=$FAKE/tmp"
    "IBEX_TEST_ARGV_LOG=$FAKE/argv.log"
    "IBEX_TEST_DOTENV=$FAKE/repo/infra/scripts/lib/dotenv.py"
    "PROVIDER=${PROVIDER:-docker}"
    "IBEX_RUNTIME=${PROVIDER:-docker}"
  )
  if [[ -n "${IBEX_V1_BOOTSTRAP_DIR+set}" ]]; then
    assignments+=("IBEX_V1_BOOTSTRAP_DIR=$IBEX_V1_BOOTSTRAP_DIR")
  fi
  if [[ -n "${IBEX_PODMAN_SUDO+set}" ]]; then
    assignments+=("IBEX_PODMAN_SUDO=$IBEX_PODMAN_SUDO")
  fi
  # The explicit engine override is forwarded the same way, so only a case that
  # sets it sees it and an ambient export cannot decide another case's engine.
  if [[ -n "${IBEX_CONTAINER_CLI+set}" ]]; then
    assignments+=("IBEX_CONTAINER_CLI=$IBEX_CONTAINER_CLI")
  fi
  if [[ -n "${FAKE_RENDER_SOURCE+set}" ]]; then
    assignments+=("FAKE_RENDER_SOURCE=$FAKE_RENDER_SOURCE")
  fi
  if [[ -n "${V1_BOOTSTRAP_MODE+set}" ]]; then
    assignments+=("V1_BOOTSTRAP_MODE=$V1_BOOTSTRAP_MODE")
  fi
  if [[ -n "${IBEX_COMPOSE_EXTRA_ENV_FILE+set}" ]]; then
    assignments+=("IBEX_COMPOSE_EXTRA_ENV_FILE=$IBEX_COMPOSE_EXTRA_ENV_FILE")
  fi
  if [[ -n "${FAKE_PG_USER+set}" ]]; then
    assignments+=("FAKE_PG_USER=$FAKE_PG_USER")
  fi
  if [[ -n "${FAKE_PG_DB+set}" ]]; then
    assignments+=("FAKE_PG_DB=$FAKE_PG_DB")
  fi
  if [[ -n "${FAKE_PS_ALL+set}" ]]; then
    assignments+=("FAKE_PS_ALL=$FAKE_PS_ALL")
  fi
  if [[ -n "${FAKE_PS_RUNNING+set}" ]]; then
    assignments+=("FAKE_PS_RUNNING=$FAKE_PS_RUNNING")
  fi
  if [[ -n "${FAKE_COMPOSE_CONFIG_JSON+set}" ]]; then
    assignments+=("FAKE_COMPOSE_CONFIG_JSON=$FAKE_COMPOSE_CONFIG_JSON")
  fi
  if [[ -n "${FAKE_PS_FAIL+set}" ]]; then
    assignments+=("FAKE_PS_FAIL=$FAKE_PS_FAIL")
  fi
  if [[ -n "${FAKE_EXEC_FAIL+set}" ]]; then
    assignments+=("FAKE_EXEC_FAIL=$FAKE_EXEC_FAIL")
  fi
  if [[ -n "${FAKE_PG_EMPTY+set}" ]]; then
    assignments+=("FAKE_PG_EMPTY=$FAKE_PG_EMPTY")
  fi
  env "${env_args[@]}" "${assignments[@]}" bash "${DEV_TOOL_SCRIPT:-$DEV_TOOL_PATH}" "$@"
}

# log_line_matches NEEDLE... succeeds when one logged line contains every needle.
log_line_matches() {
  python3 - "$FAKE/argv.log" "$@" <<'PY'
import sys

path, needles = sys.argv[1], sys.argv[2:]
try:
    with open(path, encoding="utf-8", errors="replace") as handle:
        lines = handle.readlines()
except OSError:
    sys.exit(1)
sys.exit(0 if any(all(needle in line for needle in needles) for line in lines) else 1)
PY
}

expect_mode() {
  local path="$1" mode
  mode="$("$REAL_STAT" -c %a -- "$path" 2>/dev/null)" || return 1
  [[ "$mode" == "700" ]]
}

real_bootstrap_before="$(credential_fingerprint "$REAL_BOOTSTRAP")"

# The fingerprint is load-bearing. Prove it detects a same-length rewrite that
# the previous mode/owner/size/second-resolution-mtime tuple cannot see, and a
# mode change. The mtime is restored to the captured second so the legacy tuple
# is genuinely blind to the rewrite rather than accidentally noticing it.
fingerprint_probe="$WORK/fingerprint-probe"
rm -rf "$fingerprint_probe"
mkdir -m 0700 "$fingerprint_probe"
printf 'AAAA' >"$fingerprint_probe/bootstrap.pat"
chmod 0600 "$fingerprint_probe/bootstrap.pat"
fingerprint_before="$(credential_fingerprint "$fingerprint_probe")"
legacy_before="$("$REAL_STAT" -c '%a %u %s %Y' -- "$fingerprint_probe/bootstrap.pat")"
legacy_epoch="$("$REAL_STAT" -c %Y -- "$fingerprint_probe/bootstrap.pat")"
printf 'BBBB' >"$fingerprint_probe/bootstrap.pat"
touch -m -d "@$legacy_epoch" -- "$fingerprint_probe/bootstrap.pat"
fingerprint_after_rewrite="$(credential_fingerprint "$fingerprint_probe")"
legacy_after_rewrite="$("$REAL_STAT" -c '%a %u %s %Y' -- "$fingerprint_probe/bootstrap.pat")"
if [[ "$fingerprint_before" != "$fingerprint_after_rewrite" ]]; then
  pass 'credential fingerprint: a same-length content rewrite of bootstrap.pat is detected'
else
  fail 'credential fingerprint: a same-length content rewrite was not detected'
fi
if [[ "$legacy_before" == "$legacy_after_rewrite" ]]; then
  pass 'credential fingerprint: the previous mode/owner/size/mtime tuple misses that rewrite'
else
  fail "credential fingerprint: the previous tuple unexpectedly detected the rewrite; the probe is not proving the gap ($legacy_before -> $legacy_after_rewrite)"
fi
chmod 0400 "$fingerprint_probe/bootstrap.pat"
fingerprint_after_mode="$(credential_fingerprint "$fingerprint_probe")"
if [[ "$fingerprint_after_rewrite" != "$fingerprint_after_mode" ]]; then
  pass 'credential fingerprint: a mode change of bootstrap.pat is detected'
else
  fail 'credential fingerprint: a mode change of bootstrap.pat was not detected'
fi

# An unreadable credential must not be reported as an unverified failure: a
# rootful install leaves bootstrap.pat unreadable to the operator, and comparing
# nothing would red a tree nobody touched. Path, type, mode, owner, size and
# mtime remain observable, so they are compared and the marker says content was
# not verified. The fixture lives under WORK; a host running the suite as root
# cannot create a file root cannot read, so the same program runs as uid 65534
# there and WORK is made traversable for that probe only.
unreadable_probe="$WORK/unreadable-probe"
rm -rf "$unreadable_probe"
mkdir -m 0755 "$unreadable_probe"
printf 'AAAA' >"$unreadable_probe/bootstrap.pat"
chmod 000 "$unreadable_probe/bootstrap.pat"
fingerprint_program="$(credential_fingerprint_program)"
run_unreadable_fingerprint() {
  if python3 -c 'import sys; open(sys.argv[1], "rb").read(1)' "$unreadable_probe/bootstrap.pat" 2>/dev/null; then
    if [[ "$(id -u)" == "0" ]] && command -v setpriv >/dev/null 2>&1; then
      chmod 0711 "$WORK"
      setpriv --reuid=65534 --regid=65534 --clear-groups \
        python3 - "$unreadable_probe" <<<"$fingerprint_program"
    else
      return 1
    fi
  else
    python3 - "$unreadable_probe" <<<"$fingerprint_program"
  fi
}
unreadable_before="$(run_unreadable_fingerprint)" && unreadable_rc=0 || unreadable_rc=$?
if (( unreadable_rc != 0 )); then
  fail 'credential fingerprint: could not stage an unreadable credential on this host'
elif ! grep -Eq '^bootstrap\.pat\|file\|[0-7]{4}\|[0-9]+\|[0-9]+\|[0-9]+\|UNREADABLE \(metadata compared\)$' <<<"$unreadable_before"; then
  fail "credential fingerprint: an unreadable file was not reported as UNREADABLE (metadata compared): $unreadable_before"
else
  pass 'credential fingerprint: an unreadable bootstrap.pat is reported as UNREADABLE (metadata compared) with owner, size and mtime'
fi
unreadable_again_rc=0
unreadable_again="$(run_unreadable_fingerprint)" || unreadable_again_rc=$?
if (( unreadable_again_rc != 0 )); then
  fail 'credential fingerprint: could not re-read the untouched unreadable credential'
elif [[ -z "$unreadable_again" ]]; then
  fail 'credential fingerprint: the untouched unreadable credential produced an empty fingerprint'
elif [[ "$unreadable_before" == "$unreadable_again" ]]; then
  pass 'credential fingerprint: an untouched unreadable credential compares equal'
else
  fail "credential fingerprint: two reads of the same unreadable credential differ: $unreadable_before vs $unreadable_again"
fi
# 0200 is write-only: the owner cannot read it, so the fingerprint program takes
# the UNREADABLE (metadata compared) path. 0400 is wrong here -- on a non-root run
# the owner *can* read it, run_unreadable_fingerprint then returns 1 with no
# output, and a `|| true` plus a comparison against the empty string reported a
# metadata change that had never been observed. The capture must now succeed and
# be non-empty, and the result must carry the UNREADABLE marker, before the two
# readings are compared.
chmod 0200 "$unreadable_probe/bootstrap.pat"
unreadable_changed_rc=0
unreadable_changed="$(run_unreadable_fingerprint)" || unreadable_changed_rc=$?
if (( unreadable_changed_rc != 0 )); then
  fail 'credential fingerprint: could not fingerprint the mode-changed unreadable credential'
elif [[ -z "$unreadable_changed" ]]; then
  fail 'credential fingerprint: the mode-changed unreadable credential produced an empty fingerprint'
elif ! grep -Eq '^bootstrap\.pat\|file\|[0-7]{4}\|[0-9]+\|[0-9]+\|[0-9]+\|UNREADABLE \(metadata compared\)$' <<<"$unreadable_changed"; then
  fail "credential fingerprint: the mode-changed fixture was readable, so the metadata-compared path was not exercised: $unreadable_changed"
elif [[ "$unreadable_before" != "$unreadable_changed" ]]; then
  pass 'credential fingerprint: a metadata change to an unreadable credential is detected without reading content'
else
  fail 'credential fingerprint: a mode change to an unreadable credential was not detected'
fi
verdict="$(isolation_verdict "$unreadable_before" "$unreadable_before")"
if [[ "$verdict" == PASS\|* && "$verdict" == *'content was NOT verified'* && "$verdict" == *'mode, owner, size and mtime'* ]]; then
  pass 'isolation verdict: an unreadable tree whose metadata matches passes and says content was not verified'
else
  fail "isolation verdict: an unreadable tree whose metadata matched was not reported as content-unverified: $verdict"
fi
verdict_changed="$(isolation_verdict "$unreadable_before" "$unreadable_changed")"
if [[ "$verdict_changed" == FAIL\|* ]]; then
  pass 'isolation verdict: a metadata difference is still a hard failure'
else
  fail "isolation verdict: a metadata difference was not a hard failure: $verdict_changed"
fi
verdict_unknown="$(isolation_verdict 'UNREADABLE|root|metadata unavailable' 'UNREADABLE|root|metadata unavailable')"
if [[ "$verdict_unknown" == FAIL\|* ]]; then
  pass 'isolation verdict: a tree whose metadata could not be read is not reported as unchanged'
else
  fail "isolation verdict: an unreadable-metadata tree was not reported as unverified: $verdict_unknown"
fi

# --- default resolution -----------------------------------------------------

new_case default
if dir="$(dev_tool v1 bootstrap-dir)"; then
  if [[ "$dir" == "$DEFAULT_DIR" ]]; then
    pass 'default: an unset override resolves to the profile default'
  else
    fail "default: resolved $dir, expected $DEFAULT_DIR"
  fi
else
  fail 'default: v1 bootstrap-dir refused an unset override'
fi
# Inspection plans the directory and only a start creates it, after its render
# check. Both halves are asserted: a command that created it here would build it
# before the check that is supposed to gate creation.
if [[ ! -e "$DEFAULT_DIR" ]]; then
  pass 'default: inspection plans the profile default without creating it'
else
  fail 'default: v1 bootstrap-dir created the profile default'
fi
if dev_tool v1 up --no-build >/dev/null 2>&1 && expect_mode "$DEFAULT_DIR"; then
  pass 'default: a start creates the profile default 0700'
else
  fail "default: a start did not create the profile default 0700 ($("$REAL_STAT" -c %a -- "$DEFAULT_DIR" 2>/dev/null))"
fi
if rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$DEFAULT_DIR" ]]; then
  pass 'default: the rendered bind source equals the resolved value'
else
  fail "default: rendered bind source '${rendered:-}' does not equal $DEFAULT_DIR"
fi
if grep -q '^IBEX_V1_BOOTSTRAP_DIR=' "$ROOT_DIR/infra/compose/v1-single-node/.env.example"; then
  fail 'default: .env.example assigns IBEX_V1_BOOTSTRAP_DIR; the ordinary profile must not set it'
else
  pass 'default: the tracked .env.example carries no IBEX_V1_BOOTSTRAP_DIR assignment'
fi

# The suite pins the library root, because the library prefers an exported
# V1_BOOTSTRAP_LIB_ROOT over the checkout it sits in. Without the pin, a
# developer's export would resolve the copied dev-tool against the real
# repository and every case would operate on the real bootstrap directory. A
# decoy root with its own env file proves the pin: without it the resolver would
# answer with the decoy's env-file value, and with it the answer is the fake
# checkout's default.
new_case lib-root-pinned
decoy_root="$FAKE/decoy-root"
mkdir -p "$decoy_root/infra/compose/v1-single-node"
printf 'IBEX_V1_BOOTSTRAP_DIR=%s\n' "$FAKE/tmp/decoy-env-boot" >"$decoy_root/infra/compose/v1-single-node/.env"
if dir="$(V1_BOOTSTRAP_LIB_ROOT="$decoy_root" dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$DEFAULT_DIR" ]]; then
  pass 'lib root: an exported V1_BOOTSTRAP_LIB_ROOT does not replace the root the suite pinned'
else
  fail "lib root: resolved '${dir:-}' with V1_BOOTSTRAP_LIB_ROOT=$decoy_root exported, expected the pinned $DEFAULT_DIR"
fi
if [[ ! -e "$FAKE/tmp/decoy-env-boot" ]]; then
  pass 'lib root: the decoy root the invoking shell exported was neither resolved nor created'
else
  fail 'lib root: the decoy root was resolved and created'
fi

# A regular file at the profile default path is not a directory the mount could
# use. Planning reported it as usable, so `bootstrap-dir` announced a value a
# start would refuse, and the refusal arrived only after the value had been
# printed. The check now names what it found, before mkdir or chmod runs.
new_case default-leaf-file
mkdir -p "$(dirname "$DEFAULT_DIR")"
printf 'not a directory\n' >"$DEFAULT_DIR"
default_file_before="$("$REAL_STAT" -c '%F %a %u %s %Y' -- "$DEFAULT_DIR")"
if output="$(dev_tool v1 bootstrap-dir 2>&1)"; then
  fail 'default leaf file: inspection reported a regular file at the default path as usable'
elif [[ "$output" != *'regular file'* || "$output" != *"$DEFAULT_DIR"* ]]; then
  fail "default leaf file: the refusal does not name the file and its path: $output"
elif [[ "$("$REAL_STAT" -c '%F %a %u %s %Y' -- "$DEFAULT_DIR")" != "$default_file_before" ]]; then
  fail 'default leaf file: the refusal changed the file it refused'
else
  pass 'default leaf file: inspection refuses a regular file at the default path, names it, and changes nothing'
fi
if output="$(dev_tool v1 up --no-build 2>&1)"; then
  fail 'default leaf file: a start accepted the regular file at the default path'
elif [[ "$output" != *'regular file'* ]]; then
  fail "default leaf file: the start refusal does not say what was found: $output"
elif [[ "$("$REAL_STAT" -c '%F %a %u %s %Y' -- "$DEFAULT_DIR")" != "$default_file_before" ]]; then
  fail 'default leaf file: the refused start replaced or modified the file'
else
  pass 'default leaf file: a start refuses it too, before replacing it'
fi

# The default keeps the legacy behaviour: a checkout reached through a symlinked
# ancestor (a symlinked HOME, a bind-mounted home, a symlinked worktree) is not
# refused, and an existing default directory is tightened rather than rejected.
new_case default-symlink-ancestor
ln -s "$FAKE/repo" "$FAKE/checkout-link"
DEV_TOOL_PATH="$FAKE/checkout-link/infra/scripts/dev-tool.sh"
DEFAULT_DIR="$FAKE/checkout-link/infra/compose/v1-single-node/bootstrap"
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$DEFAULT_DIR" ]]; then
  pass 'default: a checkout reached through a symlinked ancestor is accepted'
else
  fail "default symlink: resolved '${dir:-}', expected $DEFAULT_DIR"
fi
if dev_tool v1 up --no-build >/dev/null 2>&1 && expect_mode "$DEFAULT_DIR"; then
  pass 'default symlink: a start creates the directory 0700 through the symlinked path'
else
  fail 'default symlink: a start did not create the directory 0700'
fi
if rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$DEFAULT_DIR" ]]; then
  pass 'default symlink: the rendered bind source keeps the symlinked path'
else
  fail "default symlink: rendered '${rendered:-}', expected $DEFAULT_DIR"
fi

# A checkout path containing ':' worked through the compose file's own
# ./bootstrap. Passing the resolved default as an absolute value put the colon
# into the mount spec, which Compose rejects as "too many colons". The default is
# now exported as an empty value, so Compose interpolates its own relative source
# and resolves the absolute path after parsing.
new_case default-colon-checkout
colon_root="$FAKE/tmp/co:lon"
mv "$FAKE/repo" "$colon_root"
DEV_TOOL_PATH="$colon_root/infra/scripts/dev-tool.sh"
DEFAULT_DIR="$colon_root/infra/compose/v1-single-node/bootstrap"
: >"$FAKE/argv.log"
if output="$(TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build 2>&1)"; then
  # The up invocation must carry an empty assignment, not the absolute default:
  # the provider records its environment immediately after the argv line.
  if python3 - "$FAKE/argv.log" <<'PY'
import sys

lines = open(sys.argv[1], encoding="utf-8").read().splitlines()
for line, following in zip(lines, lines[1:]):
    if "docker compose" in line and "up -d" in line:
        if following == "docker-env IBEX_V1_BOOTSTRAP_DIR=":
            sys.exit(0)
sys.exit(1)
PY
  then
    colon_start_empty=1
  else
    colon_start_empty=0
  fi
  if expect_mode "$DEFAULT_DIR" \
    && (( colon_start_empty )) \
    && ! grep -qF "IBEX_V1_BOOTSTRAP_DIR=$DEFAULT_DIR" "$FAKE/argv.log"; then
    pass 'colon checkout: a start reaches the provider and creates the default without putting the colon path into the mount spec'
  else
    fail "colon checkout: the start completed but the mount state was wrong (mode=$("$REAL_STAT" -c %a -- "$DEFAULT_DIR" 2>/dev/null || echo absent)): $(grep -E 'docker-env|compose' "$FAKE/argv.log" 2>/dev/null || true)"
  fi
else
  fail "colon checkout: a start on a checkout path containing ':' failed: $output"
fi

# The default keeps the form the checkout was reached by, which may be a symlinked
# ancestor, while an override is canonical. The exclusion comparison therefore has
# to canonicalise its target: an override that names the same profile directory by
# its real path is inside it even though the two strings differ. Before that fix
# the real path passed every other check (it is under HOME and canonical) and the
# directory was created.
new_case default-symlink-canonical-exclusion
mv "$FAKE/repo" "$FAKE/home/real-checkout"
ln -s "$FAKE/home/real-checkout" "$FAKE/home/checkout"
DEV_TOOL_PATH="$FAKE/home/checkout/infra/scripts/dev-tool.sh"
DEFAULT_DIR="$FAKE/home/checkout/infra/compose/v1-single-node/bootstrap"
canonical_profile_dir="$FAKE/home/real-checkout/infra/compose/v1-single-node/bootstrap"
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$DEFAULT_DIR" ]]; then
  pass 'default symlink: the profile default keeps the symlinked form'
else
  fail "default symlink: resolved '${dir:-}', expected $DEFAULT_DIR"
fi
before="$(snapshot_state)"
output="$(IBEX_V1_BOOTSTRAP_DIR="$canonical_profile_dir/private" dev_tool v1 bootstrap-dir 2>&1)" && rc=0 || rc=$?
after="$(snapshot_state)"
if (( rc == 0 )); then
  fail 'default symlink canonical exclusion: an override naming the profile directory by its real path was accepted'
elif [[ "$output" != *'lie inside, the profile bootstrap directory'* ]]; then
  fail "default symlink canonical exclusion: the refusal does not name the profile directory: $output"
elif [[ -e "$canonical_profile_dir/private" || "$before" != "$after" ]]; then
  fail 'default symlink canonical exclusion: the case tree changed'
else
  pass 'default symlink canonical exclusion: an override inside the profile directory is refused by its real path'
fi

new_case default-existing-mode
mkdir -p "$DEFAULT_DIR"
chmod 0755 "$DEFAULT_DIR"
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$DEFAULT_DIR" ]]; then
  pass 'default mode: inspection resolves an existing directory with another mode'
else
  fail "default mode: inspection resolved '${dir:-}', expected $DEFAULT_DIR"
fi
if [[ "$("$REAL_STAT" -c %a -- "$DEFAULT_DIR")" == "755" ]]; then
  pass 'default mode: inspection did not change the existing mode'
else
  fail "default mode: inspection changed the mode ($("$REAL_STAT" -c %a -- "$DEFAULT_DIR"))"
fi
if dev_tool v1 up --no-build >/dev/null 2>&1 && expect_mode "$DEFAULT_DIR"; then
  pass 'default: a start tightens an existing directory with another mode to 0700, not refused'
else
  fail "default mode: a start did not tighten the directory ($("$REAL_STAT" -c %a -- "$DEFAULT_DIR" 2>/dev/null))"
fi

# A symlink at the default leaf is refused before anything is created or
# chmod-ed. `mkdir -p` succeeds on an existing symlink and `chmod` follows it, so
# pointing the leaf at the checkout root (or /) turned the 0700 tightening into a
# chmod of that target; a review reproduced 0775 -> 0700 this way. A symlinked
# *ancestor* stays accepted (case above): only the leaf is a link the resolver
# may not operate through.
new_case default-symlink-leaf
link_target="$FAKE/tmp/default-link-target"
mkdir -p "$link_target"
chmod 0775 "$link_target"
ln -s "$link_target" "$DEFAULT_DIR"
target_mode_before="$("$REAL_STAT" -c %a -- "$link_target")"
before="$(snapshot_state)"
output="$(dev_tool v1 bootstrap-dir 2>&1)" && rc=0 || rc=$?
after="$(snapshot_state)"
target_mode_after="$("$REAL_STAT" -c %a -- "$link_target")"
if (( rc == 0 )); then
  fail 'default symlink leaf: the resolver operated through the link instead of refusing it'
elif [[ "$output" != *'symbolic link'* || "$output" != *"$DEFAULT_DIR"* ]]; then
  fail "default symlink leaf: the refusal does not name the link and its path: $output"
elif [[ "$output" != *'nothing was created or modified'* ]]; then
  fail "default symlink leaf: the refusal does not state that the filesystem is untouched: $output"
elif [[ "$target_mode_before" != "$target_mode_after" ]]; then
  fail "default symlink leaf: the link target changed mode $target_mode_before -> $target_mode_after"
elif [[ "$before" != "$after" ]]; then
  fail 'default symlink leaf: the case tree changed'
else
  pass "default symlink leaf: refused before any mutation; link target stayed $target_mode_after, filesystem unchanged"
fi

# --- PAT reads are plan-only ------------------------------------------------
#
# A read must not manufacture the directory it looks in: an absent credential
# returns the existing missing-PAT result (exit 3) and creates or chmods
# nothing, for the profile default and for an override. An existing credential
# is read without modifying it.

new_case pat-absent-default
before="$(snapshot_state)"
if output="$(dev_tool v1 bootstrap-pat 2>&1)"; then
  fail 'pat read: an absent default PAT succeeded'
else
  rc=$?
  if (( rc == 3 )) && [[ "$output" == *'no bootstrap PAT'* ]] \
    && [[ ! -e "$DEFAULT_DIR" ]] && [[ "$(snapshot_state)" == "$before" ]]; then
    pass 'pat read: an absent default PAT returns the missing result without creating the directory'
  else
    fail "pat read: absent default rc=$rc, created=$([[ -e "$DEFAULT_DIR" ]] && echo yes || echo no): $output"
  fi
fi

new_case pat-absent-override
pat_absent_override="$FAKE/state/pat-absent"
before="$(snapshot_state)"
if output="$(IBEX_V1_BOOTSTRAP_DIR="$pat_absent_override" dev_tool v1 bootstrap-pat 2>&1)"; then
  fail 'pat read: an absent override PAT succeeded'
else
  rc=$?
  if (( rc == 3 )) && [[ "$output" == *'no bootstrap PAT'* ]] \
    && [[ ! -e "$pat_absent_override" ]] && [[ "$(snapshot_state)" == "$before" ]]; then
    pass 'pat read: an absent override PAT returns the missing result without creating the directory'
  else
    fail "pat read: absent override rc=$rc, created=$([[ -e "$pat_absent_override" ]] && echo yes || echo no): $output"
  fi
fi

new_case pat-read-existing
pat_existing="$FAKE/state/pat-existing"
mkdir -m 0700 "$pat_existing"
printf 'existing-token\n' >"$pat_existing/bootstrap.pat"
chmod 0600 "$pat_existing/bootstrap.pat"
pat_fingerprint_before="$(credential_fingerprint "$pat_existing")"
before="$(snapshot_state)"
if pat="$(IBEX_V1_BOOTSTRAP_DIR="$pat_existing" dev_tool v1 bootstrap-pat 2>/dev/null)" \
  && [[ "$pat" == 'existing-token' ]] \
  && [[ "$(credential_fingerprint "$pat_existing")" == "$pat_fingerprint_before" ]] \
  && [[ "$(snapshot_state)" == "$before" ]]; then
  pass 'pat read: an existing PAT is returned and the credential tree is unmodified'
else
  fail 'pat read: existing PAT was not returned unchanged'
fi

# The protected rootful fallback reads an existing 0600 PAT through the engine
# when the operator cannot open it. The real file is write-only (0200) so the
# `-r` check fails, while a stat shim reports the 0600 mode the resolver requires
# without touching the file. The fake podman prints the token, proving that path
# ran and that nothing was rewritten.
new_case pat-rootful-fallback
pat_rootful="$FAKE/tmp/pat-rootful-fallback"
mkdir -m 0700 "$pat_rootful"
printf 'rootful-fallback-token\n' >"$pat_rootful/bootstrap.pat"
chmod 0200 "$pat_rootful/bootstrap.pat"
cat >"$FAKE/bin/stat" <<SH
#!/usr/bin/env bash
# Report the protected PAT as 0600 while the real file is write-only, so the
# reader's unreadable fallback is exercised without changing its mode.
if [[ "\${1:-}" == "-c" && "\${2:-}" == "%a" ]]; then
  for arg in "\$@"; do
    if [[ "\$arg" == "$pat_rootful/bootstrap.pat" ]]; then
      echo 600
      exit 0
    fi
  done
fi
exec "$REAL_STAT" "\$@"
SH
chmod +x "$FAKE/bin/stat"
PROVIDER=podman
before="$(snapshot_state)"
if pat="$(IBEX_V1_BOOTSTRAP_DIR="$pat_rootful" dev_tool v1 bootstrap-pat 2>/dev/null)" \
  && [[ "$pat" == 'rootful-fallback-token' ]] \
  && [[ "$(snapshot_state)" == "$before" ]]; then
  pass 'pat read: the protected rootful fallback reads through the engine without changing the credential tree'
else
  fail "pat read: protected rootful fallback returned '${pat:-}' or changed the tree"
fi

# --- named credential basename ---------------------------------------------
# The reader takes an optional basename after the shared resolver adoption, so a
# second-org PAT can be read from the same approved directory. The default stays
# bootstrap.pat, and every rejection keeps the reader on a plain file name in
# that one directory.

new_case pat-named
named_dir="$FAKE/tmp/pat-named"
mkdir -m 0700 "$named_dir"
printf 'default-token\n' >"$named_dir/bootstrap.pat"
printf 'org-b-token\n' >"$named_dir/org-b.pat"
chmod 0600 "$named_dir/bootstrap.pat" "$named_dir/org-b.pat"
if pat="$(IBEX_V1_BOOTSTRAP_DIR="$named_dir" dev_tool v1 read-pat 2>/dev/null)" \
  && [[ "$pat" == 'default-token' ]]; then
  pass 'read-pat: no argument still reads bootstrap.pat'
else
  fail "read-pat: default returned '${pat:-}'"
fi
if pat="$(IBEX_V1_BOOTSTRAP_DIR="$named_dir" dev_tool v1 read-pat org-b.pat 2>/dev/null)" \
  && [[ "$pat" == 'org-b-token' ]]; then
  pass 'read-pat: a named credential in the approved directory is returned'
else
  fail "read-pat: named returned '${pat:-}'"
fi

for bad in '../escape.pat' '/etc/passwd' 'a/b.pat' 'a\\b.pat' '.' '..'; do
  if IBEX_V1_BOOTSTRAP_DIR="$named_dir" dev_tool v1 read-pat "$bad" >/dev/null 2>&1; then
    fail "read-pat accepted a path-like name: $bad"
  fi
done
pass 'read-pat: traversal, absolute and separator names are refused'

printf 'outside-token\n' >"$FAKE/tmp/outside.pat"
chmod 0600 "$FAKE/tmp/outside.pat"
ln -s "$FAKE/tmp/outside.pat" "$named_dir/link.pat"
if output="$(IBEX_V1_BOOTSTRAP_DIR="$named_dir" dev_tool v1 read-pat link.pat 2>&1)"; then
  fail 'read-pat followed a symlink out of the approved directory'
fi
case "$output" in
  *'resolves outside the bootstrap directory'*) pass 'read-pat: a symlink escape is refused' ;;
  *) fail "read-pat: symlink escape refused without the expected message: $output" ;;
esac

chmod 0644 "$named_dir/org-b.pat"
if IBEX_V1_BOOTSTRAP_DIR="$named_dir" dev_tool v1 read-pat org-b.pat >/dev/null 2>&1; then
  fail 'read-pat accepted a named credential that is not 0600'
fi
pass 'read-pat: a named credential must be mode 0600'

# --- env-file selection -----------------------------------------------------

new_case env-file
private_env="$FAKE/tmp/from-env-file"
printf 'IBEX_V1_BOOTSTRAP_DIR=%s\n' "$private_env" >"$FAKE/repo/infra/compose/v1-single-node/.env"
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$private_env" ]]; then
  pass 'env file: an override set only in the profile env file is honoured'
else
  fail "env file: resolved '${dir:-}', expected $private_env"
fi
if dev_tool v1 up --no-build >/dev/null 2>&1 && expect_mode "$private_env"; then
  pass 'env file: a start creates the env-file directory 0700'
else
  fail 'env file: a start did not create the env-file directory 0700'
fi
if rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$private_env" ]]; then
  pass 'env file: the rendered bind source equals the resolver'
else
  fail "env file: rendered '${rendered:-}' does not equal $private_env"
fi

# --- process environment precedence ----------------------------------------

new_case shell-precedence
printf 'IBEX_V1_BOOTSTRAP_DIR=%s\n' "$FAKE/tmp/from-file" >"$FAKE/repo/infra/compose/v1-single-node/.env"
IBEX_V1_BOOTSTRAP_DIR="$FAKE/tmp/from-shell"
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$FAKE/tmp/from-shell" ]]; then
  pass 'precedence: a non-empty process value overrides the env file'
else
  fail "precedence: resolved '${dir:-}', expected $FAKE/tmp/from-shell"
fi
if [[ ! -e "$FAKE/tmp/from-file" ]]; then
  pass 'precedence: the shadowed env-file directory is never created'
else
  fail 'precedence: the shadowed env-file directory was created'
fi
if rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$FAKE/tmp/from-shell" ]]; then
  pass 'precedence: the rendered bind source follows the process value'
else
  fail "precedence: rendered '${rendered:-}' does not equal the process value"
fi

# A set-but-empty process value is Compose's empty-set: the shell value wins over
# the env file and `:-` takes the default. Measured with Docker Compose v5.3.1;
# the counter-intuitive part is that the env file is NOT consulted.
new_case empty-shell
printf 'IBEX_V1_BOOTSTRAP_DIR=%s\n' "$FAKE/tmp/from-file" >"$FAKE/repo/infra/compose/v1-single-node/.env"
IBEX_V1_BOOTSTRAP_DIR=""
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$DEFAULT_DIR" ]]; then
  pass 'empty shell value: Compose takes the profile default, not the env-file value'
else
  fail "empty shell value: resolved '${dir:-}', expected $DEFAULT_DIR"
fi
if rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$DEFAULT_DIR" ]]; then
  pass 'empty shell value: the rendered bind source agrees'
else
  fail "empty shell value: rendered '${rendered:-}', expected $DEFAULT_DIR"
fi

new_case empty-env-file
printf 'IBEX_V1_BOOTSTRAP_DIR=\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$DEFAULT_DIR" ]]; then
  pass 'empty env-file value: falls through to the profile default'
else
  fail "empty env-file value: resolved '${dir:-}', expected $DEFAULT_DIR"
fi

# The reader terminates every value with one newline, and a bare command
# substitution strips every trailing newline. A quoted value that legitimately
# ends in a newline was therefore trimmed to a shorter path and accepted, so
# `bootstrap-dir` announced a directory Compose would not mount. Exactly the one
# newline the reader adds is now removed; the value keeps its own bytes, which is
# why both of these are refused rather than shortened, and why a trailing space
# is still a space and not a silent trim.
new_case env-file-trailing-newline
printf 'IBEX_V1_BOOTSTRAP_DIR="%s\\n"\n' "$FAKE/tmp/newline-boot" >"$FAKE/repo/infra/compose/v1-single-node/.env"
newline_quoted="$(printf '%q' "$FAKE/tmp/newline-boot"$'\n')"
if output="$(dev_tool v1 bootstrap-dir 2>&1)"; then
  fail 'env file trailing newline: a quoted value ending in a newline was accepted as a shorter path'
elif [[ "$output" != *"$newline_quoted"* ]]; then
  fail "env file trailing newline: the refusal does not carry the newline the value ends with: $output"
elif [[ "$output" != *'may contain only ASCII'* ]]; then
  fail "env file trailing newline: the refusal does not say why the value is unusable: $output"
else
  pass 'env file trailing newline: the value keeps its trailing newline, is refused, and the refusal names it'
fi

new_case env-file-trailing-space
printf 'IBEX_V1_BOOTSTRAP_DIR="%s "\n' "$FAKE/tmp/space-boot" >"$FAKE/repo/infra/compose/v1-single-node/.env"
space_quoted="$(printf '%q' "$FAKE/tmp/space-boot ")"
if output="$(dev_tool v1 bootstrap-dir 2>&1)"; then
  fail 'env file trailing space: a quoted value ending in a space was accepted'
elif [[ "$output" != *"$space_quoted"* ]]; then
  fail "env file trailing space: the refusal does not carry the space the value ends with: $output"
elif [[ "$output" != *'no spaces'* ]]; then
  fail "env file trailing space: the refusal does not say the space is the problem: $output"
else
  pass 'env file trailing space: the trailing space is preserved and named, not trimmed'
fi

# A render-only command forwards the resolved value through a command
# substitution, which strips trailing newlines. Before the guard, a value ending
# in a newline reached the provider as the shorter path and `bootstrap-bind-source`
# printed that shorter path as if it were the decision: the value was silently
# changed between the resolver and the provider. No usable value can carry a
# newline (the override and env-file checks refuse one), so the render-only path
# refuses it and names it. The provider must not be invoked at all, directly or
# after the `sudo -n env` insertion.
new_case render-only-trailing-newline
newline_value="$FAKE/tmp/private"$'\n'
quoted_newline="$(printf '%q' "$newline_value")"
IBEX_V1_BOOTSTRAP_DIR="$newline_value"
: >"$FAKE/argv.log"
if output="$(dev_tool v1 bootstrap-bind-source 2>&1)"; then
  fail 'render-only trailing newline (direct): a value ending in a newline was rendered instead of refused'
elif [[ "$output" != *"$quoted_newline"* ]]; then
  fail "render-only trailing newline (direct): the refusal does not name the value with its newline: $output"
elif [[ "$output" != *'newline'* ]]; then
  fail "render-only trailing newline (direct): the refusal does not say a newline is why: $output"
elif [[ -s "$FAKE/argv.log" ]]; then
  fail "render-only trailing newline (direct): the provider was invoked with a value that could not be forwarded unchanged: $(cat "$FAKE/argv.log")"
else
  pass 'render-only trailing newline (direct): the value is refused before the provider is invoked, and the refusal names the newline it carries'
fi
IBEX_PODMAN_SUDO=1
PROVIDER=podman
: >"$FAKE/argv.log"
if output="$(dev_tool v1 bootstrap-bind-source 2>&1)"; then
  fail 'render-only trailing newline (rootful): a value ending in a newline was rendered instead of refused'
elif [[ "$output" != *"$quoted_newline"* ]]; then
  fail "render-only trailing newline (rootful): the refusal does not name the value with its newline: $output"
elif [[ "$output" != *'newline'* ]]; then
  fail "render-only trailing newline (rootful): the refusal does not say a newline is why: $output"
elif [[ -s "$FAKE/argv.log" ]]; then
  fail "render-only trailing newline (rootful): sudo or the provider was invoked with a value that could not be forwarded unchanged: $(cat "$FAKE/argv.log")"
else
  pass 'render-only trailing newline (rootful): the value is refused before the sudo transport can alter it'
fi

# --- a private override under another permitted root -------------------------

new_case private-override
private_state="$FAKE/state/ibex-bootstrap"
if dir="$(IBEX_V1_BOOTSTRAP_DIR="$private_state" dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$private_state" ]]; then
  pass 'override: a private directory under XDG_STATE_HOME is accepted'
else
  fail "override: resolved '${dir:-}', expected $private_state"
fi
if IBEX_V1_BOOTSTRAP_DIR="$private_state" dev_tool v1 up --no-build >/dev/null 2>&1 && expect_mode "$private_state"; then
  pass 'override: a start creates the private directory 0700'
else
  fail 'override: a start did not create the private directory 0700'
fi
IBEX_V1_BOOTSTRAP_DIR="$private_state"
if rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$private_state" ]]; then
  pass 'override: the rendered bind source equals the resolved value'
else
  fail "override: rendered '${rendered:-}' does not equal the resolved value"
fi

# A trailing slash is normalised rather than refused; the reported path is what
# Compose renders.
if dir="$(IBEX_V1_BOOTSTRAP_DIR="$private_state/" dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$private_state" ]]; then
  pass 'override: a trailing slash is normalised to the canonical path'
else
  fail "override: a trailing slash resolved '${dir:-}', expected $private_state"
fi

# A unit that sets only XDG_STATE_HOME (or TMPDIR) and leaves HOME unset must
# still resolve. The permitted-root check reads HOME with the empty-safe form, so
# an unset HOME is not a permitted root rather than a `set -u` abort that failed
# every override with "HOME: unbound variable".
new_case override-without-home
private_no_home="$FAKE/state/ibex-bootstrap-no-home"
if dir="$(OMIT_HOME=1 IBEX_V1_BOOTSTRAP_DIR="$private_no_home" dev_tool v1 bootstrap-dir 2>"$FAKE/omit-home.err")" \
  && [[ "$dir" == "$private_no_home" ]] && [[ ! -s "$FAKE/omit-home.err" ]]; then
  pass 'override: an unset HOME does not abort a private XDG_STATE_HOME override'
else
  fail "override: unset HOME broke the XDG_STATE_HOME override (resolved '${dir:-}', stderr: $(cat "$FAKE/omit-home.err" 2>/dev/null))"
fi
if OMIT_HOME=1 IBEX_V1_BOOTSTRAP_DIR="$private_no_home" dev_tool v1 up --no-build >/dev/null 2>&1 \
  && expect_mode "$private_no_home"; then
  pass 'override: a start creates the no-HOME directory 0700'
else
  fail "override: a start did not create the no-HOME directory 0700 ($("$REAL_STAT" -c %a -- "$private_no_home" 2>/dev/null))"
fi

# --- refusals ---------------------------------------------------------------
#
# Every refusal must name the reason, say the filesystem was untouched, and leave
# the fake tree byte-for-byte identical.

setup_symlink() { ln -sfn "$FAKE/tmp/target" "$FAKE/tmp/link"; mkdir -p "$FAKE/tmp/target"; }
setup_wrong_mode() { mkdir -p "$FAKE/tmp/wrong-mode"; chmod 0755 "$FAKE/tmp/wrong-mode"; }
setup_foreign_owner() {
  mkdir -p "$FAKE/tmp/foreign-owner"
  FOREIGN_OWNER_PATH="$FAKE/tmp/foreign-owner"
}
setup_nothing() { :; }

# ownership_reported_foreign makes the resolver see a different owner for one
# path. When the suite runs as root the directory is really re-owned; otherwise a
# stat shim answers for that path only and everything else is the real stat.
ownership_reported_foreign() {
  if [[ "$(id -u)" == "0" ]]; then
    chown 4242 "$FOREIGN_OWNER_PATH"
    return 0
  fi
  cat >"$FAKE/bin/stat" <<SH
#!/usr/bin/env bash
# Simulated foreign owner for $FOREIGN_OWNER_PATH: this host has no directory
# owned by another uid inside a permitted root, and the suite does not run as
# root. Every other call is the real stat.
if [[ "\${1:-}" == "-c" && "\${2:-}" == "%u" && "\${4:-}" == "$FOREIGN_OWNER_PATH" ]]; then
  echo 4242
  exit 0
fi
exec "$REAL_STAT" "\$@"
SH
  chmod +x "$FAKE/bin/stat"
}

rejection_case() {
  local name="$1" value="$2" reason="$3" setup="${4:-setup_nothing}"
  new_case "reject-$name"
  value="${value//@CASE@/$FAKE}"
  "$setup"
  local before after output rc
  before="$(snapshot_state)"
  output="$(IBEX_V1_BOOTSTRAP_DIR="$value" dev_tool v1 bootstrap-dir 2>&1)" && rc=0 || rc=$?
  after="$(snapshot_state)"
  if (( rc == 0 )); then
    fail "refusal ($name): the resolver accepted an unusable path"
    return
  fi
  if [[ "$output" != *"$reason"* ]]; then
    fail "refusal ($name): the message does not name the reason '$reason': $output"
    return
  fi
  if [[ "$output" != *"nothing was created or modified"* ]]; then
    fail "refusal ($name): the message does not state that the filesystem is untouched: $output"
    return
  fi
  if [[ "$before" != "$after" ]]; then
    fail "refusal ($name): the filesystem changed"
    return
  fi
  pass "refusal ($name): named reason, filesystem unchanged"
}

rejection_case relative 'relative/dir' 'must be an absolute path'
rejection_case root '/' 'must not be the filesystem root'
rejection_case double-slash '@CASE@/tmp//double' "must not contain '//'"
rejection_case dot-dot '@CASE@/tmp/../tmp/x' "must not contain '..'"
rejection_case space '@CASE@/tmp/with space' 'may contain only ASCII'
rejection_case colon '@CASE@/tmp/with:colon' 'may contain only ASCII'
rejection_case non-ascii '@CASE@/tmp/ünïcode' 'may contain only ASCII'
rejection_case outside-root '/etc/ibex-bootstrap' 'must lie inside HOME, XDG_STATE_HOME'
rejection_case home '@CASE@/home' 'must not be HOME itself'
rejection_case inside-profile '@CASE@/repo/infra/compose/v1-single-node/bootstrap/private' 'must not be, or lie inside, the profile bootstrap directory'
rejection_case symlink '@CASE@/tmp/link/boot' 'no component of it may be a symbolic link' setup_symlink
rejection_case wrong-mode '@CASE@/tmp/wrong-mode' 'has mode 755, expected 0700' setup_wrong_mode
# An override is created leaf-only: a missing parent is refused instead of being
# created with the caller's umask.
rejection_case missing-parent '@CASE@/home/missing-parent/leaf' 'its parent must already exist'

# The owner refusal runs through the shim, so the case above is created, then
# re-run with the shim installed: the plain case proves the message, this one
# proves the owner branch is reached.
new_case reject-foreign-owner
setup_foreign_owner
chmod 0700 "$FOREIGN_OWNER_PATH"
ownership_reported_foreign
before="$(snapshot_state)"
output="$(IBEX_V1_BOOTSTRAP_DIR="$FOREIGN_OWNER_PATH" dev_tool v1 bootstrap-dir 2>&1)" && rc=0 || rc=$?
after="$(snapshot_state)"
if (( rc != 0 )) && [[ "$output" == *"owned by uid 4242"* ]] && [[ "$output" == *'nothing was created or modified'* ]] && [[ "$before" == "$after" ]]; then
  if [[ "$(id -u)" == "0" ]]; then
    pass 'refusal (foreign owner): real ownership refusal'
  else
    pass 'refusal (foreign owner): ownership refusal, owner reported by a stat shim (simulated)'
  fi
else
  fail "refusal (foreign owner): unexpected result rc=$rc: $output"
fi

# --- the generator refuses before it prepares -------------------------------
#
# gen-v1-secrets.sh resolved the bootstrap directory (creating and tightening the
# profile default) before its unsafe-directory safety loop, so a refusal could
# arrive after a chmod. The loop now runs first. These cases run the real
# generator against the fake checkout with its profile redirected, so no secret,
# certificate or real directory is touched.
#
# (a) the symlinked default leaf is refused with the link target's mode unchanged
#     and nothing created;
# (b) an unsafe secrets directory is refused before the default leaf exists at
#     all, which is the order itself: on the previous order the leaf was created
#     first and the refusal came second.

write_fake_generator() {
  cp "$ROOT_DIR/infra/scripts/gen-v1-secrets.sh" "$FAKE/repo/infra/scripts/gen-v1-secrets.sh"
  : >"$FAKE/repo/infra/compose/v1-single-node/.env.example"
  cat >"$FAKE/repo/infra/scripts/gen-v1-tls.sh" <<'SH'
#!/usr/bin/env bash
echo 'gen-v1-tls.sh stub: gen-v1-secrets.sh must have refused before this ran' >&2
exit 1
SH
  chmod +x "$FAKE/repo/infra/scripts/gen-v1-tls.sh"
  printf 'IBEX_EDGE_PORT=8443\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
}

if ! command -v openssl >/dev/null 2>&1; then
  echo 'SKIP  generator order: openssl is not installed, so gen-v1-secrets.sh exits before the bootstrap check' >&2
else
  new_case gen-symlink-leaf
  write_fake_generator
  gen_target="$FAKE/tmp/gen-link-target"
  mkdir -p "$gen_target"
  chmod 0775 "$gen_target"
  ln -s "$gen_target" "$DEFAULT_DIR"
  gen_target_mode_before="$("$REAL_STAT" -c %a -- "$gen_target")"
  before="$(snapshot_state)"
  output="$(env -u IBEX_V1_BOOTSTRAP_DIR "PATH=$FAKE/bin:$PATH" "HOME=$FAKE/home" \
    "XDG_STATE_HOME=$FAKE/state" "XDG_RUNTIME_DIR=$FAKE/run" "TMPDIR=$FAKE/tmp" \
    "IBEX_V1_ENV_FILE=$FAKE/repo/infra/compose/v1-single-node/.env" \
    "IBEX_V1_SECRETS_DIR=$FAKE/tmp/gen-secrets" \
    "IBEX_V1_CERTS_DIR=$FAKE/tmp/gen-certs" \
    "IBEX_V1_PGBACKREST_CONF=$FAKE/tmp/gen-pgbackrest.conf" \
    bash "$FAKE/repo/infra/scripts/gen-v1-secrets.sh" 2>&1)" && rc=0 || rc=$?
  after="$(snapshot_state)"
  gen_target_mode_after="$("$REAL_STAT" -c %a -- "$gen_target")"
  if (( rc == 0 )); then
    fail 'generator order: gen-v1-secrets.sh accepted a symlinked default leaf'
  elif [[ "$output" != *'symbolic link'* || "$output" != *"$DEFAULT_DIR"* ]]; then
    fail "generator order: the refusal does not name the symlinked default and its path: $output"
  elif [[ "$output" != *'nothing was created or modified'* ]]; then
    fail "generator order: the refusal does not state that the filesystem is untouched: $output"
  elif [[ "$gen_target_mode_before" != "$gen_target_mode_after" ]]; then
    fail "generator order: the link target changed mode $gen_target_mode_before -> $gen_target_mode_after"
  elif [[ "$before" != "$after" ]]; then
    fail 'generator order: the case tree changed'
  else
    pass "generator order: a symlinked default leaf is refused; link target stayed $gen_target_mode_after, nothing created"
  fi

  new_case gen-unsafe-secrets
  write_fake_generator
  before="$(snapshot_state)"
  output="$(env -u IBEX_V1_BOOTSTRAP_DIR "PATH=$FAKE/bin:$PATH" "HOME=$FAKE/home" \
    "XDG_STATE_HOME=$FAKE/state" "XDG_RUNTIME_DIR=$FAKE/run" "TMPDIR=$FAKE/tmp" \
    "IBEX_V1_ENV_FILE=$FAKE/repo/infra/compose/v1-single-node/.env" \
    "IBEX_V1_SECRETS_DIR=$FAKE/repo" \
    "IBEX_V1_CERTS_DIR=$FAKE/tmp/gen-certs" \
    "IBEX_V1_PGBACKREST_CONF=$FAKE/tmp/gen-pgbackrest.conf" \
    bash "$FAKE/repo/infra/scripts/gen-v1-secrets.sh" 2>&1)" && rc=0 || rc=$?
  after="$(snapshot_state)"
  if (( rc == 0 )); then
    fail 'generator order: an unsafe secrets directory was accepted'
  elif [[ "$output" != *'refusing unsafe directory override'* ]]; then
    fail "generator order: the refusal came from somewhere other than the safety loop: $output"
  elif [[ -e "$DEFAULT_DIR" ]]; then
    fail 'generator order: the default leaf was created before the safety loop refused'
  elif [[ "$before" != "$after" ]]; then
    fail 'generator order: the case tree changed'
  else
    pass 'generator order: the safety loop refuses before the default bootstrap leaf is created'
  fi

  # The .env shape guard used to run after the bootstrap directory had been
  # resolved, so a refusal created the profile default first. It now runs before
  # the resolution, and this case proves the refused run leaves the tree exactly
  # as it was.
  new_case gen-env-not-file
  write_fake_generator
  rm -f "$FAKE/repo/infra/compose/v1-single-node/.env"
  mkdir "$FAKE/repo/infra/compose/v1-single-node/.env"
  before="$(snapshot_state)"
  output="$(env -u IBEX_V1_BOOTSTRAP_DIR "PATH=$FAKE/bin:$PATH" "HOME=$FAKE/home" \
    "XDG_STATE_HOME=$FAKE/state" "XDG_RUNTIME_DIR=$FAKE/run" "TMPDIR=$FAKE/tmp" \
    "IBEX_V1_ENV_FILE=$FAKE/repo/infra/compose/v1-single-node/.env" \
    "IBEX_V1_SECRETS_DIR=$FAKE/tmp/gen-secrets" \
    "IBEX_V1_CERTS_DIR=$FAKE/tmp/gen-certs" \
    "IBEX_V1_PGBACKREST_CONF=$FAKE/tmp/gen-pgbackrest.conf" \
    bash "$FAKE/repo/infra/scripts/gen-v1-secrets.sh" 2>&1)" && rc=0 || rc=$?
  after="$(snapshot_state)"
  if (( rc == 0 )); then
    fail 'generator order: a .env that is not a regular file was accepted'
  elif [[ "$output" != *'exists but is not a regular file'* ]]; then
    fail "generator order: the .env shape refusal did not name the reason: $output"
  elif [[ -e "$DEFAULT_DIR" ]]; then
    fail 'generator order: the default bootstrap leaf was created before the .env guard refused'
  elif [[ "$before" != "$after" ]]; then
    fail 'generator order: the .env refusal mutated the tree'
  else
    pass 'generator order: a refused .env shape leaves the tree untouched and the default bootstrap leaf uncreated'
  fi

  # The exported-Redis-password guard used to run inside write_redis_conf, after
  # the bootstrap directory had been resolved (creating the profile default) and
  # after .env had been rewritten. It now runs before the bootstrap resolution,
  # so a refused run leaves the tree untouched.
  new_case gen-redis-conflict
  write_fake_generator
  printf 'REDIS_PASSWORD=alpha\n' >>"$FAKE/repo/infra/compose/v1-single-node/.env"
  before="$(snapshot_state)"
  output="$(env -u IBEX_V1_BOOTSTRAP_DIR "PATH=$FAKE/bin:$PATH" "HOME=$FAKE/home" \
    "XDG_STATE_HOME=$FAKE/state" "XDG_RUNTIME_DIR=$FAKE/run" "TMPDIR=$FAKE/tmp" \
    "REDIS_PASSWORD=beta" \
    "IBEX_V1_ENV_FILE=$FAKE/repo/infra/compose/v1-single-node/.env" \
    "IBEX_V1_SECRETS_DIR=$FAKE/tmp/gen-secrets" \
    "IBEX_V1_CERTS_DIR=$FAKE/tmp/gen-certs" \
    "IBEX_V1_PGBACKREST_CONF=$FAKE/tmp/gen-pgbackrest.conf" \
    bash "$FAKE/repo/infra/scripts/gen-v1-secrets.sh" 2>&1)" && rc=0 || rc=$?
  after="$(snapshot_state)"
  if (( rc == 0 )); then
    fail 'generator order: an exported REDIS_PASSWORD conflict was accepted'
  elif [[ "$output" != *'REDIS_PASSWORD is set in the environment'* ]]; then
    fail "generator order: the Redis refusal did not name the conflict: $output"
  elif [[ -e "$DEFAULT_DIR" ]]; then
    fail 'generator order: the default bootstrap leaf was created before the Redis guard refused'
  elif [[ "$before" != "$after" ]]; then
    fail 'generator order: the Redis refusal mutated the tree'
  else
    pass 'generator order: a Redis conflict refuses with the default bootstrap leaf uncreated and the tree untouched'
  fi

  # A bootstrap override that is, or lies inside, the secrets or certs directory
  # would put the one-time PAT inside the generator's own 0444 sweep (and an equal
  # value would collide with the directory outright), so it is refused before
  # anything is created. The suffixes are resolved inside the case because
  # new_case chooses $FAKE.
  generator_sweep_case() {
    local name="$1" bootstrap_suffix="$2" secrets_suffix="$3" certs_suffix="$4" needle="$5"
    new_case "$name"
    write_fake_generator
    local bootstrap_value="$FAKE/tmp/$bootstrap_suffix" secrets_value="$FAKE/tmp/$secrets_suffix" certs_value="$FAKE/tmp/$certs_suffix"
    local before after output rc
    before="$(snapshot_state)"
    output="$(env -u IBEX_V1_BOOTSTRAP_DIR "PATH=$FAKE/bin:$PATH" "HOME=$FAKE/home" \
      "XDG_STATE_HOME=$FAKE/state" "XDG_RUNTIME_DIR=$FAKE/run" "TMPDIR=$FAKE/tmp" \
      "IBEX_V1_ENV_FILE=$FAKE/repo/infra/compose/v1-single-node/.env" \
      "IBEX_V1_BOOTSTRAP_DIR=$bootstrap_value" \
      "IBEX_V1_SECRETS_DIR=$secrets_value" \
      "IBEX_V1_CERTS_DIR=$certs_value" \
      "IBEX_V1_PGBACKREST_CONF=$FAKE/tmp/gen-pgbackrest.conf" \
      bash "$FAKE/repo/infra/scripts/gen-v1-secrets.sh" 2>&1)" && rc=0 || rc=$?
    after="$(snapshot_state)"
    if (( rc == 0 )); then
      fail "generator sweep ($name): the bootstrap override was accepted"
    elif [[ "$output" != *'refusing unsafe directory override'* || "$output" != *"$needle"* ]]; then
      fail "generator sweep ($name): the refusal does not name the swept directory: $output"
    elif [[ -e "$bootstrap_value" || "$before" != "$after" ]]; then
      fail "generator sweep ($name): the case tree changed"
    else
      pass "generator sweep ($name): refused before anything was created"
    fi
  }
  generator_sweep_case gen-bootstrap-in-secrets gen-secrets/nested gen-secrets gen-certs gen-secrets
  generator_sweep_case gen-bootstrap-equals-secrets gen-secrets gen-secrets gen-certs gen-secrets
  generator_sweep_case gen-bootstrap-in-certs gen-certs/nested gen-secrets gen-certs gen-certs
  generator_sweep_case gen-bootstrap-equals-certs gen-certs gen-secrets gen-certs gen-certs

  # --force rewrites .env from the template. An env-file-only private bootstrap
  # directory is the isolation a second consumer set up, so it must survive that
  # rewrite: the private directory already exists, and losing the key would send
  # the next start and PAT read back to the profile default.
  #
  # This is a full generator run against the fake checkout with every output
  # redirected under $FAKE/tmp, so no repository path is touched.
  new_case gen-force-bootstrap
  cp "$ROOT_DIR/infra/scripts/gen-v1-secrets.sh" "$FAKE/repo/infra/scripts/gen-v1-secrets.sh"
  cp "$ROOT_DIR/infra/scripts/gen-v1-tls.sh" "$FAKE/repo/infra/scripts/gen-v1-tls.sh"
  cp "$ROOT_DIR/infra/compose/v1-single-node/.env.example" "$FAKE/repo/infra/compose/v1-single-node/.env.example"
  chmod +x "$FAKE/repo/infra/scripts/gen-v1-secrets.sh" "$FAKE/repo/infra/scripts/gen-v1-tls.sh"
  force_private="$FAKE/tmp/force-bootstrap"
  printf 'IBEX_V1_BOOTSTRAP_DIR=%s\nIBEX_EDGE_PORT=8455\n' "$force_private" \
    >"$FAKE/repo/infra/compose/v1-single-node/.env"
  output="$(env -u IBEX_V1_BOOTSTRAP_DIR "PATH=$FAKE/bin:$PATH" "HOME=$FAKE/home" \
    "XDG_STATE_HOME=$FAKE/state" "XDG_RUNTIME_DIR=$FAKE/run" "TMPDIR=$FAKE/tmp" \
    "IBEX_V1_ENV_FILE=$FAKE/repo/infra/compose/v1-single-node/.env" \
    "IBEX_V1_SECRETS_DIR=$FAKE/tmp/gen-force-secrets" \
    "IBEX_V1_CERTS_DIR=$FAKE/tmp/gen-force-certs" \
    "IBEX_V1_PGBACKREST_CONF=$FAKE/tmp/gen-force-pgbackrest.conf" \
    bash "$FAKE/repo/infra/scripts/gen-v1-secrets.sh" --force 2>&1)" && rc=0 || rc=$?
  force_value="$(python3 "$FAKE/repo/infra/scripts/lib/dotenv.py" IBEX_V1_BOOTSTRAP_DIR \
    <"$FAKE/repo/infra/compose/v1-single-node/.env" 2>/dev/null)" || force_value=""
  if (( rc != 0 )); then
    fail "generator force: --force failed: $output"
  elif [[ "$force_value" != "$force_private" ]]; then
    fail "generator force: --force dropped the private bootstrap directory (kept '${force_value:-<empty>}')"
  elif [[ "$output" != *'private bootstrap directory preserved'* ]]; then
    fail "generator force: --force did not say it preserved the bootstrap directory: $output"
  else
    pass 'generator force: --force keeps an env-file-only private bootstrap directory and says so'
  fi
  if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$force_private" ]]; then
    pass 'generator force: the next start resolves the private directory from the regenerated .env'
  else
    fail "generator force: the regenerated .env resolves '${dir:-}', expected $force_private"
  fi
fi

# --- rootful transport ------------------------------------------------------

new_case rootful
IBEX_V1_BOOTSTRAP_DIR="$FAKE/tmp/rootful-boot"
IBEX_PODMAN_SUDO=1
PROVIDER=podman
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$FAKE/tmp/rootful-boot" ]]; then
  pass 'rootful: the directory resolves under the rootful shell too'
else
  fail "rootful: resolved '${dir:-}'"
fi
# Inspection creates nothing now, so the operator's own 0700 directory is staged
# here before the one-time PAT is placed in it.
mkdir -p "$FAKE/tmp/rootful-boot"
chmod 0700 "$FAKE/tmp/rootful-boot"
printf 'rootful-token\n' >"$FAKE/tmp/rootful-boot/bootstrap.pat"
chmod 0600 "$FAKE/tmp/rootful-boot/bootstrap.pat"
: >"$FAKE/argv.log"
if rendered="$(dev_tool v1 bootstrap-bind-source 2>/dev/null)" && [[ "$rendered" == "$FAKE/tmp/rootful-boot" ]]; then
  pass 'rootful: the rendered bind source equals the resolved directory'
else
  fail "rootful: the rendered bind source '${rendered:-}' does not equal the resolved directory"
fi
if log_line_matches 'sudo -n env' "IBEX_V1_BOOTSTRAP_DIR=$FAKE/tmp/rootful-boot" 'podman compose' 'config'; then
  pass 'rootful: config carries the value as one explicit env argument'
else
  fail 'rootful: config did not carry the value across the sudo boundary'
fi
if log_line_matches "podman-env IBEX_V1_BOOTSTRAP_DIR=$FAKE/tmp/rootful-boot"; then
  pass 'rootful: the engine environment received the value after sudo dropped the environment'
else
  fail 'rootful: the engine environment did not receive the value'
fi
: >"$FAKE/argv.log"
if TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build >/dev/null 2>&1; then
  if log_line_matches 'sudo -n env' "IBEX_V1_BOOTSTRAP_DIR=$FAKE/tmp/rootful-boot" 'podman compose' 'up -d'; then
    pass 'rootful: up carries the value as one explicit env argument'
  else
    fail 'rootful: up did not carry the value across the sudo boundary'
  fi
else
  fail 'rootful: v1 up failed under the rootful transport'
fi
: >"$FAKE/argv.log"
if TEST_V1_SKIP_BUILD=1 dev_tool v1 provision >/dev/null 2>&1; then
  if log_line_matches 'sudo -n env' "IBEX_V1_BOOTSTRAP_DIR=$FAKE/tmp/rootful-boot" 'podman compose' 'run --rm provision'; then
    pass 'rootful: run carries the value as one explicit env argument'
  else
    fail 'rootful: run did not carry the value across the sudo boundary'
  fi
else
  fail 'rootful: v1 provision failed under the rootful transport'
fi
if pat="$(dev_tool v1 bootstrap-pat 2>/dev/null)" && [[ "$pat" == "rootful-token" ]]; then
  pass 'rootful: the PAT reader resolves the same directory the mount uses'
else
  fail "rootful: the PAT reader did not read $FAKE/tmp/rootful-boot/bootstrap.pat"
fi

# --- resolved engine --------------------------------------------------------
#
# `v1 engine` prints the invocation that owns the containers, so a documented
# preflight can read the store in the same store as the profile. Under a rootful
# install a plain `podman inspect` would read the rootless store instead. The
# value is one word or several, so a caller must word-split it, never quote it.

new_case engine
if resolved="$(dev_tool v1 engine)" && [[ "$resolved" == docker ]]; then
  pass 'engine: the resolved docker runtime prints one word'
else
  fail "engine: resolved '${resolved:-}' for the docker runtime"
fi

new_case engine-podman
PROVIDER=podman
if resolved="$(dev_tool v1 engine)" && [[ "$resolved" == podman ]]; then
  pass 'engine: a rootless podman store resolves the bare engine'
else
  fail "engine: resolved '${resolved:-}' for a rootless podman store"
fi

new_case engine-rootful
PROVIDER=podman
IBEX_PODMAN_SUDO=1
if resolved="$(dev_tool v1 engine)" && [[ "$resolved" == 'sudo -n podman' ]]; then
  pass 'engine: a rootful store resolves the multi-word engine a preflight must not quote'
else
  fail "engine: resolved '${resolved:-}' for a rootful podman store"
fi

# `IBEX_CONTAINER_CLI` is a test-only override for the platform scripts, never a
# profile-engine selector. If `v1 engine` honoured it, a documented preflight
# would inspect one store while Compose and the memory adapter ran in another,
# and the same-store guarantee would be false. The resolution and the adapter's
# own engine invocation must therefore agree on the same prefix even when the
# override names a different engine.
new_case engine-override-ignored
PROVIDER=podman
IBEX_CONTAINER_CLI='podman --remote'
mkdir -p "$FAKE/repo/infra/scripts/probes"
cp "$ROOT_DIR/infra/scripts/probes/b2_memory_client.py" "$FAKE/repo/infra/scripts/probes/b2_memory_client.py"
if resolved="$(dev_tool v1 engine)" && [[ "$resolved" == podman ]]; then
  pass 'engine: IBEX_CONTAINER_CLI does not select the profile engine'
else
  fail "engine: resolved '${resolved:-}' with IBEX_CONTAINER_CLI set; the override must not select the profile engine"
fi
: >"$FAKE/argv.log"
set +e
dev_tool v1 memory-http <<<'{"method":"GET","path":"/v1/memories"}' >/dev/null 2>&1
adapter_rc=$?
set -e
# The adapter's store-access call is its container-resolution `ps`; the first
# engine line in the log is discovery (`podman info`/`compose version`), which a
# regression could leave correct while the resolution call switches stores.
adapter_line="$(grep -E '^(podman|sudo|docker).* ps ' "$FAKE/argv.log" | head -1 || true)"
if [[ -n "${resolved:-}" && -n "$adapter_line" && "$adapter_line" == "$resolved "* && "$adapter_line" != *'--remote'* ]]; then
  pass "engine: the memory adapter invokes the same engine prefix ('$resolved') as v1 engine with the override set"
else
  fail "engine: the memory adapter's first engine call ('${adapter_line:-none}', adapter exit $adapter_rc) does not start with the resolved engine '${resolved:-none}'"
fi

# --- inspection, start and PAT read agree on the resolver's decision --------
#
# A set-but-empty process value wins over the env file and `:-` selects the
# profile default. Under rootful Podman, `sudo -n` drops the environment, so the
# decision has to cross the boundary explicitly. The default crosses as an empty
# assignment: Compose's `:-` then takes its own ./bootstrap, which is the same
# directory a start resolves, while an absolute default would put a checkout path
# containing ':' into the mount spec. An override still crosses unchanged.
new_case rootful-empty-shell
printf 'IBEX_V1_BOOTSTRAP_DIR=%s\n' "$FAKE/tmp/env-file-only" >"$FAKE/repo/infra/compose/v1-single-node/.env"
IBEX_V1_BOOTSTRAP_DIR=""
IBEX_PODMAN_SUDO=1
PROVIDER=podman
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$DEFAULT_DIR" ]]; then
  pass 'rootful empty shell: the resolver takes the profile default, not the env-file value'
else
  fail "rootful empty shell: resolved '${dir:-}', expected $DEFAULT_DIR"
fi
: >"$FAKE/argv.log"
if rendered="$(dev_tool v1 bootstrap-bind-source 2>/dev/null)" && [[ "$rendered" == "$DEFAULT_DIR" ]]; then
  pass 'rootful empty shell: inspection renders the same default a start resolves'
else
  fail "rootful empty shell: inspection rendered '${rendered:-}', expected $DEFAULT_DIR"
fi
if log_line_matches 'sudo -n env' 'IBEX_V1_BOOTSTRAP_DIR= podman compose' 'config'; then
  pass 'rootful empty shell: the default crosses the sudo boundary as an empty assignment so Compose uses its own ./bootstrap'
else
  fail 'rootful empty shell: the default did not cross the sudo boundary as an empty assignment'
fi
if [[ ! -e "$FAKE/tmp/env-file-only" ]]; then
  pass 'rootful empty shell: the env-file directory the resolver did not select was not created'
else
  fail 'rootful empty shell: the unselected env-file directory was created'
fi
: >"$FAKE/argv.log"
if TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build >/dev/null 2>&1; then
  if log_line_matches 'sudo -n env' 'IBEX_V1_BOOTSTRAP_DIR= podman compose' 'up -d'; then
    pass 'rootful empty shell: a start leaves the default to the compose file, not the env-file value'
  else
    fail 'rootful empty shell: the start did not leave the default to the compose file'
  fi
else
  fail 'rootful empty shell: v1 up failed'
fi
printf 'default-token\n' >"$DEFAULT_DIR/bootstrap.pat"
chmod 0600 "$DEFAULT_DIR/bootstrap.pat"
if pat="$(dev_tool v1 bootstrap-pat 2>/dev/null)" && [[ "$pat" == "default-token" ]]; then
  pass 'rootful empty shell: the PAT read uses the same default as the mount'
else
  fail "rootful empty shell: the PAT read did not use $DEFAULT_DIR/bootstrap.pat"
fi

# --- a wrong render blocks the start ---------------------------------------
#
# The render is checked before the directory is created. An absent override that
# every other check accepts therefore stays absent when the render disagrees; the
# previous order resolved and created it first, so the mismatch was reported only
# after a directory existed.

new_case wrong-render
if ! dev_tool v1 bootstrap-dir >/dev/null; then
  fail 'wrong render: the baseline directory did not resolve'
fi
: >"$FAKE/argv.log"
FAKE_RENDER_SOURCE="$FAKE/tmp/somewhere-else"
if output="$(TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build 2>&1)"; then
  fail 'wrong render: v1 up started although the render disagreed with the resolver'
elif [[ "$output" != *"refusing to start"* ]]; then
  fail "wrong render: the refusal message is missing: $output"
elif grep -q ' up -d' "$FAKE/argv.log"; then
  fail 'wrong render: the provider still received the up command'
else
  pass 'wrong render: up is blocked before the provider is asked to start anything'
fi
if [[ ! -e "$FAKE/tmp/somewhere-else" ]]; then
  pass 'wrong render: the directory the render named was not created'
else
  fail 'wrong render: the directory the render named was created'
fi
wrong_render_override="$FAKE/tmp/planned-boot"
if [[ -e "$wrong_render_override" ]]; then
  fail 'wrong render: the override directory existed before the case ran'
fi
: >"$FAKE/argv.log"
if output="$(IBEX_V1_BOOTSTRAP_DIR="$wrong_render_override" TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build 2>&1)"; then
  fail 'wrong render: v1 up accepted an override the render disagreed with'
elif [[ "$output" != *"refusing to start"* ]]; then
  fail "wrong render: the absent-override refusal message is missing: $output"
elif [[ -e "$wrong_render_override" ]]; then
  fail 'wrong render: the override directory was created before the render check'
elif grep -q ' up -d' "$FAKE/argv.log"; then
  fail 'wrong render: the provider still received the up command for the absent override'
else
  pass 'wrong render: an absent override is not created when the render disagrees'
fi

# The check gates creation, it does not replace it: when the render agrees the
# planned override is still created 0700 and handed to the provider.
new_case matching-render
render_override="$FAKE/tmp/render-ok"
: >"$FAKE/argv.log"
if IBEX_V1_BOOTSTRAP_DIR="$render_override" TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build >/dev/null 2>&1; then
  if expect_mode "$render_override" && log_line_matches "docker-env IBEX_V1_BOOTSTRAP_DIR=$render_override"; then
    pass 'matching render: up creates the planned override 0700 and passes it to the provider'
  else
    fail "matching render: the override is not 0700 or was not forwarded ($("$REAL_STAT" -c %a -- "$render_override" 2>/dev/null || echo absent))"
  fi
else
  fail 'matching render: v1 up refused a render that matched'
fi

# --- a start's build step must not create anything -------------------------
#
# `v1 up` runs `v1 build` first. `build` took the non-start branch of
# compose_with_mode, which resolved - and therefore created or tightened - the
# bootstrap directory before `up`'s render check ran: a mismatching render refused
# only after the directory existed, or after an existing default had already been
# tightened. Every non-start v1 command now plans and validates without touching
# the filesystem; only the start's materialise step, after the render comparison,
# creates or chmods anything.
new_case up-build-plans-only
up_build_override="$FAKE/tmp/up-build-boot"
FAKE_RENDER_SOURCE="$FAKE/tmp/somewhere-else"
up_build_ok=1
: >"$FAKE/argv.log"
# IBEX_V1_SKIP_BUILD=1 is exported here on purpose: the suite pins that product
# switch, so this arm still exercises the build. If the pin were dropped, the
# developer's export would skip the build, the build assertion below would fail,
# and the case could not pass on an ordering it never exercised.
if output="$(IBEX_V1_SKIP_BUILD=1 IBEX_V1_BOOTSTRAP_DIR="$up_build_override" dev_tool v1 up 2>&1)"; then
  up_build_ok=0
  fail 'up build: v1 up started although the render disagreed with the resolver'
elif [[ "$output" != *"refusing to start"* ]]; then
  up_build_ok=0
  fail "up build: the refusal message is missing: $output"
fi
if ! grep -q ' build$' "$FAKE/argv.log"; then
  up_build_ok=0
  fail 'up build: the build step never reached the provider, so the case proves nothing about it'
fi
if grep -q ' up -d' "$FAKE/argv.log"; then
  up_build_ok=0
  fail 'up build: the provider was asked to start although the render disagreed'
fi
if [[ -e "$up_build_override" ]]; then
  up_build_ok=0
  fail 'up build: the build step created the absent override before the render check'
fi
# The default keeps the legacy create-and-tighten rule, so the same order is
# proven where a wrong render could also have changed a mode: an existing 0775
# default must still be 0775 after the refusal.
unset IBEX_V1_BOOTSTRAP_DIR
mkdir -p "$DEFAULT_DIR"
chmod 0775 "$DEFAULT_DIR"
: >"$FAKE/argv.log"
if output="$(dev_tool v1 up 2>&1)"; then
  up_build_ok=0
  fail 'up build: v1 up started although the render disagreed with the default'
elif [[ "$output" != *"refusing to start"* ]]; then
  up_build_ok=0
  fail "up build: the default refusal message is missing: $output"
fi
if ! grep -q ' build$' "$FAKE/argv.log"; then
  up_build_ok=0
  fail 'up build: the build step never reached the provider for the default, so the mode check proves nothing about the ordering'
fi
mode_after="$("$REAL_STAT" -c %a -- "$DEFAULT_DIR")"
if [[ "$mode_after" != "775" ]]; then
  up_build_ok=0
  fail "up build: the build step tightened an existing default before the render check (mode $mode_after, expected 775)"
fi
if (( up_build_ok )); then
  pass 'up build: a mismatching render leaves an absent override absent and an existing default mode unchanged'
fi

# --- materialise acts only on the planned value ----------------------------
#
# v1_bootstrap_dir_materialize re-read the selection itself and let that fresh
# answer choose the preparation rule for a path the plan had validated under the
# old one: a value changed between planning and materialising could switch a
# planned default, whose rule creates and tightens, to the leaf-only override
# rule. materialize now takes the planned value as its only input and never
# consults the environment or the env file again, so the rule is the one the plan
# validated and a second value is never created.
materialise_probe() {
  local plan_value="$1" second="$2"
  # shellcheck disable=SC2016 # the single-quoted program expands in the child bash
  ( cd "$FAKE/tmp" && env "HOME=$FAKE/home" "XDG_STATE_HOME=$FAKE/state" \
      "XDG_RUNTIME_DIR=$FAKE/run" "TMPDIR=$FAKE/tmp" \
      "V1_BOOTSTRAP_LIB_ROOT=$FAKE/repo" "V1_BOOTSTRAP_ENV_FILE=$FAKE/tmp/absent.env" \
      bash -c '
        set -uo pipefail
        source "$1"
        export IBEX_V1_BOOTSTRAP_DIR="$2"
        if planned="$(v1_bootstrap_dir_plan)"; then
          printf "PLANNED=%s\n" "$planned"
        else
          printf "PLAN_FAILED\n"
          exit 0
        fi
        export IBEX_V1_BOOTSTRAP_DIR="$3"
        if resolved="$(v1_bootstrap_dir_materialize "$planned")"; then
          printf "MATERIALIZED=%s\n" "$resolved"
        else
          printf "REFUSED\n"
        fi
      ' _ "$FAKE/repo/infra/scripts/lib/v1-bootstrap-dir.sh" "$plan_value" "$second" )
}
new_case materialise-planned
materialise_ok=1
# (a) the regression: the profile default is planned as create-and-tighten (an
#     empty value selects it), then the variable changes to an invalid value
#     before materialising. The planned value must still be prepared by the rule
#     the plan named - tightened to 0700 - and the changed value must not select
#     the leaf-only override rule, which refuses a non-0700 directory.
mkdir -p "$DEFAULT_DIR"
chmod 0775 "$DEFAULT_DIR"
probe="$(materialise_probe "" "relative/dir")" || true
if [[ "$probe" != *"PLANNED=$DEFAULT_DIR"* ]]; then
  materialise_ok=0
  fail "materialize: the probe did not plan the profile default: $probe"
fi
if [[ "$probe" != *"MATERIALIZED=$DEFAULT_DIR"* ]]; then
  materialise_ok=0
  fail "materialize: a value changed after planning chose the preparation rule: $probe"
fi
if [[ "$("$REAL_STAT" -c %a -- "$DEFAULT_DIR")" != "700" ]]; then
  materialise_ok=0
  fail "materialize: the planned default was not tightened to 0700 ($("$REAL_STAT" -c %a -- "$DEFAULT_DIR"))"
fi
if [[ -e "$FAKE/tmp/relative" ]]; then
  materialise_ok=0
  fail 'materialize: the value set after planning was created instead of the planned one'
fi
# (b) the literal requirement: a valid planned override, then an invalid value.
#     The call must act on the planned path and never create the second value.
planned_with_parent="$FAKE/tmp/planned-existing"
mkdir -p "$planned_with_parent"
probe="$(materialise_probe "$planned_with_parent/leaf" "relative/dir")" || true
if [[ "$probe" != *"MATERIALIZED=$planned_with_parent/leaf"* ]]; then
  materialise_ok=0
  fail "materialize: the call did not act on the planned value: $probe"
fi
if ! expect_mode "$planned_with_parent/leaf"; then
  materialise_ok=0
  fail "materialize: the planned path is not 0700 after the call ($("$REAL_STAT" -c %a -- "$planned_with_parent/leaf" 2>/dev/null))"
fi
if [[ -e "$FAKE/tmp/relative" ]]; then
  materialise_ok=0
  fail 'materialize: the value set after planning was created instead of the planned one'
fi
if (( materialise_ok )); then
  pass 'materialize: acts on the planned value after the environment changes, and never on the new one'
fi

# --- the environment cannot select relaxed mode ---------------------------
#
# V1_BOOTSTRAP_MODE is not a product variable. It was removed after a review
# demonstrated that exporting it as `relaxed` started `up` with an unvalidated
# bind source. The mode is now chosen in code by `down`/`stop` only.
#
# Each case asserts the two observables that make the refusal specific rather
# than incidental: the strict resolver names the invalid path with its reason,
# and the provider is never invoked for that command (an empty argv log). If the
# lever came back, up/run would ask the provider to render the profile before any
# later check could fail, so the empty log is what fails first - and a refusal
# that happened for a different reason than strict validation is caught by the
# reason-and-path assertion instead of being read as success.
new_case env-relaxed-ignored

IBEX_V1_BOOTSTRAP_DIR='relative/dir'
: >"$FAKE/argv.log"
if output="$(V1_BOOTSTRAP_MODE=relaxed TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build 2>&1)"; then
  fail 'env relaxed: up was not refused although the override is invalid'
elif [[ "$output" != *'relative/dir'* || "$output" != *'must be an absolute path'* ]]; then
  fail "env relaxed: up did not refuse the invalid path with the strict reason: $output"
elif [[ -s "$FAKE/argv.log" ]]; then
  fail "env relaxed: the provider was invoked before the refusal: $(cat "$FAKE/argv.log")"
else
  pass 'env relaxed: up refuses the invalid path and the provider is never invoked'
fi
: >"$FAKE/argv.log"
if output="$(V1_BOOTSTRAP_MODE=relaxed TEST_V1_SKIP_BUILD=1 dev_tool v1 provision 2>&1)"; then
  fail 'env relaxed: provision was not refused although the override is invalid'
elif [[ "$output" != *'relative/dir'* || "$output" != *'must be an absolute path'* ]]; then
  fail "env relaxed: provision did not refuse the invalid path with the strict reason: $output"
elif [[ -s "$FAKE/argv.log" ]]; then
  fail "env relaxed: the provider was invoked before the refusal: $(cat "$FAKE/argv.log")"
else
  pass 'env relaxed: provision refuses the invalid path and the provider is never invoked'
fi

# --- teardown is never blocked ---------------------------------------------
#
# Compose parses the bootstrap mount spec for `down` and `stop`, not only for a
# start: `relative/dir` fails as an undefined volume and `a:b:c:d` fails with too
# many colons (both reproduced with Docker Compose v5.3.1), so forwarding an
# unusable override strands the stack. The variable is omitted instead, and
# Compose interpolates the profile default mount spec. Only the mount spec
# changes: the profile fixes `name: ibex-v1-single-node`, so the same project is
# targeted by name. The fake provider parses the same spec for `down` and `stop`
# as it does for `config`, so forwarding an unparseable value makes these cases
# fail the way the real provider fails instead of passing on any string.

teardown_case() {
  local name="$1" value="$2" needle="$3"
  new_case "$name"
  local output
  if output="$(IBEX_V1_BOOTSTRAP_DIR="$value" V1_BOOTSTRAP_MODE=strict dev_tool v1 down 2>&1)"; then
    if [[ "$output" == *'omitting it'* && "$output" == *"$needle"* && "$output" == *'profile default mount spec'* ]]; then
      pass "teardown ($name): an unusable override is omitted with the reason and the value used"
    else
      fail "teardown ($name): the omission was not explained: $output"
    fi
  else
    fail "teardown ($name): down was blocked by an unusable override: $output"
  fi
  if log_line_matches 'docker-env IBEX_V1_BOOTSTRAP_DIR=<unset>'; then
    pass "teardown ($name): the unusable override is not forwarded to the provider"
  else
    fail "teardown ($name): the provider received $(grep 'docker-env' "$FAKE/argv.log" || true)"
  fi
  if grep -E '^(docker|podman|sudo) ' "$FAKE/argv.log" | grep -qF -- "$value"; then
    fail "teardown ($name): the unusable value reached a provider command line: $(cat "$FAKE/argv.log")"
  else
    pass "teardown ($name): the unusable value never reaches the provider argv"
  fi
  if [[ ! -e "$DEFAULT_DIR" ]]; then
    pass "teardown ($name): the profile default was not substituted or created"
  else
    fail "teardown ($name): the profile default was created during teardown"
  fi
  if compgen -G "$FAKE/tmp/ibex-bootstrap-default.*" >/dev/null; then
    fail "teardown ($name): the one-line interpolation file was left behind"
  else
    pass "teardown ($name): the one-line interpolation file is removed on exit"
  fi
}

teardown_case teardown-relative 'relative/dir' 'relative/dir'
teardown_case teardown-colons 'a:b:c:d' 'a:b:c:d'

# The overriding value can also come from the profile env file. Unsetting the
# process variable would expose it again, so an appended one-line env file
# supplies an empty value; Compose's `:-` then takes the default. That file is
# the last --env-file argument, which is the value the fake provider reads.
new_case teardown-env-file
printf 'IBEX_V1_BOOTSTRAP_DIR=a:b:c:d\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if output="$(dev_tool v1 down 2>&1)"; then
  if [[ "$output" == *'omitting it'* && "$output" == *'profile env file'* && "$output" == *'profile default mount spec'* ]]; then
    pass 'teardown (env-file): an unusable env-file override is omitted with the reason and the value used'
  else
    fail "teardown (env-file): the omission was not explained: $output"
  fi
else
  fail 'teardown (env-file): down was blocked by an unusable env-file override'
fi
last_env="$(grep -o -- '--env-file [^ ]*' "$FAKE/argv.log" | tail -n 1 | awk '{print $2}')"
if [[ "$last_env" == "$FAKE/tmp/ibex-bootstrap-default."* ]]; then
  pass 'teardown (env-file): an empty interpolation value is appended after the profile env file'
else
  fail "teardown (env-file): the last env file was '${last_env:-<none>}', expected the empty interpolation file"
fi
# Being appended is not enough: the file has to carry the empty assignment and
# nothing else, because a value written into it is interpolated straight back into
# the mount spec and Compose would read the unusable env-file value again. The
# provider records the content it read, since dev-tool removes the file on exit;
# an exact whole-line match is also the assertion that the file holds one line.
if grep -qxF 'docker-envfile IBEX_V1_BOOTSTRAP_DIR=' "$FAKE/argv.log"; then
  pass 'teardown (env-file): the appended file holds exactly the empty assignment with no value'
else
  fail "teardown (env-file): no appended env file held exactly IBEX_V1_BOOTSTRAP_DIR= with no value; the provider read: $(grep '^docker-envfile ' "$FAKE/argv.log" | paste -sd ';' - || true)"
fi
if log_line_matches 'docker-env IBEX_V1_BOOTSTRAP_DIR=<unset>'; then
  pass 'teardown (env-file): the process value is not forwarded'
else
  fail 'teardown (env-file): the process value was forwarded'
fi

# A relative path Compose recognises as a bind source parses, so it is passed
# through rather than omitted: teardown targets the project by name and must not
# refuse a value Compose can use.
new_case teardown-relative-bind
if output="$(IBEX_V1_BOOTSTRAP_DIR='./private-boot' dev_tool v1 down 2>&1)"; then
  if [[ "$output" == *'passing ./private-boot'* ]] && log_line_matches 'docker-env IBEX_V1_BOOTSTRAP_DIR=./private-boot'; then
    pass 'teardown: a relative bind source Compose parses is passed through, not omitted'
  else
    fail "teardown: a relative bind source was not passed through: $output"
  fi
else
  fail 'teardown: down failed for a relative bind source'
fi

new_case teardown-default
if output="$(dev_tool v1 down 2>&1)"; then
  if [[ "$output" == *'no override is selected'* && "$output" == *"$DEFAULT_DIR"* ]]; then
    pass 'teardown: an unset override passes the profile default through explicitly'
  else
    fail "teardown: the unset case did not name the default: $output"
  fi
else
  fail 'teardown: down failed with the override unset'
fi

# `stop` shares the teardown preparation; prove it uses the same omission.
new_case teardown-stop
if output="$(IBEX_V1_BOOTSTRAP_DIR='a:b:c:d' dev_tool v1 stop 2>&1)" \
  && [[ "$output" == *'omitting it'* ]] \
  && log_line_matches 'docker-env IBEX_V1_BOOTSTRAP_DIR=<unset>'; then
  pass 'teardown: stop omits an unusable override and does not forward it'
else
  fail "teardown: stop did not omit the unusable override: $output"
fi

# --- live provider (real Compose render, when one is installed) -------------

new_case live-provider
# The fake providers are removed and replaced by the read-only wrappers that
# were installed before any case ran. They delegate only version/--version/info
# and "compose version|config" to the real binaries captured at startup; every
# mutating verb is logged and rejected. The fake sudo stays on PATH so the host
# sudo is unreachable by construction; the suite never invokes real sudo.
rm -f "$FAKE/bin/docker" "$FAKE/bin/podman"
export IBEX_TEST_ARGV_LOG="$FAKE/argv.log"
export COMPOSE_PROJECT_NAME="$IBEX_TEST_COMPOSE_PROJECT"
unset DOCKER_HOST DOCKER_CONTEXT CONTAINER_HOST CONTAINER_CONNECTION PODMAN_HOST PODMAN_CONNECTION
export XDG_RUNTIME_DIR="$FAKE/run"
LIVE_PROVIDER=""
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  LIVE_PROVIDER=docker
elif command -v podman >/dev/null 2>&1 && podman compose version >/dev/null 2>&1; then
  LIVE_PROVIDER=podman
fi
if [[ -z "$LIVE_PROVIDER" ]]; then
  echo 'SKIP  live provider: no Docker Compose v2 or podman compose on PATH (or the real binary was not captured); the render comparison is proven against the fake provider only' >&2
else
  PROVIDER="$LIVE_PROVIDER"
  live_bin="$READONLY_WRAPPER_DIR/$LIVE_PROVIDER"
  if [[ "$(command -v "$LIVE_PROVIDER")" == "$live_bin" ]]; then
    pass "live provider ($LIVE_PROVIDER): the read-only wrapper shadows the real binary"
  else
    fail "live provider ($LIVE_PROVIDER): $LIVE_PROVIDER resolves to $(command -v "$LIVE_PROVIDER"), not the read-only wrapper"
  fi
  : >"$FAKE/argv.log"
  if dir="$(dev_tool v1 bootstrap-dir)" && rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$dir" ]]; then
    pass "live provider ($LIVE_PROVIDER): the real render of an unset override equals the resolved default"
  else
    fail "live provider ($LIVE_PROVIDER): unresolved mismatch (dir='${dir:-}' rendered='${rendered:-}')"
  fi
  live_private="$FAKE/tmp/live-boot"
  if rendered="$(IBEX_V1_BOOTSTRAP_DIR="$live_private" dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$live_private" ]]; then
    pass "live provider ($LIVE_PROVIDER): the real render of a process override equals the resolved value"
  else
    fail "live provider ($LIVE_PROVIDER): override render '${rendered:-}' does not equal $live_private"
  fi
  printf 'IBEX_V1_BOOTSTRAP_DIR=%s\n' "$FAKE/tmp/live-from-file" >"$FAKE/repo/infra/compose/v1-single-node/.env"
  if rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$FAKE/tmp/live-from-file" ]]; then
    pass "live provider ($LIVE_PROVIDER): the real render of an env-file-only override is honoured"
  else
    fail "live provider ($LIVE_PROVIDER): env-file render '${rendered:-}' does not equal the env-file value"
  fi
  IBEX_V1_BOOTSTRAP_DIR=''
  if rendered="$(dev_tool v1 bootstrap-bind-source)" && [[ "$rendered" == "$DEFAULT_DIR" ]]; then
    pass "live provider ($LIVE_PROVIDER): an empty shell value renders the profile default"
  else
    fail "live provider ($LIVE_PROVIDER): empty shell value rendered '${rendered:-}', expected $DEFAULT_DIR"
  fi
  unset IBEX_V1_BOOTSTRAP_DIR
  # Compose parses the mount spec for teardown too. Prove the failure that
  # stranded the stack is real, then prove the omission dev-tool performs parses:
  # a later env file with an empty value wins over the profile env file.
  live_compose="$FAKE/repo/infra/compose/v1-single-node/compose.yml"
  live_env="$FAKE/repo/infra/compose/v1-single-node/.env"
  for bad in 'relative/dir' 'a:b:c:d'; do
    if IBEX_V1_BOOTSTRAP_DIR="$bad" "$live_bin" compose -f "$live_compose" --env-file "$live_env" config >/dev/null 2>&1; then
      fail "live provider ($LIVE_PROVIDER): config accepted the unusable source $bad; the fake provider's blind spot is back"
    else
      pass "live provider ($LIVE_PROVIDER): config rejects $bad, the teardown parse failure is real"
    fi
  done
  printf 'IBEX_V1_BOOTSTRAP_DIR=relative/dir\n' >"$live_env"
  printf 'IBEX_V1_BOOTSTRAP_DIR=\n' >"$FAKE/tmp/empty-bootstrap.env"
  if env -u IBEX_V1_BOOTSTRAP_DIR "$live_bin" compose -f "$live_compose" \
      --env-file "$live_env" --env-file "$FAKE/tmp/empty-bootstrap.env" config >"$FAKE/tmp/teardown-render.yml" 2>/dev/null \
    && grep -q "source: $DEFAULT_DIR" "$FAKE/tmp/teardown-render.yml"; then
    pass "live provider ($LIVE_PROVIDER): an unusable env-file value is overridden to the default mount spec"
  else
    fail "live provider ($LIVE_PROVIDER): the omitted teardown value did not render the default mount spec"
  fi
  printf 'IBEX_EDGE_PORT=8443\n' >"$live_env"
  # A real, deliberately wrong render: the compose file stops honouring the
  # variable and pins a host path inside WORK, so the render disagrees with the
  # resolver and up must be blocked before the provider is asked to start
  # anything (no container image or daemon is needed to prove that). The source
  # stays inside WORK; no /tmp/ibex-* path is used.
  live_unrelated="$FAKE/tmp/unrelated-bootstrap"
  cat >"$live_compose" <<YAML
services:
  bootstrap:
    image: busybox:1.36
    volumes:
      - $live_unrelated:/run/ibex:Z
YAML
  : >"$FAKE/argv.log"
  if output="$(TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build 2>&1)"; then
    fail "live provider ($LIVE_PROVIDER): up was not blocked by a disagreeing render"
  elif [[ "$output" == *'refusing to start'* ]]; then
    pass "live provider ($LIVE_PROVIDER): a disagreeing real render blocks up"
  else
    fail "live provider ($LIVE_PROVIDER): unexpected failure: $output"
  fi
  if grep -q ' up -d' "$FAKE/argv.log"; then
    fail "live provider ($LIVE_PROVIDER): the provider received up although the render disagreed"
  else
    pass "live provider ($LIVE_PROVIDER): the provider never received up while the render guard was active"
  fi
  # The fake sudo stayed on PATH, so any `sudo` dev-tool could resolve is the
  # recorder, never the host binary: the host sudo is unreachable by construction.
  # Its log then proves no provider command was launched through it.
  if [[ "$(PATH="$FAKE/bin:$PATH" command -v sudo)" == "$FAKE/bin/sudo" ]]; then
    pass "live provider ($LIVE_PROVIDER): the fake sudo shadows the host sudo"
  else
    fail "live provider ($LIVE_PROVIDER): sudo resolves to $(PATH="$FAKE/bin:$PATH" command -v sudo), not the fake"
  fi
  if [[ -f "$FAKE/argv.log" ]] && grep -Eq '^sudo .*(up -d|down|stop|compose)' "$FAKE/argv.log"; then
    fail "live provider ($LIVE_PROVIDER): a sudo invocation carried a provider command: $(grep '^sudo ' "$FAKE/argv.log")"
  else
    pass "live provider ($LIVE_PROVIDER): no provider command was invoked through sudo"
  fi

fi

# --- the guard-disabled containment probe (no real provider needed) ---------
#
# This probe used to be nested under the live-provider case, so a host without
# Compose printed SKIP and the "no mutating verb reaches an engine" claim was
# only conditionally proven. It now runs unconditionally against a sentinel
# engine: a stand-in at the engine boundary that answers the read-only verbs
# dev-tool needs and records a REFUSE for every mutating verb.
new_case incapability-sentinel
install_sentinel_engine "$FAKE/bin"
printf 'IBEX_EDGE_PORT=8443\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
bypass_tool="$FAKE/repo/infra/scripts/dev-tool-no-render-guard.sh"
python3 - "$DEV_TOOL_PATH" "$bypass_tool" <<'PY'
import sys

source, target = sys.argv[1], sys.argv[2]
text = open(source, encoding="utf-8").read()
needle = '        v1_bootstrap_verify_render "${args[@]}" || exit 1\n'
if text.count(needle) != 1:
    raise SystemExit(f"expected exactly one render-guard call, found {text.count(needle)}")
text = text.replace(needle, "        : # render guard deliberately disabled by the incapability probe\n")
open(target, "w", encoding="utf-8").write(text)
PY
probe_boot="$FAKE/tmp/guardless-boot"
mkdir -m 0700 "$probe_boot"
before="$(snapshot_state)"
: >"$FAKE/argv.log"
if output="$(DEV_TOOL_SCRIPT="$bypass_tool" IBEX_V1_BOOTSTRAP_DIR="$probe_boot" TEST_V1_SKIP_BUILD=1 dev_tool v1 up --no-build 2>&1)"; then
  fail 'incapability (sentinel): the guard-disabled start completed instead of failing at the sentinel engine'
elif [[ "$output" != *'sentinel engine refused'* ]]; then
  fail "incapability (sentinel): the guard-disabled start failed for another reason: $output"
elif ! grep -Eq '^SENTINEL .* REFUSE compose .* up -d' "$FAKE/argv.log"; then
  fail "incapability (sentinel): the engine was not asked for up and did not refuse: $(cat "$FAKE/argv.log")"
elif grep -Eq '^SENTINEL .* ALLOW .* (up|run|build|down|stop|start|create|rm|exec|logs|ps|pull|push|volume|network|system)( |$)' "$FAKE/argv.log"; then
  fail "incapability (sentinel): a mutating verb was allowed through the engine boundary: $(grep ALLOW "$FAKE/argv.log")"
elif [[ -e "$DEFAULT_DIR" || "$before" != "$(snapshot_state)" ]]; then
  fail 'incapability (sentinel): the guard-disabled start created or modified a path'
else
  pass 'incapability (sentinel): with the render guard disabled the sentinel engine was asked for up, refused it, allowed no mutating verb and no path changed; the start failed loudly'
fi

# --- the real bootstrap directory is untouched ------------------------------

real_bootstrap_after="$(credential_fingerprint "$REAL_BOOTSTRAP")"
verdict="$(isolation_verdict "$real_bootstrap_before" "$real_bootstrap_after")"
case "$verdict" in
  PASS\|*) pass "${verdict#PASS|}" ;;
  FAIL\|*) fail "${verdict#FAIL|}" ;;
  *) fail "isolation: unexpected verdict: $verdict" ;;
esac

# --- finding #20: the project name crosses sudo as an explicit argument ------

new_case project-across-sudo
IBEX_PODMAN_SUDO=1
PROVIDER=podman
: >"$FAKE/argv.log"
if TEST_V1_SKIP_BUILD=1 dev_tool v1 ps >/dev/null 2>&1; then
  if log_line_matches 'sudo -n env' 'podman compose' "-p $IBEX_TEST_COMPOSE_PROJECT" ' ps'; then
    pass 'finding #20: the project name is passed explicitly through the rootful sudo boundary'
  else
    fail "finding #20: the project argument did not cross the sudo boundary: $(cat "$FAKE/argv.log")"
  fi
else
  fail 'finding #20: v1 ps failed under the rootful transport'
fi

# --- finding #8: a private 0600 env file carries the token, never argv --------

new_case extra-env-file
mkdir -m 0700 "$FAKE/tmp/secret-boot"
secret_env="$FAKE/tmp/org-b-secret.env"
printf 'IBEX_V1_BOOTSTRAP_DIR=%s\nIBEX_MEMORY_API_TOKEN=secret-token-value\n' "$FAKE/tmp/secret-boot" >"$secret_env"
chmod 0600 "$secret_env"
IBEX_V1_BOOTSTRAP_DIR="$FAKE/tmp/secret-boot"
IBEX_COMPOSE_EXTRA_ENV_FILE="$secret_env"
: >"$FAKE/argv.log"
if TEST_V1_SKIP_BUILD=1 dev_tool v1 run --rm bootstrap >/dev/null 2>&1; then
  if log_line_matches 'docker' '--env-file' "$secret_env" 'run --rm bootstrap'; then
    pass 'finding #8: the private env file is passed to Compose on the run'
  else
    fail "finding #8: the private env file did not reach Compose: $(cat "$FAKE/argv.log")"
  fi
  if log_line_matches 'IBEX_MEMORY_API_TOKEN=secret-token-value'; then
    pass 'finding #8: the provider reads the token from the private env file'
  else
    fail 'finding #8: the provider never read the token from the env file'
  fi
  if grep -Eq '^docker .*secret-token-value|^podman .*secret-token-value|^sudo .*secret-token-value' "$FAKE/argv.log"; then
    fail 'finding #8: the token appeared in a provider or sudo argv'
  else
    pass 'finding #8: the token never appears in an argv or sudo line'
  fi
else
  fail 'finding #8: a run with a private env file failed'
fi
chmod 0644 "$secret_env"
if output="$(TEST_V1_SKIP_BUILD=1 dev_tool v1 run --rm bootstrap 2>&1)"; then
  fail 'finding #8: a world-readable env file was accepted'
elif [[ "$output" != *'must be mode 0600'* ]]; then
  fail "finding #8: a world-readable env file failed for another reason: $output"
else
  pass 'finding #8: a private env file that is not 0600 is refused'
fi

# --- finding #1: an inherited process token does not shadow the extra env file -

new_case extra-env-file-process-env
mkdir -m 0700 "$FAKE/tmp/secret-boot"
secret_env="$FAKE/tmp/org-b-secret.env"
printf 'IBEX_V1_BOOTSTRAP_DIR=%s\nIBEX_MEMORY_API_TOKEN=org-b-token\n' "$FAKE/tmp/secret-boot" >"$secret_env"
chmod 0600 "$secret_env"
IBEX_V1_BOOTSTRAP_DIR="$FAKE/tmp/secret-boot"
IBEX_COMPOSE_EXTRA_ENV_FILE="$secret_env"
: >"$FAKE/argv.log"
if IBEX_MEMORY_API_TOKEN=org-a-token TEST_V1_SKIP_BUILD=1 dev_tool v1 run --rm bootstrap >/dev/null 2>&1; then
  if log_line_matches 'docker-effective-token org-b-token'; then
    pass 'finding #1: an inherited IBEX_MEMORY_API_TOKEN does not shadow the org-B extra env file'
  else
    fail "finding #1: the provider received the inherited token: $(grep 'docker-effective-token' "$FAKE/argv.log" | tail -1)"
  fi
  if grep -Eq '^docker .*org-a-token|^docker .*org-b-token|^podman .*org-a-token|^podman .*org-b-token|^sudo .*org-a-token|^sudo .*org-b-token' "$FAKE/argv.log"; then
    fail 'finding #1: a token value appeared in a provider or sudo argv'
  else
    pass 'finding #1: only the key name is unset on argv, never a token value'
  fi
else
  fail 'finding #1: a run with an inherited token and a private env file failed'
fi

# --- finding #2: Compose env-file syntax in the extra file --------------------

new_case extra-env-file-compose-syntax
mkdir -m 0700 "$FAKE/tmp/secret-boot"
secret_env="$FAKE/tmp/org-b-secret.env"
printf 'export\tIBEX_MEMORY_API_TOKEN=org-b-token\nMULTI="first line\nPATH=/not-a-key\nlast line"\n' >"$secret_env"
chmod 0600 "$secret_env"
IBEX_V1_BOOTSTRAP_DIR="$FAKE/tmp/secret-boot"
IBEX_COMPOSE_EXTRA_ENV_FILE="$secret_env"
: >"$FAKE/argv.log"
if IBEX_MEMORY_API_TOKEN=org-a-token TEST_V1_SKIP_BUILD=1 dev_tool v1 run --rm bootstrap >/dev/null 2>&1; then
  if log_line_matches 'docker-effective-token org-b-token'; then
    pass 'finding #2: an export<TAB> assignment in the extra env file unsets the inherited token'
  else
    fail "finding #2: an export<TAB> assignment did not win: $(grep 'docker-effective-token' "$FAKE/argv.log" | tail -1)"
  fi
  if log_line_matches 'docker-path' "$FAKE/bin"; then
    pass 'finding #2: a PATH line inside a multiline quoted value does not unset PATH'
  else
    fail "finding #2: a continuation line inside a multiline quoted value unset PATH: $(grep 'docker-path' "$FAKE/argv.log" | tail -1)"
  fi
  if grep -Eq '^docker .*org-a-token|^docker .*org-b-token|^podman .*org-a-token|^podman .*org-b-token|^sudo .*org-a-token|^sudo .*org-b-token' "$FAKE/argv.log"; then
    fail 'finding #2: a token value appeared in a provider or sudo argv'
  else
    pass 'finding #2: Compose env-file syntax still keeps token values off argv'
  fi
else
  fail 'finding #2: a run with a Compose-syntax env file failed'
fi

# --- finding #1: standalone podman-compose gets one merged env file ----------

new_case extra-env-file-podman-compose
PROVIDER=podman
touch "$FAKE/bin/podman-no-compose-version" "$FAKE/bin/podman-compose-bootstrap-service"
write_fake_podman_compose
boot="$FAKE/tmp/secret-boot"
mkdir -m 0700 "$boot"
printf 'IBEX_EDGE_PORT=8443\nPOSTGRES_PASSWORD=profile-secret\nIBEX_MEMORY_API_TOKEN=profile-token\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
secret_env="$FAKE/tmp/org-b-secret.env"
printf 'IBEX_MEMORY_API_TOKEN=org-b-token\nIBEX_V1_BOOTSTRAP_DIR=%s\n' "$boot" >"$secret_env"
chmod 0600 "$secret_env"
IBEX_V1_BOOTSTRAP_DIR="$boot"
IBEX_COMPOSE_EXTRA_ENV_FILE="$secret_env"
: >"$FAKE/argv.log"
run_rc=0
run_out="$(TEST_V1_SKIP_BUILD=1 dev_tool v1 run --rm bootstrap 2>&1)" || run_rc=$?
if (( run_rc == 0 )); then
  if python3 - "$FAKE/argv.log" <<'PY'
import sys

lines = open(sys.argv[1], encoding="utf-8", errors="replace").read().splitlines()
calls = [line for line in lines if line.startswith("podman-compose ")]
counts = [line for line in lines if line.startswith("podman-compose-envfile-count ")]
tokens = [line for line in lines if line.startswith("podman-compose-envfile-token ")]
if not calls or len(counts) != len(calls) or len(tokens) != len(calls):
    sys.exit(1)
if any(line.count("--env-file") != 1 for line in calls) or any(not line.endswith(" 1") for line in counts):
    sys.exit(1)
if any(not line.endswith(" org-b-token") for line in tokens):
    sys.exit(1)
if not any(" config" in line for line in calls) or not any(" run --rm bootstrap" in line for line in calls):
    sys.exit(1)
PY
  then
    pass 'finding #1 (podman-compose): render config and run each receive exactly one --env-file'
  else
    fail "finding #1 (podman-compose): an invocation did not receive exactly one --env-file: $(grep '^podman-compose ' "$FAKE/argv.log" || true)"
  fi
  merged_path="$(grep '^podman-compose-envfile-path ' "$FAKE/argv.log" | head -n 1 | awk '{print $2}')"
  if [[ -n "$merged_path" && "$merged_path" == "$FAKE/tmp/ibex-compose-env."* ]] \
    && grep -qx 'podman-compose-envfile-mode 600' "$FAKE/argv.log" \
    && ! grep '^podman-compose-envfile-mode ' "$FAKE/argv.log" | grep -qv ' 600$'; then
    pass 'finding #1 (podman-compose): the single merged env file is a private 0600 temp file'
  else
    fail "finding #1 (podman-compose): merged env file was '${merged_path:-<none>}' with modes $(grep '^podman-compose-envfile-mode ' "$FAKE/argv.log" | paste -sd ';' - || true)"
  fi
  profile_line="$(grep -n '^POSTGRES_PASSWORD=profile-secret$' "$FAKE/argv.log" | head -n 1 | cut -d: -f1)"
  profile_token_line="$(grep -n '^IBEX_MEMORY_API_TOKEN=profile-token$' "$FAKE/argv.log" | head -n 1 | cut -d: -f1)"
  extra_token_line="$(grep -n '^IBEX_MEMORY_API_TOKEN=org-b-token$' "$FAKE/argv.log" | head -n 1 | cut -d: -f1)"
  if [[ -n "$profile_line" && -n "$profile_token_line" && -n "$extra_token_line" ]] \
    && (( profile_line < profile_token_line && profile_token_line < extra_token_line )) \
    && log_line_matches 'podman-compose-envfile-token org-b-token'; then
    pass 'finding #1 (podman-compose): merged file keeps profile keys then extra keys with the extra token winning'
  else
    fail "finding #1 (podman-compose): merged env content order or effective token was wrong: $(grep '^podman-compose-envfile-token ' "$FAKE/argv.log" | tail -n 3 | paste -sd ';' - || true)"
  fi
  if grep -Eq '^podman-compose .*profile-secret|^podman-compose .*profile-token|^podman-compose .*org-b-token' "$FAKE/argv.log" \
    || grep '^podman-compose ' "$FAKE/argv.log" | grep -qF -- "$secret_env"; then
    fail 'finding #1 (podman-compose): a secret value or the original extra env path appeared in argv'
  else
    pass 'finding #1 (podman-compose): only the merged path reaches argv, never contents or the original extra path'
  fi
  if [[ ! -e "$merged_path" ]] && ! compgen -G "$FAKE/tmp/ibex-compose-env.*" >/dev/null; then
    pass 'finding #1 (podman-compose): the merged temp env file is removed after dev_tool exits'
  else
    fail "finding #1 (podman-compose): the merged temp env file was left behind at ${merged_path:-<unknown>}"
  fi
else
  fail "finding #1 (podman-compose): a run with a merged env file failed: ${run_out:-<no output>}"
fi

# --- finding #2: image plan uses the provider-effective naming environment ----

new_case image-plan-env-file
PROVIDER=podman
touch "$FAKE/bin/podman-no-compose-version"
write_fake_podman_compose
expected_dash="$(printf 'proxy\t%s-proxy\t1' "$IBEX_TEST_COMPOSE_PROJECT")"
expected_under="$(printf 'proxy\t%s_proxy\t1' "$IBEX_TEST_COMPOSE_PROJECT")"
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: a profile env-file PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT selects the provider dash separator'
else
  fail "finding #2: explicit env-file separator was not applied (got '${out:-}' expected '$expected_dash')"
fi
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT=true\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: an env-file aggregate PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT selects the provider dash separator'
else
  fail "finding #2: aggregate env-file separator was not applied (got '${out:-}' expected '$expected_dash')"
fi
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT=${SOME_OPERATOR_VAR}\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(SOME_OPERATOR_VAR=true dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: rootless env-file interpolation resolves against the operator process env'
else
  fail "finding #2: rootless env-file interpolation did not see the operator process env (got '${out:-}' expected '$expected_dash')"
fi
printf 'IBEX_EDGE_PORT=8443\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: a rootless process-env separator applies when the env file omits it'
else
  fail "finding #2: rootless process-env separator was not applied (got '${out:-}' expected '$expected_dash')"
fi
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=false dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: a rootless env-file PODMAN_* value wins over the process-env value'
else
  fail "finding #2: rootless env-file precedence was wrong (got '${out:-}' expected '$expected_dash')"
fi
# Standalone podman-compose receives one merged env-file layer in argument
# order, so a trailing extra file that omits the PODMAN key keeps the profile
# env file's key over the rootless process value; one that defines the key
# overrides the profile env file (later file wins).
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
extra_env="$FAKE/tmp/image-plan-extra.env"
printf 'IBEX_MEMORY_API_TOKEN=extra-token\n' >"$extra_env"
chmod 0600 "$extra_env"
IBEX_COMPOSE_EXTRA_ENV_FILE="$extra_env"
if out="$(PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=false dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: a trailing extra env file without the PODMAN key keeps the merged profile env-file key'
else
  fail "finding #2: trailing extra env file without the key lost the profile env-file key (got '${out:-}' expected '$expected_dash')"
fi
printf 'IBEX_MEMORY_API_TOKEN=extra-token\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=false\n' >"$extra_env"
chmod 0600 "$extra_env"
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true dev_tool v1 image-plan)" && [[ "$out" == "$expected_under" ]]; then
  pass 'finding #2: a trailing extra env file PODMAN key overrides the merged profile env-file key'
else
  fail "finding #2: trailing extra env file key did not win over the profile layer (got '${out:-}' expected '$expected_under')"
fi
printf 'IBEX_MEMORY_API_TOKEN=extra-token\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\n' >"$extra_env"
chmod 0600 "$extra_env"
printf 'IBEX_EDGE_PORT=8443\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: a trailing extra env file PODMAN key applies when the profile layer omits it'
else
  fail "finding #2: trailing extra env file key was not applied to the merged layer (got '${out:-}' expected '$expected_dash')"
fi
unset IBEX_COMPOSE_EXTRA_ENV_FILE
# A continuation line inside a multiline quoted profile value is data, not a
# separate PODMAN_* assignment; with no real setting the planner selects `_`.
printf 'IBEX_EDGE_PORT=8443\nMULTI="first line\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\nlast line"\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(dev_tool v1 image-plan)" && [[ "$out" == "$expected_under" ]]; then
  pass 'finding #2: a PODMAN line inside a multiline quoted env value does not select dash'
else
  fail "finding #2: a multiline quoted continuation line was misread as a separator assignment (got '${out:-}' expected '$expected_under')"
fi

new_case image-plan-rootful-env
PROVIDER=podman
IBEX_PODMAN_SUDO=1
touch "$FAKE/bin/compose-yaml-only"
printf 'IBEX_EDGE_PORT=8443\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
expected_dash="$(printf 'proxy\t%s-proxy\t1' "$IBEX_TEST_COMPOSE_PROJECT")"
expected_under="$(printf 'proxy\t%s_proxy\t1' "$IBEX_TEST_COMPOSE_PROJECT")"
if out="$(PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true dev_tool v1 image-plan)" && [[ "$out" == "$expected_under" ]]; then
  pass 'finding #2: a rootful sudo transport ignores the operator process-env separator'
else
  fail "finding #2: rootful process-env separator was applied (got '${out:-}' expected '$expected_under')"
fi
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=false dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: a rootful sudo transport still applies the env-file separator'
else
  fail "finding #2: rootful env-file separator was ignored (got '${out:-}' expected '$expected_dash')"
fi
# Env-file interpolation must not read the operator process environment across
# the rootful sudo boundary: SOME_OPERATOR_VAR is in the operator process
# environment here but dropped by sudo, so `${SOME_OPERATOR_VAR}` resolves empty
# and the provider used `_`.
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT=${SOME_OPERATOR_VAR}\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(SOME_OPERATOR_VAR=true dev_tool v1 image-plan)" && [[ "$out" == "$expected_under" ]]; then
  pass 'finding #2: rootful env-file interpolation does not see the operator process env'
else
  fail "finding #2: rootful env-file interpolation leaked the operator process env (got '${out:-}' expected '$expected_under')"
fi
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
if out="$(dev_tool v1 image-plan)" && [[ "$out" == "$expected_dash" ]]; then
  pass 'finding #2: a rootful literal env-file separator still selects dash'
else
  fail "finding #2: rootful literal env-file separator was not applied (got '${out:-}' expected '$expected_dash')"
fi
# Rootful drops the process env and loads only the last --env-file, so a
# trailing extra file without the key ignores both the profile file and the
# operator process value.
printf 'IBEX_EDGE_PORT=8443\nPODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
extra_env="$FAKE/tmp/image-plan-rootful-extra.env"
printf 'IBEX_MEMORY_API_TOKEN=extra-token\n' >"$extra_env"
chmod 0600 "$extra_env"
IBEX_COMPOSE_EXTRA_ENV_FILE="$extra_env"
if out="$(PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=true dev_tool v1 image-plan)" && [[ "$out" == "$expected_under" ]]; then
  pass 'finding #2: a rootful trailing extra env file without the PODMAN key ignores earlier env files and process env'
else
  fail "finding #2: rootful trailing extra env file without the key was wrong (got '${out:-}' expected '$expected_under')"
fi
unset IBEX_COMPOSE_EXTRA_ENV_FILE

new_case image-plan-rootful-podman-compose
PROVIDER=podman
IBEX_PODMAN_SUDO=1
touch "$FAKE/bin/podman-no-compose-version"
write_fake_podman_compose
if output="$(dev_tool v1 ps 2>&1)"; then
  fail 'finding #2: standalone rootful podman-compose was accepted'
elif [[ "$output" != *'podman-compose cannot target the rootful podman store'* ]]; then
  fail "finding #2: standalone rootful podman-compose failed for another reason: $output"
else
  pass 'finding #2: standalone rootful podman-compose refusal is preserved'
fi

# --- finding #19: bootstrap-dir stays read-only; create is its own command ---

new_case bootstrap-materialize
parent="$FAKE/tmp/journey-bootstrap-parent"
mkdir -m 0700 "$parent"
leaf="$parent/journey-leaf"
IBEX_V1_BOOTSTRAP_DIR="$leaf"
if dir="$(dev_tool v1 bootstrap-dir-create)" && [[ "$dir" == "$leaf" ]] && expect_mode "$leaf"; then
  pass 'finding #19: bootstrap-dir-create creates an absent leaf at 0700 under an existing parent'
else
  fail "finding #19: bootstrap-dir-create returned '${dir:-}' or did not create $leaf at 0700 ($("$REAL_STAT" -c %a -- "$leaf" 2>/dev/null))"
fi
readonly_leaf="$parent/readonly-leaf"
IBEX_V1_BOOTSTRAP_DIR="$readonly_leaf"
if dir="$(dev_tool v1 bootstrap-dir)" && [[ "$dir" == "$readonly_leaf" ]] && [[ ! -e "$readonly_leaf" ]]; then
  pass 'finding #19: bootstrap-dir still plans without creating the leaf'
else
  fail 'finding #19: bootstrap-dir created the leaf or failed to plan it'
fi
missing_leaf="$FAKE/tmp/absent-parent/leaf"
IBEX_V1_BOOTSTRAP_DIR="$missing_leaf"
if output="$(dev_tool v1 bootstrap-dir-create 2>&1)"; then
  fail 'finding #19: bootstrap-dir-create created a leaf under a missing parent'
elif [[ "$output" != *'parent must already exist'* ]]; then
  fail "finding #19: the missing-parent refusal did not name the parent rule: $output"
elif [[ -e "$missing_leaf" ]]; then
  fail 'finding #19: the missing-parent refusal created the leaf anyway'
else
  pass 'finding #19: bootstrap-dir-create refuses a missing parent and creates nothing'
fi

# --- bootstrap config helpers: image plan, network plan, bind mounts ---------

new_case compose-plans
FAKE_COMPOSE_CONFIG_JSON='{
  "name": "ibex-fake",
  "services": {
    "api": {"image": "ibex-api:local"},
    "bootstrap": {
      "image": "busybox:1.36",
      "volumes": [
        {"type": "bind", "source": "/host/private", "target": "/run/ibex"},
        "/host/short:/run/ibex:Z",
        {"type": "bind", "source": "/host/other", "target": "/var/lib"}
      ]
    },
    "proxy": {"build": {"context": "."}},
    "worker": {"build": {"context": "."}, "image": "custom-worker:tag"}
  },
  "networks": {
    "default": {"name": "ibex-fake-default"},
    "internal": {}
  }
}'
expected_image_plan="$(printf 'api\tibex-api:local\t0\nbootstrap\tbusybox:1.36\t0\nproxy\t%s-proxy\t1\nworker\tcustom-worker:tag\t1\n' "$IBEX_TEST_COMPOSE_PROJECT")"
if out="$(dev_tool v1 image-plan)" && [[ "$out" == "$expected_image_plan" ]]; then
  pass 'image-plan: build and plain services report their image references and build flags'
else
  fail "image-plan returned '${out:-}' instead of '$expected_image_plan'"
fi

expected_network_plan="$(printf 'default\tibex-fake-default\ninternal\tinternal\n')"
if out="$(dev_tool v1 network-plan)" && [[ "$out" == "$expected_network_plan" ]]; then
  pass 'network-plan: reports the network key and effective name'
else
  fail "network-plan returned '${out:-}' instead of '$expected_network_plan'"
fi

expected_binds="$(printf '/run/ibex\t/host/private\n/run/ibex\t/host/short\n')"
if out="$(dev_tool v1 bootstrap-binds)" && [[ "$out" == "$expected_binds" ]]; then
  pass 'bootstrap-binds: reads both docker-object and short-string bind mounts'
else
  fail "bootstrap-binds returned '${out:-}' instead of '$expected_binds'"
fi

# --- yaml python definitions: no shadowing and absolute interpreter path -----

new_case yaml-python-identity
if [[ "$(grep -c '^v1_yaml_python()' "$DEV_TOOL_PATH")" -eq 1 ]] \
  && grep -q '^v1_compose_yaml_python()' "$DEV_TOOL_PATH" \
  && grep -q 'py="$(v1_compose_yaml_python)"' "$DEV_TOOL_PATH"; then
  pass 'yaml python: one v1_yaml_python definition and the compose path uses v1_compose_yaml_python'
else
  fail 'yaml python: v1_yaml_python is duplicated or the compose path does not use v1_compose_yaml_python'
fi
cat >"$FAKE/bin/fake-python" <<'SH'
#!/usr/bin/env bash
if [[ "${2:-}" == "import yaml" ]]; then
  exit 0
fi
exit 1
SH
chmod +x "$FAKE/bin/fake-python"
cat >"$FAKE/bin/podman-compose" <<'SH'
#!/usr/bin/env fake-python
print("unused")
SH
chmod +x "$FAKE/bin/podman-compose"
if out="$(PATH="$FAKE/bin:$PATH" bash -c 'set --; source "$0" >/dev/null; v1_compose_yaml_python' "$DEV_TOOL_PATH")" \
  && [[ "$out" == "$FAKE/bin/fake-python" ]] && [[ "$out" == /* ]]; then
  pass 'yaml python: a non-absolute shebang interpreter resolves to an absolute path'
else
  fail "yaml python: the shebang fallback returned '${out:-}'"
fi
rm -f "$FAKE/bin/podman-compose"
ln -s "$FAKE/bin/fake-python" "$FAKE/bin/python3"
if out="$(PATH="$FAKE/bin:$PATH" bash -c 'set --; source "$0" >/dev/null; v1_compose_yaml_python' "$DEV_TOOL_PATH")" \
  && [[ "$out" == "$FAKE/bin/python3" ]] && [[ "$out" == /* ]]; then
  pass 'yaml python: the compose python3 fallback resolves to an absolute path'
else
  fail "yaml python: the compose python3 fallback returned '${out:-}'"
fi
if out="$(PATH="$FAKE/bin:$PATH" bash -c 'set --; source "$0" >/dev/null; v1_yaml_python' "$DEV_TOOL_PATH")" \
  && [[ "$out" == "$FAKE/bin/python3" ]] && [[ "$out" == /* ]]; then
  pass 'yaml python: the repo-guards v1_yaml_python resolves python3 to an absolute path'
else
  fail "yaml python: v1_yaml_python returned '${out:-}'"
fi
rm -f "$FAKE/bin/python3" "$FAKE/bin/fake-python"

# --- finding #31: pg-env failure paths ---------------------------------------

new_case pg-env-ps-fail
FAKE_PS_FAIL=1
if out="$(dev_tool v1 pg-env 2>&1)"; then
  fail 'pg-env: compose ps failure was reported as success'
elif [[ "$out" != *'cannot determine whether the postgres container is running'* ]]; then
  fail "pg-env: compose ps failure had an unexpected message: $out"
else
  pass 'pg-env: a compose ps failure returns non-zero with the expected message'
fi

new_case pg-env-exec-fail
FAKE_PS_RUNNING="cid-1"
FAKE_EXEC_FAIL=1
if out="$(dev_tool v1 pg-env 2>&1)"; then
  fail 'pg-env: container exec failure was reported as success'
elif [[ "$out" != *'cannot read POSTGRES_USER/POSTGRES_DB from the running postgres container'* ]]; then
  fail "pg-env: container exec failure had an unexpected message: $out"
else
  pass 'pg-env: a container exec failure returns non-zero with the expected message'
fi

new_case pg-env-empty
FAKE_PS_RUNNING="cid-1"
FAKE_PG_EMPTY=1
if out="$(dev_tool v1 pg-env 2>&1)"; then
  fail 'pg-env: empty container output was reported as success'
elif [[ "$out" != *'the running postgres container returned an empty POSTGRES_USER/POSTGRES_DB'* ]]; then
  fail "pg-env: empty container output had an unexpected message: $out"
else
  pass 'pg-env: empty POSTGRES_USER/POSTGRES_DB output returns non-zero with the expected message'
fi

# --- finding #31: the running container's PG settings beat .env --------------

new_case pg-env-container
printf 'IBEX_EDGE_PORT=8443\nPOSTGRES_USER=envuser\nPOSTGRES_DB=envdb\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
FAKE_PG_USER=journeyuser
FAKE_PG_DB=journeydb
FAKE_PS_RUNNING="cid-1"
if out="$(dev_tool v1 pg-env)" && [[ "$out" == $'journeyuser\tjourneydb' ]]; then
  pass 'finding #31: pg-env reads the running container, not .env'
else
  fail "finding #31: pg-env returned '${out:-}' instead of the container's journeyuser/journeydb"
fi
: >"$FAKE/argv.log"
if dev_tool v1 pg-exec "SELECT 1" >/dev/null 2>&1; then
  if log_line_matches 'docker' 'psql' '-U journeyuser' '-d journeydb' 'SELECT 1'; then
    pass 'finding #31: pg-exec queries with the container user/database'
  else
    fail "finding #31: pg-exec did not use the container settings: $(cat "$FAKE/argv.log")"
  fi
else
  fail 'finding #31: pg-exec failed'
fi
: >"$FAKE/argv.log"
if ids="$(dev_tool v1 ids)" \
  && [[ "$ids" == *'"org_id":"11111111-1111-4111-8111-111111111111"'* ]] \
  && [[ "$ids" == *'"agent_id":"22222222-2222-4222-8222-222222222222"'* ]] \
  && log_line_matches 'docker' 'psql' '-U journeyuser' '-d journeydb'; then
  pass 'finding #31: v1 ids resolves its queries with the container settings, not .env'
else
  fail "finding #31: v1 ids did not use the container settings: ${ids:-<empty>} / $(cat "$FAKE/argv.log")"
fi
: >"$FAKE/argv.log"
if dev_tool v1 pg-exec-rows '|' "SELECT 1" >/dev/null 2>&1; then
  if log_line_matches 'docker' 'psql' '-U journeyuser' '-d journeydb' '-F |' 'SELECT 1'; then
    pass 'finding #31: pg-exec-rows uses the container settings and the requested separator'
  else
    fail "finding #31: pg-exec-rows did not use the container settings: $(cat "$FAKE/argv.log")"
  fi
else
  fail 'finding #31: pg-exec-rows failed'
fi
FAKE_PS_RUNNING=""
if out="$(dev_tool v1 pg-env)" && [[ "$out" == $'envuser\tenvdb' ]]; then
  pass 'finding #31: pg-env falls back to .env only when no postgres container is running'
else
  fail "finding #31: the absent-container fallback returned '${out:-}' instead of the .env values"
fi

# --- finding #8: the token also crosses rootful sudo, last --env-file wins ----

new_case extra-env-file-rootful
mkdir -m 0700 "$FAKE/tmp/secret-boot"
secret_env="$FAKE/tmp/org-b-secret.env"
printf 'IBEX_V1_BOOTSTRAP_DIR=%s\nIBEX_MEMORY_API_TOKEN=secret-token-value\n' "$FAKE/tmp/secret-boot" >"$secret_env"
chmod 0600 "$secret_env"
printf 'IBEX_EDGE_PORT=8443\nIBEX_MEMORY_API_TOKEN=profile-token\n' >"$FAKE/repo/infra/compose/v1-single-node/.env"
IBEX_V1_BOOTSTRAP_DIR="$FAKE/tmp/secret-boot"
IBEX_COMPOSE_EXTRA_ENV_FILE="$secret_env"
IBEX_PODMAN_SUDO=1
PROVIDER=podman
: >"$FAKE/argv.log"
if TEST_V1_SKIP_BUILD=1 dev_tool v1 run --rm bootstrap >/dev/null 2>&1; then
  if log_line_matches 'sudo -n env' 'podman compose' '--env-file' "$secret_env" 'run --rm bootstrap'; then
    pass 'finding #8 (rootful): the private env file reaches Compose through sudo'
  else
    fail "finding #8 (rootful): the private env file did not reach Compose: $(cat "$FAKE/argv.log")"
  fi
  if log_line_matches 'docker-envfile-token secret-token-value' \
    && ! grep -q 'docker-envfile-token profile-token' "$FAKE/argv.log"; then
    pass 'finding #8 (rootful): the extra env file overrides the profile token (last --env-file wins)'
  else
    fail "finding #8 (rootful): the profile token won or the token was unset: $(grep 'docker-envfile-token' "$FAKE/argv.log" | tail -3)"
  fi
  if grep -Eq '^sudo .*secret-token-value|^podman .*secret-token-value|^docker .*secret-token-value' "$FAKE/argv.log"; then
    fail 'finding #8 (rootful): the token appeared in an argv or sudo line'
  else
    pass 'finding #8 (rootful): the token never appears in an argv or sudo line'
  fi
else
  fail 'finding #8 (rootful): the run with a private env file failed'
fi

# --- finding #20: down and exec also carry the explicit project -------------

new_case project-across-sudo-teardown
IBEX_PODMAN_SUDO=1
PROVIDER=podman
: >"$FAKE/argv.log"
if TEST_V1_SKIP_BUILD=1 dev_tool v1 down >/dev/null 2>&1 \
  && log_line_matches 'sudo -n env' 'podman compose' "-p $IBEX_TEST_COMPOSE_PROJECT" ' down'; then
  pass 'finding #20: teardown carries the explicit project across sudo'
else
  fail "finding #20: v1 down did not carry the project: $(cat "$FAKE/argv.log")"
fi
: >"$FAKE/argv.log"
if dev_tool v1 exec -T postgres true >/dev/null 2>&1 \
  && log_line_matches 'sudo -n env' 'podman compose' "-p $IBEX_TEST_COMPOSE_PROJECT" ' exec'; then
  pass 'finding #20: exec carries the explicit project across sudo'
else
  fail "finding #20: v1 exec did not carry the project: $(cat "$FAKE/argv.log")"
fi

new_case invalid-project
saved_project="$IBEX_TEST_COMPOSE_PROJECT"
IBEX_TEST_COMPOSE_PROJECT='Bad/Name'
if output="$(dev_tool v1 ps 2>&1)"; then
  fail 'finding #20: an invalid project name was accepted'
elif [[ "$output" != *'invalid COMPOSE_PROJECT_NAME'* ]]; then
  fail "finding #20: an invalid project name failed for another reason: $output"
else
  pass 'finding #20: an invalid project name is refused before Compose runs'
fi
IBEX_TEST_COMPOSE_PROJECT="$saved_project"

if (( FAILURES > 0 )); then
  echo "dev-tool tests: $FAILURES FAILED" >&2
  exit 1
fi
echo 'dev-tool tests: PASS'
