#!/usr/bin/env bash
# C2b/B2 integrated journey: write -> search -> chat -> console, with evidence.
#
# This script orchestrates and asserts; it does not implement product behaviour.
# It drives the v1-single-node profile through the pass-throughs that
# dev-tool.sh owns (`v1 image-plan`, `v1 engine`, `v1 exec`, `v1 run`, `v1 ids`,
# `v1 read-pat`) so the .env, Compose project name, runtime selection and
# bootstrap-directory guard stay in one place. `v1 exec` and `v1 run` pass
# arbitrary argv into the project's containers and are NOT read-only; the
# journey keeps them because the bootstrap and the one-shots run in the
# project's containers.
#
# The journey runs in its own Compose project by default (`ibex-b2-journey`).
# A journey that adopts an existing stack can inherit stale credentials, write
# into another operator's data, or tear down a stack it did not start, so the
# default is a dedicated project rather than the compose file's name.
# IBEX_JOURNEY_PROJECT is the explicit override for an operator who really means
# to target an existing project; an explicitly targeted project that already has
# a Postgres volume is refused early unless IBEX_JOURNEY_ALLOW_EXISTING_VOLUME=1
# says so. The default project's own volume is reused on a rerun.
#
# The journey exports its own private bootstrap bind directory under the
# operator's state directory. The Compose file mounts IBEX_V1_BOOTSTRAP_DIR at
# /run/ibex, so this run writes its PAT there and never into the profile's
# infra/compose/v1-single-node/bootstrap directory. The run asserts that the
# resolved directory and every rendered /run/ibex bind agree before it starts
# anything.
#
# The semantic topic carries a run-unique, letter-only code derived from the run
# id, so a rerun against the same volume stays deterministic: the paraphrase
# cannot collide with an earlier memory and rank 1 is not a near-tie.
#
# Compose derives a service's image name from the project, so a fresh project
# has no images even when the same build exists under another project's name.
# Before chunk A the journey renders the compose config, finds every service
# with a build: section, and checks its project-prefixed image; it builds only
# the missing ones (or all of them when IBEX_JOURNEY_BUILD=1 explicitly forces
# it). An existing complete image set is reused, so a repeat run does not spend
# the build time again.
#
# Compose may warn that a manually seeded tei-cache volume "was not created by
# Docker Compose". That is expected and harmless: the warning is about the
# volume's creator label, and a cache pre-seeded for the same pinned bge-m3
# revision is exactly what the gate wants to measure. The harness never deletes
# it.
#
# The host this runs on is memory-tight, so before anything starts the journey
# checks host MemAvailable against the measured TEI peak plus the
# application-plane reserve (10,508 MiB by default, overridable with
# IBEX_JOURNEY_MIN_AVAILABLE_MB). Below it the run writes outcome
# `blocked-capacity` with the measured/required/shortfall numbers and exits
# non-zero without taking the lock or touching a container. Above it the
# profile is started in six gated chunks and the run refuses to continue below
# the application-plane reserve (2048 MiB by default). TEI (the CPU embedding
# server) is the largest consumer:
# after it is healthy it is forced through one real embed request and its cgroup
# memory peak must stay under the documented-footprint cap (8,900 MiB). If it
# cannot fit, the run stops, writes outcome `blocked-memory` with the measured
# numbers, and exits non-zero. There is no degraded mode.
#
# Scope of this record: with the profile's default IBEX_LLM_MODE=mock, the run
# establishes transport and pipeline plumbing — edge TLS/routing, PAT auth and
# tenant scoping, memory write/search (including embedding retrieval), context
# assembly and evidence attribution, the console BFF session/read, and a real
# cross-tenant boundary against a second organization provisioned through the
# product's own bootstrap. It does NOT establish LLM model quality, answer
# quality, production readiness, capacity, latency SLOs, or real-provider
# behavior/cost. The mock provider returns a fixed body; do not read this record
# as a model or production claim. run.md and run.json carry the scope explicitly.
set -euo pipefail

# Every file this run creates is a credential or an artifact; keep the default
# mode private. The evidence directory and run.json are not secrets, but 0600 is
# a safe default and the cookie jar, curl config and PAT envelope all land here.
umask 077

# Shared literals used across the journey (single definition avoids drift).
CHUNK_A="chunk-A"
STEP_IMAGES="images"
STEP_DB_IDENTITY="db-identity"
STEP_CHAT_SKIP="chat-skip"
STEP_SECOND_ORG_WRITE="second-org-write"
JSON_CONTENT_TYPE="Content-Type: application/json"

# Narrow test hook: stop after chunk A (the private bootstrap bind and the PAT
# the bootstrap writes there) so the ownership invariant can be proved without
# starting the application plane.
THROUGH=""
RENDER_DIR=""
while (( $# )); do
  case "$1" in
    --through) THROUGH="${2:-}"; shift 2 ;;
    --through=*) THROUGH="${1#*=}"; shift ;;
    render)
      RENDER_DIR="${2:-}"
      if [[ -z "$RENDER_DIR" ]]; then
        printf 'usage: %s render <evidence-dir>\n' "$0" >&2
        exit 2
      fi
      shift 2 ;;
    *) printf 'unknown argument: %s\n' "$1" >&2; exit 2 ;;
  esac
done
if [[ -n "$THROUGH" && "$THROUGH" != "$CHUNK_A" ]]; then
  printf 'unsupported --through value: %s (only %s is supported)\n' "$THROUGH" "$CHUNK_A" >&2
  exit 2
fi
if [[ -n "$RENDER_DIR" && -n "$THROUGH" ]]; then
  printf 'render does not accept --through\n' >&2
  exit 2
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEV_TOOL="$ROOT_DIR/infra/scripts/dev-tool.sh"
export DEV_TOOL
COMPOSE_FILE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
V1_ENV="$ROOT_DIR/infra/compose/v1-single-node/.env"
CA_FILE="$ROOT_DIR/infra/compose/v1-single-node/secrets/ca.crt"
DOTENV="$ROOT_DIR/infra/scripts/lib/dotenv.py"

# Application-plane reserve floor. The plan reserved 3 GiB. Measurement of the
# full profile on this host class put the application plane — every service
# except TEI, whose footprint is measured separately — at ~1.2-1.4 GiB, and a
# 2 GiB floor leaves headroom above that plane while the reference 16 GB host
# keeps several GiB free. 2 GiB is therefore a measured floor for this host
# class, not the plan's original 3 GiB. IBEX_JOURNEY_RESERVE_MB raises it on a
# host with a larger plane and is recorded in the evidence as an override.
RESERVE_MB="${IBEX_JOURNEY_RESERVE_MB:-2048}"
if [[ ! "$RESERVE_MB" =~ ^[1-9][0-9]{0,6}$ ]]; then
  printf 'invalid IBEX_JOURNEY_RESERVE_MB %q: expected a positive base-10 integer number of MiB (no leading zeros)\n' "$RESERVE_MB" >&2
  exit 2
fi
RESERVE_KB=$((RESERVE_MB * 1024))
# TEI (bge-m3 CPU) is documented at roughly 8 GB RSS (ADR-0097 and the
# deployment doc). The cap is that documented footprint plus a small margin, so
# the gate tests whether the host can run the documented profile — not an
# arbitrary number below it. Override with IBEX_V1_JOURNEY_TEI_MAX_MB only when
# the documented footprint itself changes.
TEI_CAP_MIB="${IBEX_V1_JOURNEY_TEI_MAX_MB:-8900}"
if [[ ! "$TEI_CAP_MIB" =~ ^[1-9][0-9]{0,6}$ ]]; then
  printf 'invalid IBEX_V1_JOURNEY_TEI_MAX_MB %q: expected a positive base-10 integer number of MiB (no leading zeros)\n' "$TEI_CAP_MIB" >&2
  exit 2
fi
TEI_CAP_BYTES=$((TEI_CAP_MIB * 1024 * 1024))
# Pre-start host capacity requirement. The only recorded full-profile pass
# (8acb84d5f870: staging+mock, reused images) started with 10,834,436 kB
# MemAvailable and measured a TEI cgroup peak of 8,869,998,592 bytes
# (8,459.09 MiB, rounded up to 8,460 MiB). Requiring that measured peak plus
# the application-plane reserve before anything starts is 10,508 MiB
# (10,760,192 kB). A host below it cannot be shown to hold the documented
# profile, so the journey blocks with outcome `blocked-capacity` without
# acquiring the lock or touching a container.
# IBEX_JOURNEY_MIN_AVAILABLE_MB overrides the total when an operator knowingly
# accepts a different capacity posture.
TEI_MEASURED_PEAK_MIB=8460
# `--through chunk-A` verifies the stateful services and bootstrap/PAT
# ownership and exits before TEI starts, so it needs only the application-plane
# reserve; a full run additionally reserves the measured TEI peak.
if [[ "$THROUGH" == "$CHUNK_A" ]]; then
  CAPACITY_TEI_MIB=0
else
  CAPACITY_TEI_MIB="$TEI_MEASURED_PEAK_MIB"
  if (( TEI_CAP_MIB < CAPACITY_TEI_MIB )); then
    CAPACITY_TEI_MIB="$TEI_CAP_MIB"
  fi
fi
CAPACITY_REQUIRED_DEFAULT_MB=$((RESERVE_MB + CAPACITY_TEI_MIB))
CAPACITY_REQUIRED_MB="${IBEX_JOURNEY_MIN_AVAILABLE_MB:-$CAPACITY_REQUIRED_DEFAULT_MB}"
if [[ ! "$CAPACITY_REQUIRED_MB" =~ ^[1-9][0-9]{0,6}$ ]]; then
  printf 'invalid IBEX_JOURNEY_MIN_AVAILABLE_MB %q: expected a positive base-10 integer number of MiB (no leading zeros)\n' "$CAPACITY_REQUIRED_MB" >&2
  exit 2
fi
CAPACITY_REQUIRED_KB=$((CAPACITY_REQUIRED_MB * 1024))
TEI_TIMEOUT="${IBEX_JOURNEY_TEI_TIMEOUT:-7200}"
# A single readiness attempt and the one forced embed are bounded; the overall
# TEI readiness deadline remains TEI_TIMEOUT, checked between bounded attempts.
PROBE_TIMEOUT="${IBEX_JOURNEY_PROBE_TIMEOUT:-15}"
TEI_WARMUP_TIMEOUT="${IBEX_JOURNEY_TEI_WARMUP_TIMEOUT:-300}"
CHAT_MAX_ATTEMPTS="${IBEX_JOURNEY_CHAT_ATTEMPTS:-5}"
EVIDENCE_POLL_SECONDS="${IBEX_JOURNEY_EVIDENCE_POLL:-20}"

# `v1 up` would rebuild every build service. The journey instead checks the
# project-prefixed images and builds only the missing ones (see ensure_images),
# so an unchanged repeat run is cheap. IBEX_V1_SKIP_BUILD keeps `v1 up` from
# rebuilding behind that check.
export IBEX_V1_SKIP_BUILD=1

# Isolated Compose project. The compose file's own `name:` is shared with the
# operator's real installation; inheriting it is how a journey adopted a stale
# Postgres volume whose password no longer matched `.env`. Setting
# COMPOSE_PROJECT_NAME here also overrides the file's `name:` for every compose
# call this script makes (the dev-tool pass-throughs inherit it).
JOURNEY_PROJECT_DEFAULT="ibex-b2-journey"
if [[ -n "${IBEX_JOURNEY_PROJECT:-}" ]]; then
  JOURNEY_PROJECT="$IBEX_JOURNEY_PROJECT"
  JOURNEY_PROJECT_EXPLICIT=1
else
  JOURNEY_PROJECT="$JOURNEY_PROJECT_DEFAULT"
  JOURNEY_PROJECT_EXPLICIT=0
fi
# Validate before interpolating the name into any host path. Compose's own rule:
# lowercase letters, digits, underscores or hyphens, starting with a letter or
# digit. A leading slash or `..` must never reach the filesystem.
if [[ ! "$JOURNEY_PROJECT" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  printf 'invalid project name %q: Compose project names must match [a-z0-9][a-z0-9_-]* (lowercase letters, digits, underscore or hyphen; begin with a letter or digit)\n' "$JOURNEY_PROJECT" >&2
  exit 2
fi
export COMPOSE_PROJECT_NAME="$JOURNEY_PROJECT"
# The profile's own bootstrap directory is never this run's bind source; it is
# named here only so the rendered-config assertion can prove the mount does not
# point inside it.
# The project-scoped journey lock lives in its own sourced library so the
# exclusion, ownership and symlink rules are unit-testable without a stack.
# shellcheck source=lib/journey-lock.sh
source "$ROOT_DIR/infra/scripts/lib/journey-lock.sh"

# The pure decisions (provenance, HTTP metadata, scope, leak scan) live in one
# module; the shell calls this path so there is exactly one implementation.
JOURNEY_RULES="$ROOT_DIR/infra/scripts/lib/journey_rules.py"
export JOURNEY_RULES

PROFILE_BOOTSTRAP_DIR="$ROOT_DIR/infra/compose/v1-single-node/bootstrap"
# The journey's private bind directory. It sits under the operator's state
# directory (inside HOME), which the shared resolver accepts; the project name
# keeps two journeys from colliding.
# A trailing separator in XDG_STATE_HOME would build "//ibex/..." and the shared
# resolver rejects that path; strip it here and keep the resolver's own checks.
journey_state_root="${XDG_STATE_HOME:-$HOME/.local/state}"
while [[ "$journey_state_root" == */ && "$journey_state_root" != "/" ]]; do
  journey_state_root="${journey_state_root%/}"
done
JOURNEY_BOOTSTRAP_DIR="${journey_state_root}/ibex/journey-bootstrap/${JOURNEY_PROJECT}"
export IBEX_V1_BOOTSTRAP_DIR="$JOURNEY_BOOTSTRAP_DIR"

# image_exists REF reports whether the selected engine has the image locally.
image_exists() {
  local name="$1"
  "${ENGINE[@]}" image inspect "$name" >/dev/null 2>&1
}

# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------
log() { printf '%s\n' "$*" >&2; }

# dev-tool.sh is tracked non-executable; the Makefile always runs it with bash.
# Invoke it the same way so a checkout without the execute bit still works.
dev_tool() { bash "$DEV_TOOL" "$@"; }

# Engine binary for the few direct reads (volumes, images, cgroup memory).
# dev-tool owns the docker/podman and rootful-podman (`sudo -n podman`)
# resolution, so the journey does not re-derive it. The value may be multi-word;
# read splits it into an argv array.
ENGINE_RAW="$(dev_tool v1 engine 2>/dev/null || true)"
read -r -a ENGINE <<<"$ENGINE_RAW" || true

now_utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
compact_utc() { date -u +%Y%m%dT%H%M%SZ; }

uuid4() { python3 -c 'import uuid; print(uuid.uuid4())'; }

json_str() { local value="$1"; python3 -c 'import json, sys; print(json.dumps(sys.argv[1]))' "$value"; }

env_val() {
  local key="$1" fallback="${2:-}"
  local value
  value="$(python3 "$DOTENV" "$key" <"$V1_ENV" 2>/dev/null || true)"
  printf '%s\n' "${value:-$fallback}"
}

mem_available_kb() {
  awk '/^MemAvailable:/{print $2}' /proc/meminfo
}
mem_total_kb() {
  awk '/^MemTotal:/{print $2}' /proc/meminfo
}
swap_used_kb() {
  awk '/^SwapTotal:/{t=$2} /^SwapFree:/{f=$2} END{print t-f}' /proc/meminfo
}

# json_get FILE dotted.path -> prints the value (booleans as true/false), empty
# when absent. It never prints a whole document, so a response body's content
# cannot reach the artifact by accident.
json_get() {
  local file="$1" path="$2"
  python3 - "$file" "$path" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        cur = json.load(handle)
except (OSError, ValueError):
    print("")
    raise SystemExit(0)
for part in sys.argv[2].split("."):
    if isinstance(cur, dict):
        cur = cur.get(part)
    elif isinstance(cur, list):
        try:
            cur = cur[int(part)]
        except (ValueError, IndexError):
            cur = None
    else:
        cur = None
    if cur is None:
        break
if cur is None:
    print("")
elif isinstance(cur, bool):
    print("true" if cur else "false")
else:
    print(cur)
PY
}

# json_ok FILE -> exit 0 when FILE holds a JSON document. A response that is not
# JSON (an HTML error page, a proxy page, a truncated body) is not something to
# parse and hope: the caller reports its status, content type and length and
# stops, so a decode error never surfaces as a traceback.
json_ok() {
  local file="$1"
  python3 - "$file" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        json.load(handle)
except (OSError, ValueError):
    sys.exit(1)
PY
}

# journey_fallback_retryable REASON -> 0 only for a stable transient ContextService
# fallback reason. The proxy's boolean fallback header cannot tell a cold-path
# timeout from a permanent auth/validation failure, so an empty or unknown
# reason fails the leg instead of being retried.
journey_fallback_retryable() {
  case "${1:-}" in
    DeadlineExceeded | Unavailable | Canceled) return 0 ;;
    *) return 1 ;;
  esac
}

# journey_chat_should_retry ATTEMPT MAX FALLBACK REASON -> 0 only when the
# attempt budget remains, the response is a fallback, and the producer labelled
# the fallback with a transient reason.
journey_chat_should_retry() {
  local attempt="$1" max="$2" fallback="$3" reason="$4"
  [[ "$fallback" == "true" ]] || return 1
  (( attempt < max )) || return 1
  journey_fallback_retryable "$reason"
}

# journey_search_scores_ok SEM EXACT -> 0 when both similarities are finite
# numbers, the paraphrase score stays in its non-exact band (0.5 < sem < 0.999),
# and the exact-content query scores strictly higher than the paraphrase
# (exact 1.0 is accepted). A non-numeric score fails closed instead of being
# compared by a shell string test.
journey_search_scores_ok() {
  python3 -c '
import math
import sys

try:
    sem = float(sys.argv[1])
    exact = float(sys.argv[2])
except (TypeError, ValueError):
    sys.exit(1)
if not (math.isfinite(sem) and math.isfinite(exact)):
    sys.exit(1)
sys.exit(0 if 0.5 < sem < 0.999 and sem < exact else 1)
' "${1:-}" "${2:-}"
}

# journey_memory_match_flags FILE EXPECTED_ID EXPECTED_AGENT -> prints
# "id_match|agent_match" (true/false) from the body's top-level id and agent_id.
# An empty expected value or unparseable body yields false|false: it fails
# closed instead of matching an absent field.
journey_memory_match_flags() {
  local file="$1" expected_id="$2" expected_agent="$3" got_id got_agent
  local id_match=false agent_match=false
  if [[ -n "$expected_id" && -n "$expected_agent" ]] && json_ok "$file"; then
    got_id="$(json_get "$file" id)"
    got_agent="$(json_get "$file" agent_id)"
    [[ "$got_id" == "$expected_id" ]] && id_match=true
    [[ "$got_agent" == "$expected_agent" ]] && agent_match=true
  fi
  printf '%s|%s\n' "$id_match" "$agent_match"
}

# journey_memory_body_matches FILE EXPECTED_ID EXPECTED_AGENT -> 0 when FILE is
# JSON and carries exactly that top-level id and agent_id.
journey_memory_body_matches() {
  local file="$1" expected_id="$2" expected_agent="$3" flags id_match agent_match
  [[ -n "$expected_id" && -n "$expected_agent" ]] || return 1
  json_ok "$file" || return 1
  flags="$(journey_memory_match_flags "$file" "$expected_id" "$expected_agent")"
  IFS='|' read -r id_match agent_match <<<"$flags" || true
  [[ "$id_match" == "true" && "$agent_match" == "true" ]]
}

# header_value FILE NAME -> last matching header value, case-insensitively.
header_value() {
  local file="$1" name="$2"
  python3 - "$file" "$name" <<'PY'
import sys
from pathlib import Path

try:
    raw = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
except OSError:
    print("")
    raise SystemExit(0)
name = sys.argv[2].lower()
value = ""
for line in raw.splitlines():
    head, sep, tail = line.partition(":")
    if sep and head.strip().lower() == name:
        value = tail.strip()
print(value)
PY
}

# chat_body_ok FILE -> 0 when choices[0].message.role == assistant and content
# is a non-empty string.
chat_body_ok() {
  local file="$1"
  python3 - "$file" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        payload = json.load(handle)
except (OSError, ValueError):
    sys.exit(1)
choices = payload.get("choices") if isinstance(payload, dict) else None
if not isinstance(choices, list) or not choices:
    sys.exit(1)
message = choices[0].get("message") if isinstance(choices[0], dict) else None
if not isinstance(message, dict) or message.get("role") != "assistant":
    sys.exit(1)
sys.exit(0 if isinstance(message.get("content"), str) and message["content"] else 1)
PY
}

port_free() {
  local port="$1"
  python3 - "$port" <<'PY'
import socket
import sys

port = int(sys.argv[1])
for host in ("127.0.0.1", "0.0.0.0"):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
    except OSError:
        sys.exit(1)
    finally:
        sock.close()
sys.exit(0)
PY
}

# ---------------------------------------------------------------------------
# Artifact state. The state lives in a private temp dir and is finalized into
# OUT_DIR/run.json + run.md, so an aborted run still leaves a faithful partial
# record. Only ids, counts, ranks, similarities and digests are stored: never a
# PAT, cookie, CSRF token, authorization header, DB password, container env, or
# memory content.
# ---------------------------------------------------------------------------
STATE_FILE=""
ARTIFACT_FINALIZED=0
OUT_DIR=""
SECRET_ENV_FILE=""
LOG_FILE=""
PASS_LINES=()

artifact_set() {
  local path="$1" value="$2"
  python3 - "$STATE_FILE" "$path" "$value" <<'PY'
import json
import sys

path, raw = sys.argv[2], sys.argv[3]
with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)
cur = doc
parts = path.split(".")
for part in parts[:-1]:
    nxt = cur.get(part)
    if not isinstance(nxt, dict):
        nxt = {}
        cur[part] = nxt
    cur = nxt
cur[parts[-1]] = json.loads(raw)
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump(doc, handle, indent=2, sort_keys=True)
PY
}

artifact_append() {
  local path="$1" value="$2"
  python3 - "$STATE_FILE" "$path" "$value" <<'PY'
import json
import os
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)
cur = doc
parts = sys.argv[2].split(".")
for part in parts[:-1]:
    nxt = cur.get(part)
    if not isinstance(nxt, dict):
        nxt = {}
        cur[part] = nxt
    cur = nxt
items = cur.get(parts[-1])
if not isinstance(items, list):
    items = []
    cur[parts[-1]] = items
items.append(json.loads(sys.argv[3]))
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump(doc, handle, indent=2, sort_keys=True)
PY
}

# render_run_md reads a recorded run.json and writes run.md from it. Both the
# finalizer and the `render <evidence-dir>` command use this one generator, so a
# committed artifact can be reproduced without running the stack. Sections are
# explicit blocks joined with one blank line: the output never contains two
# consecutive blank lines and never ends with a blank line.
render_run_md() {
  local run_json="$1" run_md="$2"
  python3 - "$run_json" "$run_md" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)

legs = doc.get("legs", {})


def block(*lines):
    out = []
    for line in lines:
        if line == "":
            if not out or out[-1] == "":
                continue
            out.append("")
        else:
            out.append(line)
    while out and out[-1] == "":
        out.pop()
    return out


def row(label, value):
    return f"| {label} | {value} |"


sections = []

header = [
    "# C2b/B2 integrated journey",
    "",
    f"- outcome: **{doc.get('outcome')}**",
    f"- failing step: `{doc.get('failing_step')}`",
    f"- started: {doc.get('started_at')}",
    f"- finished: {doc.get('finished_at')}",
]
source = doc.get("source", {})
header.append(f"- source commit: `{source.get('commit')}` (dirty: {source.get('dirty')})")
if source.get("dirty_digest"):
    header.append(f"- dirty digest: `{source.get('dirty_digest')}`")
inputs = doc.get("inputs", {})
header.append(f"- compose digest: `{inputs.get('compose_digest')}`")
header.append(f"- .env digest: `{inputs.get('env_digest')}`")
header.append(f"- edge port: {inputs.get('edge_port')}")
header.append(
    f"- journey project: `{inputs.get('journey_project')}` "
    f"(default `{inputs.get('journey_project_default')}`, "
    f"explicit override: {inputs.get('journey_project_explicit')})"
)
if doc.get("existing_volume_override"):
    header.append("- existing Postgres volume reuse: explicitly allowed")
if doc.get("existing_volume_reused"):
    header.append("- existing Postgres volume: journey's own default project, reused")
build_info = doc.get("build")
if isinstance(build_info, dict):
    suffix = f", {build_info.get('seconds')}s" if build_info.get("seconds") else ""
    header.append(
        f"- images: {build_info.get('mode')} "
        f"({build_info.get('services')} build services{suffix})"
    )
bootstrap = doc.get("bootstrap", {})
if bootstrap:
    header.append(f"- bootstrap bind: `{bootstrap.get('dir')}` (private to this project)")
    if bootstrap.get("pat_present") is not None:
        header.append(f"- bootstrap PAT present in private dir: {bootstrap.get('pat_present')}")
if doc.get("stopped_after"):
    header.append(f"- stopped after: {doc.get('stopped_after')}")
posture = doc.get("posture", {})
header.append(
    f"- posture: {posture.get('environment')}, LLM `{posture.get('llm_mode')}` "
    f"(source: {posture.get('source')})"
)
reserve_line = f"- application-plane reserve: {doc.get('reserve_mb')} MiB"
if doc.get("reserve_mb_override") is not None:
    reserve_line += f" (override; default {doc.get('reserve_mb_default')} MiB; reason: {doc.get('reserve_override_reason')})"
header.append(reserve_line)
capacity = doc.get("capacity_requirement") or {}
if capacity:
    capacity_line = (
        f"- host memory required before start: {capacity.get('required_mb')} MiB "
        f"(TEI {capacity.get('tei_required_mib')} MiB + reserve {capacity.get('reserve_mb')} MiB)"
    )
    if capacity.get("override"):
        capacity_line += f" (override; default {capacity.get('default_mb')} MiB)"
    header.append(capacity_line)
reconciliation = doc.get("reserve_reconciliation") or {}
if reconciliation:
    plane_text = reconciliation.get("measured_application_plane_bytes")
    headroom_text = reconciliation.get("headroom_bytes")
    if plane_text is None:
        plane_text = "n/a"
    if headroom_text is None:
        headroom_text = "n/a"
    header.append(
        f"- reserve reconciliation: the plan reserved {reconciliation.get('plan_mb')} MiB; "
        f"applied {reconciliation.get('applied_mb')} MiB; measured application plane "
        f"{plane_text} bytes with {headroom_text} bytes headroom at the applied value"
    )
    if reconciliation.get("note"):
        header.append(f"- reserve note: {reconciliation.get('note')}")
project = doc.get("project", {})
header.append(
    f"- project pre-existing: {project.get('pre_existing')}; "
    f"started by this run: {doc.get('teardown', {}).get('started_by_run')}"
)
sections.append(block(*header))

scope = doc.get("scope", {})
scope_lines = ["## Scope", "", scope.get("statement", "")]
if scope.get("establishes"):
    scope_lines += ["", "Establishes:"] + [f"- {item}" for item in scope["establishes"]]
if scope.get("does_not_establish"):
    scope_lines += ["", "Does not establish:"] + [f"- {item}" for item in scope["does_not_establish"]]
if scope.get("statement") or scope.get("establishes") or scope.get("does_not_establish"):
    sections.append(block(*scope_lines))

memory = ["## Memory timeline", "", "| chunk | MemAvailable (kB) | services memory.current (bytes) |", "|---|---|---|"]
for chunk in doc.get("chunks", []):
    rss = chunk.get("services_rss_bytes", {})
    rss_text = ", ".join(f"{k}={v}" for k, v in sorted(rss.items())) or "n/a"
    if chunk.get("services_rss_complete") is False:
        missing = chunk.get("services_rss_missing") or []
        rss_text += " (incomplete" + (": missing " + ", ".join(missing) if missing else "") + ")"
    memory.append(f"| {chunk.get('name')} | {chunk.get('mem_available_kb')} | {rss_text} |")
tei = doc.get("tei") or {}
if tei:
    memory += [
        "",
        f"- TEI peak: {tei.get('peak_bytes')} bytes (cap {tei.get('cap_bytes')}), "
        f"embed status {tei.get('embed_status')}, reserve held: {tei.get('reserve_held')}",
    ]
capacity_block = doc.get("capacity_blocked")
if capacity_block:
    if memory[-1] != "":
        memory.append("")
    memory.append(
        f"- capacity block before start: MemAvailable {capacity_block.get('mem_available_kb')} kB "
        f"vs required {capacity_block.get('required_kb')} kB "
        f"(shortfall {capacity_block.get('shortfall_bytes')} bytes); no stack was started"
    )
reserve_block = doc.get("reserve_blocked")
if reserve_block:
    if memory[-1] != "":
        memory.append("")
    memory.append(
        f"- reserve block: MemAvailable {reserve_block.get('mem_available_kb')} kB "
        f"vs reserve {reserve_block.get('reserve_kb')} kB "
        f"(shortfall {reserve_block.get('shortfall_bytes')} bytes)"
    )
sections.append(block(*memory))

legs_lines = ["## Legs", "", "| leg | observed |", "|---|---|"]
write = legs.get("write", {})
legs_lines.append(row("write status", write.get("status")))
legs_lines.append(row("write memory_id", f"`{write.get('memory_id')}`"))
legs_lines.append(row("write org/agent", f"`{write.get('org_id')}` / `{write.get('agent_id')}`"))
legs_lines.append(row("write content_tokens", write.get("content_tokens")))
legs_lines.append(row("write is_duplicate", write.get("is_duplicate")))
legs_lines.append(row("write no-token", write.get("negative_no_token_status")))
search = legs.get("search", {})
semantic = search.get("semantic", {})
exact = search.get("exact", {})
written_id = write.get("memory_id")
legs_lines.append(row(
    "search paraphrase",
    f"status={semantic.get('status')} id={semantic.get('memory_id')} "
    f"match={str(semantic.get('memory_id')) == str(written_id)} "
    f"rank={semantic.get('rank')} similarity={semantic.get('similarity')}",
))
legs_lines.append(row(
    "search exact content",
    f"status={exact.get('status')} id={exact.get('memory_id')} "
    f"rank={exact.get('rank')} similarity={exact.get('similarity')}",
))
legs_lines.append(row("search org-mismatch", f"{search.get('negative_org_status')} ({search.get('negative_org_code')})"))
legs_lines.append(row("search own-org control", f"{search.get('control_status')} found={search.get('control_found')}"))
observed = doc.get("search_observed")
if observed:
    legs_lines.append(row("search failure observation", f"`{json.dumps(observed)}`"))
chat = legs.get("chat", {})
legs_lines.append(row("chat status", chat.get("status")))
legs_lines.append(row("chat request_id", f"`{chat.get('request_id')}`"))
legs_lines.append(row("chat echo matches", chat.get("echo_matches")))
legs_lines.append(row("chat fallback / memories / tokens", f"{chat.get('fallback')} / {chat.get('memories_injected')} / {chat.get('context_tokens')}"))
legs_lines.append(row("chat attempts", chat.get("attempts")))
evidence = chat.get("evidence", {})
legs_lines.append(row("evidence found", evidence.get("found")))
legs_lines.append(row("evidence run_id / final_rank", f"`{evidence.get('run_id')}` / {evidence.get('final_rank')}"))
legs_lines.append(row("evidence exclusion / similarity", f"{evidence.get('exclusion')} / {evidence.get('similarity')}"))
legs_lines.append(row(
    "chat skip-memory",
    f"{chat.get('negative_skip_status')} "
    f"context_headers={chat.get('negative_skip_has_context_headers')} "
    f"candidates={chat.get('negative_skip_candidates')} "
    f"evidence_run={chat.get('negative_skip_evidence_run_found')}",
))
console = legs.get("console", {})
legs_lines.append(row("console login", console.get("login_status")))
legs_lines.append(row("console detail", f"{console.get('detail_status')} id={console.get('detail_id_matches')} agent={console.get('detail_agent_matches')} tombstoned={console.get('tombstoned')}"))
legs_lines.append(row("console no-cookie", console.get("negative_no_cookie_status")))
# Older records carried a random-UUID negative here; keep rendering it when present.
if console.get("negative_random_status") is not None:
    legs_lines.append(row("console random id (control)", console.get("negative_random_status")))
if console.get("cross_tenant_strength") is not None:
    legs_lines.append(row("cross-tenant strength (legacy)", console.get("cross_tenant_strength")))
second = legs.get("second_org", {})
if second:
    legs_lines.append(row(
        "second org (own read)",
        f"login {second.get('login_status')} own detail {second.get('own_read_status')} "
        f"id={second.get('own_read_id_matches')} agent={second.get('own_read_agent_matches')} "
        f"org={second.get('org_id')}",
    ))
    legs_lines.append(row(
        "second org (cross-tenant)",
        f"org A reads org B {second.get('cross_read_status')} "
        f"body_has_b_identifier={second.get('cross_body_has_b_identifier')}",
    ))
    legs_lines.append(row(
        "second org (controls)",
        f"org A login {second.get('a_login_status')} own {second.get('a_positive_control_status')} / "
        f"org B re-read {second.get('b_recheck_status')}",
    ))
    legs_lines.append(row(
        "chat negatives",
        f"unauthenticated {second.get('noauth_chat_status')} / "
        f"cross-org agent {second.get('cross_org_chat_status')} {second.get('cross_org_chat_code')} / "
        f"own agent {second.get('own_agent_chat_status')}",
    ))
if not legs:
    legs_lines = [
        "## Legs", "",
        "No journey leg was reached; no leg observations are recorded.",
    ]
sections.append(block(*legs_lines))

provenance = ["## Provenance", ""]
provenance.append(f"- org_id / agent_id: `{doc.get('ids', {}).get('org_id')}` / `{doc.get('ids', {}).get('agent_id')}`")
provenance.append(f"- organizations in profile: {doc.get('ids', {}).get('org_count')}")
provenance.append(f"- marker digest (content not stored): `{doc.get('marker_digest')}`")
images = doc.get("images", {})
if images:
    provenance.append("")
    provenance.append("Images actually running (reference, image ID, container image ID):")
    provenance.append("")
    provenance.append("| service | reference | image id | container image id | matches | image created |")
    provenance.append("|---|---|---|---|---|---|")
    for name, info in sorted(images.items()):
        if "reference" in info or "container_image_id" in info:
            provenance.append(
                f"| {name} | `{info.get('reference')}` | `{info.get('image_id')}` | "
                f"`{info.get('container_image_id')}` | {info.get('matches')} | {info.get('image_created')} |"
            )
        else:
            # Older record shape (reference -> {id, digest}); keep rendering it.
            provenance.append(f"| {name} | `{name}` | `{info.get('id')}` | - | - | - |")
prov = doc.get("provenance") or {}
if prov:
    provenance.append("")
    provenance.append(f"- image source binding: **{prov.get('image_source_binding')}**")
    provenance.append(f"- source commit / dirty: `{prov.get('source_commit')}` / {prov.get('source_dirty')}")
    if prov.get("note"):
        provenance.append(f"- provenance note: {prov.get('note')}")
embedding = doc.get("embedding") or {}
if embedding:
    provenance.append("")
    provenance.append(
        f"- embedding: TEI `{embedding.get('tei_model_id')}` revision `{embedding.get('tei_revision')}`; "
        f"embedder profile `{embedding.get('embedder_profile')}` model `{embedding.get('embedder_model')}` dim {embedding.get('embedder_dim')}"
    )
sections.append(block(*provenance))

teardown = doc.get("teardown", {})
teardown_lines = [
    "## Teardown", "",
    f"- performed: {teardown.get('performed')}",
    f"- preserved volumes: {teardown.get('preserved_volumes')}",
    f"- down clean: {teardown.get('down_clean')}",
]
if teardown.get("bootstrap_bind") is not None:
    teardown_lines.append(f"- bootstrap bind: {teardown.get('bootstrap_bind')}")
sections.append(block(*teardown_lines))

text = "\n\n".join("\n".join(section) for section in sections if section) + "\n"
with open(sys.argv[2], "w", encoding="utf-8") as handle:
    handle.write(text)
PY
}

# finalize_artifact writes run.json and run.md. It marks itself finalized only
# after both writes succeed, so the exit path can retry after recording
# blocked-evidence (or on an explicit --force).
finalize_artifact() {
  local force="${1:-}"
  if (( ARTIFACT_FINALIZED == 1 )) && [[ "$force" != "--force" ]]; then
    return 0
  fi
  [[ -n "$OUT_DIR" && -n "$STATE_FILE" && -f "$STATE_FILE" ]] || return 1
  python3 - "$STATE_FILE" "$OUT_DIR/run.json" <<'PY' || return 1
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.environ["JOURNEY_RULES"]))
from journey_rules import application_plane_bytes

with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)

doc.setdefault("schema", "ibex.c2b.b2-journey.v1")
doc.setdefault("outcome", "fail")
doc.setdefault("failing_step", None)

posture = doc.get("posture", {})
scope_llm = posture.get("llm_mode") or "unknown"
if scope_llm == "mock":
    model_bullet = "LLM model quality or answer quality: the mock provider returns a fixed body"
else:
    model_bullet = "LLM model quality or answer quality"
legs = doc.get("legs") or {}
sys.path.insert(0, os.path.dirname(os.environ["JOURNEY_RULES"]))
from journey_rules import scope_establishes
establishes = scope_establishes(legs)
if not establishes:
    scope_statement = (
        "This run did not reach any journey leg; it establishes none of the "
        "planned journey capabilities."
    )
elif scope_llm == "mock":
    scope_statement = (
        "With IBEX_LLM_MODE=mock, this run proves transport and pipeline "
        "plumbing, not model quality or production readiness. The mock provider "
        "returns a fixed body."
    )
else:
    scope_statement = (
        "This run does not establish model quality or production readiness, "
        "regardless of the configured provider."
    )

doc["scope"] = {
    "llm_mode": scope_llm,
    "statement": scope_statement,
    # Only what this run actually reached. A run stopped before chunk B (a
    # missing .env, --through chunk-A, a failed leg) leaves the later legs absent
    # from doc["legs"], and the record must not claim them.
    "establishes": establishes,
    "does_not_establish": [
        model_bullet,
        "production readiness, capacity, latency SLOs or HA/failover behaviour",
        "real-provider cost, rate limits or vendor behaviour",
    ],
}
# The second-org leg is the cross-tenant acceptance evidence. Only claim it when
# the leg actually recorded a real second organization and a denied cross-tenant
# read; otherwise say so in the record rather than implying it.
second_org = (doc.get("legs") or {}).get("second_org") or {}
if second_org.get("org_id") and second_org.get("a_login_status") == 200 \
        and second_org.get("cross_read_status") == 404 \
        and second_org.get("cross_body_has_b_identifier") is False:
    doc["scope"]["establishes"].append(
        "cross-tenant isolation against a real second organization provisioned "
        "through the product's bootstrap: the owner reads its own row 200 while "
        "the other tenant reads it 404"
    )
else:
    doc["scope"]["does_not_establish"].append(
        "cross-tenant isolation against a real second organization: the "
        "second-org leg did not complete"
    )

# Reserve reconciliation. The plan reserved 3 GiB; the measured application
# plane on this host class is ~1.2-1.4 GiB, so the 2 GiB default is a measured
# floor. Record the measured plane and the headroom the applied value leaves so
# the number is justified from this run, not asserted from policy.
chunks = doc.get("chunks") or []
plane_bytes = None
plane_complete = False
if chunks and chunks[-1].get("name") == "F":
    chunk = chunks[-1]
    services = chunk.get("services_rss_bytes") or {}
    plane_complete = chunk.get("services_rss_complete") is True
    plane_bytes = application_plane_bytes(services, plane_complete)
reserve_mb = int(doc.get("reserve_mb") or 0)
reserve_bytes = reserve_mb * 1024 * 1024
doc["reserve_reconciliation"] = {
    "plan_mb": 3072,
    "default_mb": 2048,
    "applied_mb": reserve_mb,
    "measured_application_plane_bytes": plane_bytes,
    "sample_complete": plane_complete,
    "headroom_bytes": None if plane_bytes is None else max(0, reserve_bytes - plane_bytes),
    "note": (
        "The plan reserved 3 GiB. The measured application plane on this host "
        "class is ~1.2-1.4 GiB, so the 2 GiB default is a measured floor with "
        "headroom above that plane, not the plan's original 3 GiB. The "
        "reference 16 GB host keeps several GiB free above it."
    ),
}
with open(sys.argv[2], "w", encoding="utf-8") as handle:
    json.dump(doc, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY
  render_run_md "$OUT_DIR/run.json" "$OUT_DIR/run.md" || return 1
  ARTIFACT_FINALIZED=1
}

# read_published_outcome prints run.json's outcome after publication. A missing
# or malformed record fails: the run cannot claim a result it cannot re-read.
read_published_outcome() {
  python3 - "$OUT_DIR/run.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)
sys.stdout.write(str(doc.get("outcome", "")))
PY
}

# journey_down_with_log invokes the one teardown, using the journey log when it
# can be opened and stderr otherwise. Opening the log must never suppress the
# teardown.
journey_down_with_log() {
  if [[ -n "${LOG_FILE:-}" ]] && : >>"$LOG_FILE" 2>/dev/null; then
    JOURNEY_DOWN_LOG_USABLE=1
    dev_tool v1 down >>"$LOG_FILE" 2>&1
  else
    JOURNEY_DOWN_LOG_USABLE=0
    dev_tool v1 down
  fi
}

finish() {
  local rc=$? teardown_failed=0 publish_ok=0 published_outcome="" state_ok=0
  set +e
  trap - EXIT
  [[ -n "$STATE_FILE" && -f "$STATE_FILE" ]] && state_ok=1
  # A missing state file is an evidence failure when the incoming status was a
  # success: there is no record to publish, so the run must not exit zero or
  # delete its private diagnostics. An earlier non-zero status is preserved.
  if (( state_ok == 0 && rc == 0 )); then
    rc=1
  fi
  journey_discard_secrets
  # Teardown is driven by ownership, not by state metadata. A missing
  # state.json must not leave a stack this run started running.
  if [[ "${STARTED_BY_US:-0}" == 1 ]]; then
    (( state_ok )) && artifact_set teardown.performed true
    # Teardown must not depend on a usable bootstrap bind override. If the
    # directory became unusable during the run, dev-tool's `v1 down` falls back
    # to the profile default; record and announce it here as well.
    if dev_tool v1 bootstrap-dir >/dev/null 2>&1; then
      (( state_ok )) && artifact_set teardown.bootstrap_bind '"valid"'
    else
      (( state_ok )) && artifact_set teardown.bootstrap_bind '"fallback"'
      log "teardown: the bootstrap bind directory is unusable; v1 down will fall back to the profile default"
    fi
    if journey_down_with_log; then
      (( state_ok )) && artifact_set teardown.down_clean true
    else
      teardown_failed=1
      (( state_ok )) && artifact_set teardown.down_clean false
      if (( ${JOURNEY_DOWN_LOG_USABLE:-1} )); then
        (( state_ok )) && artifact_set teardown.failure "$(json_str 'compose down failed; see the journey log')"
      else
        (( state_ok )) && artifact_set teardown.failure "$(json_str 'compose down failed; the journey log was unwritable, so teardown output went to stderr')"
      fi
    fi
    (( state_ok )) && artifact_set teardown.preserved_volumes true
  else
    (( state_ok )) && artifact_set teardown.performed false
    (( state_ok )) && artifact_set teardown.preserved_volumes true
  fi
  (( state_ok )) && artifact_set finished_at "$(json_str "$(now_utc)")"

  # Teardown can only turn a success into a non-zero exit. It never rewrites the
  # primary outcome, and it never turns a failure into a pass.
  if (( teardown_failed == 1 && rc == 0 )); then
    rc=1
  fi
  (( state_ok )) && artifact_set exit_status "$rc" 2>/dev/null || true

  if (( state_ok )); then
    finalize_artifact && publish_ok=1
    if (( publish_ok == 1 )); then
      published_outcome="$(read_published_outcome)" || publish_ok=0
    fi
    if (( publish_ok == 0 )); then
      rc=1
      # exit_status was written before this branch lowered rc; rewrite it so the
      # record cannot report blocked-evidence alongside a successful exit status.
      artifact_set exit_status "$rc" 2>/dev/null || true
      artifact_set outcome '"blocked-evidence"' 2>/dev/null || true
      artifact_set failure_message "$(json_str "the evidence record could not be written and re-read; private state is preserved at ${TMP_DIR:-<none>}")" 2>/dev/null || true
      finalize_artifact --force 2>/dev/null || true
      published_outcome="$(read_published_outcome 2>/dev/null || true)"
      log "BLOCKED [evidence]: the evidence record could not be written and re-read; private state is preserved at ${TMP_DIR:-<none>}"
    elif (( teardown_failed == 1 )) && [[ -n "${TMP_DIR:-}" ]]; then
      # The teardown failure message tells the operator to read the journey log.
      # Removing the temporary directory here would delete the only copy, so it
      # is preserved and its private path is named instead.
      if (( ${JOURNEY_DOWN_LOG_USABLE:-1} )); then
        log "teardown diagnostics preserved at ${LOG_FILE:-${TMP_DIR:-<none>}}"
      else
        log "teardown diagnostics preserved at ${TMP_DIR:-<none>}; teardown output went to stderr"
      fi
    else
      [[ -n "${TMP_DIR:-}" ]] && rm -rf "$TMP_DIR"
    fi
  fi

  # Transient credentials never survive an exit, even when the diagnostics are
  # preserved. The state, logs and result files remain for the operator.
  journey_scrub_credentials

  if (( state_ok == 0 )); then
    log "diagnostics preserved at ${TMP_DIR:-<none>} (state metadata missing; the run cannot publish a result)"
  fi

  # PASS is emitted once, only after every leg held, the record was written and
  # re-read, teardown succeeded (rc stays 0 only then) and the outcome is pass.
  if (( rc == 0 )) && [[ "$published_outcome" == "pass" ]] && (( ${#PASS_LINES[@]} > 0 )); then
    printf '%s\n' "${PASS_LINES[@]}"
  fi
  exit "$rc"
}

# fail STEP MESSAGE: an assertion or service probe failed (not a memory block).
fail() {
  local step="$1" message="$2"
  log "FAIL [$step]: $message"
  # Surface the last lines of the compose/probe log on stderr (never the
  # artifact) so a fast failure names its cause instead of a generic message.
  if [[ -n "${LOG_FILE:-}" && -s "$LOG_FILE" ]]; then
    log "--- last log lines for $step ---"
    tail -n 12 "$LOG_FILE" >&2 || true
  fi
  artifact_set outcome '"fail"'
  artifact_set failing_step "$(json_str "$step")"
  artifact_set failure_message "$(json_str "$message")"
  exit 1
}

# block_probe ends the run when a probe itself failed. A failed probe is not an
# empty result: "ps failed" is not "no containers", "volume ls failed" is not "no
# volumes", and a failed SQL query is not zero rows. The outcome names the probe
# (blocked-ps, blocked-volume-ls, blocked-compose-config, ...) so the record says
# what was unproven instead of claiming a decided result.
block_probe() {
  local probe="$1" message="$2"
  log "BLOCKED [${probe}]: $message"
  artifact_set outcome "\"blocked-${probe}\""
  artifact_set failing_step "$(json_str "$probe")"
  artifact_set failure_message "$(json_str "$message")"
  exit 1
}

# journey_check_memory_probe TOTAL_AVAIL_SWAP_USED blocks on a missing or
# non-numeric /proc/meminfo reading so the documented `blocked-memory-probe`
# outcome is reachable instead of a Python int() traceback or an empty
# comparison. Values are validated before the host artifact parses them.
journey_check_memory_probe() {
  local total="$1" avail="$2" swap_used="$3"
  if [[ ! "$avail" =~ ^[0-9]+$ ]]; then
    block_probe "memory-probe" "cannot read MemAvailable from /proc/meminfo; host capacity is unproven"
  fi
  if [[ ! "$total" =~ ^[0-9]+$ || ! "$swap_used" =~ ^[0-9]+$ ]]; then
    block_probe "memory-probe" "cannot read MemTotal/SwapFree from /proc/meminfo; host capacity is unproven"
  fi
}

# v1_probe assigns the stdout of CMD... to VAR. A non-zero exit is a failed probe
# and blocks; a successful exit with empty output is a decided result (fresh
# project, no volumes, no containers) and assigns the empty string.
v1_probe() {
  local var="$1" probe="$2"; shift 2
  local value
  if ! value="$("$@" 2>>"${LOG_FILE:-/dev/null}")"; then
    block_probe "$probe" "the '${probe}' probe failed; its output is inconclusive, not empty. See the journey log."
  fi
  printf -v "$var" '%s' "$value"
}

block_precondition() {
  local step="$1" message="$2"
  log "BLOCKED [$step]: $message"
  artifact_set outcome '"blocked-precondition"'
  artifact_set failing_step "$(json_str "$step")"
  artifact_set failure_message "$(json_str "$message")"
  exit 1
}

block_memory() {
  local step="$1" message="$2" avail peak extra
  avail="$(mem_available_kb)"
  peak="${TEI_PEAK_BYTES:-0}"
  extra=$(( RESERVE_KB - avail ))
  (( extra < 0 )) && extra=0
  extra=$(( extra * 1024 ))
  if (( peak > TEI_CAP_BYTES )); then
    extra=$(( extra + peak - TEI_CAP_BYTES ))
  fi
  log "BLOCKED-MEMORY [$step]: $message"
  artifact_set outcome '"blocked-memory"'
  artifact_set failing_step "$(json_str "$step")"
  artifact_set failure_message "$(json_str "$message")"
  artifact_set memory_blocked "$(python3 -c '
import json, sys
print(json.dumps({
  "mem_available_kb": int(sys.argv[1]),
  "reserve_kb": int(sys.argv[2]),
  "tei_peak_bytes": int(sys.argv[3] or 0),
  "tei_cap_bytes": int(sys.argv[4]),
  "required_headroom_bytes": int(sys.argv[5]),
}))' "$avail" "$RESERVE_KB" "${TEI_PEAK_BYTES:-0}" "$TEI_CAP_BYTES" "$extra")"
  exit 1
}

# block_capacity is the pre-start host memory gate. It runs before the journey
# lock, credentials, network/volume probes and any container operation: a host
# that cannot hold the documented TEI footprint plus the application-plane
# reserve cannot run the supported profile, and starting it risks the kernel
# OOM killer taking other work. The outcome is blocked-capacity; the artifact
# records the measurement, the requirement and the shortfall, and no stack was
# started.
block_capacity() {
  local step="$1" message="$2" avail="${3:-}"
  [[ -n "$avail" ]] || avail="$(mem_available_kb)"
  log "BLOCKED-CAPACITY [$step]: $message"
  artifact_set outcome '"blocked-capacity"'
  artifact_set failing_step "$(json_str "$step")"
  artifact_set failure_message "$(json_str "$message")"
  artifact_set capacity_blocked "$(python3 -c '
import json, sys
avail = int(sys.argv[1])
required = int(sys.argv[2])
print(json.dumps({
  "mem_available_kb": avail,
  "required_kb": required,
  "reserve_kb": int(sys.argv[3]),
  "tei_required_mib": int(sys.argv[4]),
  "shortfall_bytes": max(0, (required - avail) * 1024),
}))' "$avail" "$CAPACITY_REQUIRED_KB" "$RESERVE_KB" "$CAPACITY_TEI_MIB")"
  exit 1
}

# block_reserve is the application-plane reserve gate: TEI fits its documented
# footprint, but the remaining host memory cannot hold the rest of the stack
# without crossing the 2 GiB floor (a measured floor for this host class, not
# the plan's original 3 GiB). The outcome is blocked-precondition (the
# host, not the product, is the limit) and the measured numbers are recorded.
block_reserve() {
  local step="$1" message="$2" avail="${3:-}"
  [[ -n "$avail" ]] || avail="$(mem_available_kb)"
  log "BLOCKED-PRECONDITION [$step]: $message"
  artifact_set outcome '"blocked-precondition"'
  artifact_set failing_step "$(json_str "$step")"
  artifact_set failure_message "$(json_str "$message")"
  artifact_set reserve_blocked "$(python3 -c '
import json, sys
print(json.dumps({
  "mem_available_kb": int(sys.argv[1]),
  "reserve_kb": int(sys.argv[2]),
  "shortfall_bytes": max(0, (int(sys.argv[2]) - int(sys.argv[1])) * 1024),
}))' "$avail" "$RESERVE_KB")"
  exit 1
}

# ---------------------------------------------------------------------------
# Compose helpers (all through dev-tool.sh)
# ---------------------------------------------------------------------------
run_v1() { dev_tool v1 "$@" >>"$LOG_FILE" 2>&1; }

# bounded_exec SECONDS CMD... runs CMD with a hard deadline. `timeout` runs the
# command (or the exported function) in its own process group and reaps the
# whole tree, so no watchdog `sleep` survives to hold the journey lock or the
# caller's capture pipe. A timed-out command returns non-zero (124), so the
# caller fails the gate instead of blocking past its own deadline.
bounded_exec() {
  local seconds="$1"; shift
  if [[ ! "$seconds" =~ ^[0-9]+$ ]] || (( seconds <= 0 )); then
    echo "bounded_exec: invalid deadline '${seconds}'" >&2
    return 2
  fi
  command -v timeout >/dev/null 2>&1 || {
    echo 'bounded_exec: timeout (coreutils) is required for bounded probes' >&2
    return 125
  }
  local cmd="$1"
  if declare -F "$cmd" >/dev/null 2>&1; then
    # shellcheck disable=SC2163  # export the function named by $cmd, not a variable named cmd
    export -f "$cmd"
    timeout --signal=TERM --kill-after=2 "$seconds" bash -c '"$@"' _ "$@"
  else
    timeout --signal=TERM --kill-after=2 "$seconds" "$@"
  fi
}

service_ready() {
  local svc="$1" probe_deadline="${2:-$PROBE_TIMEOUT}"
  case "$svc" in
    postgres) bounded_exec "$probe_deadline" dev_tool v1 exec postgres pg_isready -q >/dev/null 2>&1 ;;
    # The profile's Redis healthcheck reads `requirepass` from the mounted config
    # inside the container and pipes AUTH/PING to redis-cli, so the secret never
    # appears in argv or the host environment.
    redis) bounded_exec "$probe_deadline" dev_tool v1 exec redis sh -c '{ sed -n "s/^requirepass /AUTH /p" /run/secrets/redis.conf; echo PING; } | redis-cli | grep -qx PONG' >/dev/null 2>&1 ;;
    objectstore) bounded_exec "$probe_deadline" dev_tool v1 exec objectstore mc ready local >/dev/null 2>&1 ;;
    tei) bounded_exec "$probe_deadline" dev_tool v1 exec tei curl -fsS --connect-timeout 3 --max-time "$probe_deadline" http://127.0.0.1:80/health >/dev/null 2>&1 ;;
    auth) bounded_exec "$probe_deadline" dev_tool v1 exec auth wget -qO- --timeout="$probe_deadline" http://127.0.0.1:8081/ready >/dev/null 2>&1 ;;
    embedder) bounded_exec "$probe_deadline" dev_tool v1 exec embedder python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8004/ready', timeout=3)" >/dev/null 2>&1 ;;
    memory) bounded_exec "$probe_deadline" dev_tool v1 exec memory python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8005/ready', timeout=3)" >/dev/null 2>&1 ;;
    api) bounded_exec "$probe_deadline" dev_tool v1 exec api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/ready', timeout=3)" >/dev/null 2>&1 ;;
    worker) bounded_exec "$probe_deadline" dev_tool v1 exec worker python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8007/ready', timeout=3)" >/dev/null 2>&1 ;;
    proxy) bounded_exec "$probe_deadline" dev_tool v1 exec proxy wget -qO- --timeout="$probe_deadline" http://127.0.0.1:8080/ready >/dev/null 2>&1 ;;
    console) bounded_exec "$probe_deadline" dev_tool v1 exec console node -e "fetch('http://127.0.0.1:3000/ready').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" >/dev/null 2>&1 ;;
    edge) bounded_exec "$probe_deadline" dev_tool v1 exec edge curl -fsS --max-time "$probe_deadline" --cacert /run/secrets/ca.crt https://127.0.0.1:8443/_edge/health >/dev/null 2>&1 ;;
    context) bounded_exec "$probe_deadline" dev_tool v1 exec context python -c "import grpc,sys; from grpc_health.v1 import health_pb2, health_pb2_grpc; c=grpc.insecure_channel('127.0.0.1:9092'); r=health_pb2_grpc.HealthStub(c).Check(health_pb2.HealthCheckRequest(), timeout=3); sys.exit(0 if r.status==health_pb2.HealthCheckResponse.SERVING else 1)" >/dev/null 2>&1 ;;
    *) return 1 ;;
  esac
}

wait_healthy() {
  local svc="$1" timeout="${2:-120}" start remaining probe_deadline
  start=$SECONDS
  while :; do
    remaining=$(( timeout - (SECONDS - start) ))
    probe_deadline="$PROBE_TIMEOUT"
    if (( remaining < probe_deadline )); then
      probe_deadline="$remaining"
    fi
    if (( probe_deadline < 1 )); then
      probe_deadline=1
    fi
    if service_ready "$svc" "$probe_deadline"; then
      return 0
    fi
    if (( SECONDS - start >= timeout )); then
      fail "wait-$svc" "service $svc did not become healthy within ${timeout}s"
    fi
    sleep 3
  done
}

# cgroup_rel_for_service prints the cgroup v2 path of a running service container.
cgroup_rel_for_service() {
  local svc="$1" cid pid
  cid="$(dev_tool v1 ps -q "$svc" 2>/dev/null | head -n1 || true)"
  [[ -n "$cid" ]] || return 1
  pid="$("${ENGINE[@]}" inspect --format '{{.State.Pid}}' "$cid" 2>/dev/null || true)"
  [[ "$pid" =~ ^[0-9]+$ ]] && (( pid > 0 )) || return 1
  awk -F: '$1=="0"{print $3}' "/proc/$pid/cgroup" 2>/dev/null
}

# cgroup_read SERVICE FILE... prints the first readable cgroup file.
cgroup_read() {
  local svc="$1"; shift
  local rel file
  rel="$(cgroup_rel_for_service "$svc")" || return 1
  [[ -n "$rel" ]] || return 1
  for file in "$@"; do
    if [[ -r "/sys/fs/cgroup${rel}/${file}" ]]; then
      cat "/sys/fs/cgroup${rel}/${file}"
      return 0
    fi
  done
  return 1
}

# snapshot_rss prints a JSON object {service: memory.current bytes} for every
# running project container. It reads each container's cgroup on the host, so a
# distroless image needs no shell of its own.
#
# The evidence field is named services_rss_bytes for compatibility; its values
# are cgroup v2 memory.current (page cache and kernel memory included), not
# process RSS, and the renderer labels the column accordingly.
#
# SNAPSHOT_RSS_COMPLETE is 0 when the inspect failed or any service's cgroup
# read failed; SNAPSHOT_RSS_MISSING names the services the sample could not
# measure. A partial map must never be summed as if it were the full plane.
SNAPSHOT_RSS_COMPLETE=1
SNAPSHOT_RSS_MISSING=()

snapshot_rss() {
  local ids out="{" first=1 svc pid rel bytes inspect_out rows
  local -a id_arr=()
  SNAPSHOT_RSS_COMPLETE=1
  SNAPSHOT_RSS_MISSING=()
  if ! ids="$(dev_tool v1 ps -q 2>/dev/null)"; then
    SNAPSHOT_RSS_COMPLETE=0
    SNAPSHOT_RSS_MISSING=("<ps-failed>")
    printf '{}'
    return 0
  fi
  ids="${ids//$'\n'/ }"
  [[ -n "${ids// /}" ]] || { printf '{}'; return 0; }
  read -r -a id_arr <<<"$ids"
  if ! inspect_out="$("${ENGINE[@]}" inspect --format '{{index .Config.Labels "com.docker.compose.service"}}|{{.State.Pid}}' "${id_arr[@]}" 2>/dev/null)"; then
    SNAPSHOT_RSS_COMPLETE=0
    SNAPSHOT_RSS_MISSING=("<inspect-failed>")
    printf '{}'
    return 0
  fi
  while IFS='|' read -r svc pid; do
    if [[ -z "$svc" ]]; then
      SNAPSHOT_RSS_COMPLETE=0
      SNAPSHOT_RSS_MISSING+=("<unlabeled>")
      continue
    fi
    if [[ ! "$pid" =~ ^[0-9]+$ ]] || (( pid <= 0 )); then
      SNAPSHOT_RSS_COMPLETE=0
      SNAPSHOT_RSS_MISSING+=("$svc")
      continue
    fi
    rel="$(awk -F: '$1=="0"{print $3}' "/proc/$pid/cgroup" 2>/dev/null || true)"
    if [[ -z "$rel" ]]; then
      SNAPSHOT_RSS_COMPLETE=0
      SNAPSHOT_RSS_MISSING+=("$svc")
      continue
    fi
    bytes="$(cat "/sys/fs/cgroup${rel}/memory.current" 2>/dev/null || true)"
    if [[ -z "$bytes" ]]; then
      SNAPSHOT_RSS_COMPLETE=0
      SNAPSHOT_RSS_MISSING+=("$svc")
      continue
    fi
    (( first )) && first=0 || out+=","
    out+=$(printf '"%s":%s' "$svc" "$bytes")
  done <<<"$inspect_out"
  rows="$(printf '%s\n' "$inspect_out" | awk 'NF' | wc -l)"
  if (( rows < ${#id_arr[@]} )); then
    SNAPSHOT_RSS_COMPLETE=0
    SNAPSHOT_RSS_MISSING+=("<unreported>")
  fi
  printf '%s}' "$out"
}

# record_images records what is actually running, not a local tag listing. An
# `images` listing can show a discarded tag the containers do not use and cannot
# show which image a container really runs. For each running compose service it
# records the image reference, the ID that reference resolves to now, and the
# container's own image ID; the last two differing is the signal that a tag was
# retagged under a running container. Only image metadata is read; no container
# environment or secret is copied.
record_images() {
  local ids service ref cid image_detail image_id image_created rows=""
  local inspect_out
  local -a id_arr=()
  # A failed `ps` is not "no containers": recording an empty table would publish
  # evidence that cannot say which images ran.
  if ! ids="$(dev_tool v1 ps -q 2>/dev/null)"; then
    fail "$STEP_IMAGES" "cannot list the project's containers; refusing to publish evidence without the image table"
  fi
  ids="${ids//$'\n'/ }"
  if [[ -z "${ids// /}" ]]; then
    artifact_set images '{}'
    return 0
  fi
  read -r -a id_arr <<<"$ids"
  if ! inspect_out="$("${ENGINE[@]}" inspect --format '{{index .Config.Labels "com.docker.compose.service"}}|{{.Config.Image}}|{{.Image}}' "${id_arr[@]}" 2>/dev/null)"; then
    fail "$STEP_IMAGES" "cannot inspect the running containers; refusing to publish evidence without the image table"
  fi
  if [[ -z "${inspect_out//[[:space:]]/}" ]]; then
    fail "$STEP_IMAGES" "the container inspection returned no rows; refusing to publish evidence without the image table"
  fi
  local inspect_rows
  inspect_rows="$(printf '%s\n' "$inspect_out" | awk 'NF' | wc -l)"
  if (( inspect_rows != ${#id_arr[@]} )); then
    fail "$STEP_IMAGES" "the container inspection returned ${inspect_rows} row(s) for ${#id_arr[@]} container(s); refusing to publish evidence without the complete image table"
  fi
  while IFS='|' read -r service ref cid; do
    if [[ -z "$service" || -z "$ref" ]]; then
      fail "$STEP_IMAGES" "a container inspection row is missing its compose service or image reference; refusing to publish evidence without the image table"
    fi
    if [[ -z "$cid" ]]; then
      fail "$STEP_IMAGES" "a container inspection row is missing its container id; refusing to publish evidence without the image table"
    fi
    image_detail="$("${ENGINE[@]}" image inspect --format '{{.Id}}|{{.Created}}' "$ref" 2>/dev/null || true)"
    image_id="${image_detail%%|*}"
    image_created="${image_detail#*|}"
    [[ "$image_id" != "$image_detail" ]] || image_id=""
    [[ "$image_created" != "$image_detail" ]] || image_created=""
    rows+="${service}"$'\t'"${ref}"$'\t'"${cid}"$'\t'"${image_id}"$'\t'"${image_created}"$'\n'
  done < <(printf '%s\n' "$inspect_out" | awk 'NF')
  artifact_set images "$(printf '%s' "$rows" | python3 -c '
import json, sys
out = {}
for line in sys.stdin:
    line = line.rstrip("\n")
    if not line:
        continue
    parts = line.split("\t")
    if len(parts) != 5:
        continue
    service, ref, cid, image_id, created = parts
    out[service] = {
        "reference": ref,
        "container_image_id": cid,
        "image_id": image_id,
        "image_created": created or None,
        "matches": bool(image_id) and image_id == cid,
    }
print(json.dumps(out))
')"
}

# record_provenance binds the tested images to the source they came from when
# that can be proved, and records `unknown` when it cannot. The images carry no
# revision or created label, so the harness commit alone does not prove they were
# built from it: only a build performed by this run does. A `built-missing` run
# that built fewer images than it has build services leaves the reused ones
# unbound, so the whole set is recorded as unknown rather than over-claimed.
record_provenance() {
  artifact_set provenance "$(python3 - "$STATE_FILE" "$SOURCE_COMMIT" "$DIRTY" <<'PY'
import json
import os
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)
build = doc.get("build") or {}
mode = build.get("mode") or "unknown"
services = int(build.get("services") or 0)
built = build.get("built") or []
sys.path.insert(0, os.path.dirname(os.environ["JOURNEY_RULES"]))
from journey_rules import classify_provenance
binding = classify_provenance(mode, services, built)
print(json.dumps({
    "source_commit": sys.argv[2],
    "source_dirty": sys.argv[3] == "1",
    "build_mode": mode,
    "built_services": built,
    "image_source_binding": binding,
    "note": (
        "The application images carry no revision label. A build performed by "
        "this run is bound to the tested commit and dirty state; a reused image "
        "is recorded as unknown rather than inheriting the harness SHA, which "
        "does not prove the image is fresh. The image table records each "
        "running image's build timestamp."
    ),
}))
PY
)"
}

# record_embedding reads the TEI geometry from the running TEI command and the
# embedder profile from the running embedder's own environment. A value that
# cannot be read is recorded as unknown, never guessed from the compose file.
record_embedding() {
  local tei_cid embedder_cid tei_cmd line
  local profile="" model="" dim=""
  tei_cid="$(dev_tool v1 ps -q tei 2>/dev/null | head -n1 || true)"
  tei_cmd=""
  if [[ -n "$tei_cid" ]]; then
    tei_cmd="$("${ENGINE[@]}" inspect --format '{{json .Config.Cmd}}' "$tei_cid" 2>/dev/null || true)"
  fi
  embedder_cid="$(dev_tool v1 ps -q embedder 2>/dev/null | head -n1 || true)"
  if [[ -n "$embedder_cid" ]]; then
    while IFS= read -r line; do
      case "$line" in
        IBEX_EMBEDDING_PROFILE=*) profile="${line#*=}" ;;
        IBEX_EMBEDDING_MODEL=*) model="${line#*=}" ;;
        IBEX_EMBEDDING_DIM=*) dim="${line#*=}" ;;
        *) ;;
      esac
    done < <(dev_tool v1 exec embedder python -c 'import os; print("IBEX_EMBEDDING_PROFILE=%s" % os.environ.get("IBEX_EMBEDDING_PROFILE", "")); print("IBEX_EMBEDDING_MODEL=%s" % os.environ.get("IBEX_EMBEDDING_MODEL", "")); print("IBEX_EMBEDDING_DIM=%s" % os.environ.get("IBEX_EMBEDDING_DIM", ""))' 2>/dev/null || true)
  fi
  [[ -n "$profile" ]] || profile=unknown
  [[ -n "$model" ]] || model=unknown
  [[ -n "$dim" ]] || dim=unknown
  artifact_set embedding "$(python3 -c '
import json, sys
cmd = sys.argv[1]
model_id = revision = None
try:
    argv = json.loads(cmd) if cmd else []
except ValueError:
    argv = []
for arg in argv or []:
    if isinstance(arg, str) and arg.startswith("--model-id="):
        model_id = arg.split("=", 1)[1]
    elif isinstance(arg, str) and arg.startswith("--revision="):
        revision = arg.split("=", 1)[1]
print(json.dumps({
    "tei_model_id": model_id or "unknown",
    "tei_revision": revision or "unknown",
    "embedder_profile": sys.argv[2],
    "embedder_model": sys.argv[3],
    "embedder_dim": sys.argv[4],
}))
' "$tei_cmd" "$profile" "$model" "$dim")"
}

# load_build_images prints "service<TAB>image" for every service with a build:
# section, from dev-tool's narrow image-plan helper (service, image, build flag;
# no environment or secret values). The helper already computes Compose's
# project-prefixed image name for services without an explicit image.
load_build_images() {
  local name image build
  local plan="$TMP_DIR/image-plan.tsv"
  dev_tool v1 image-plan >"$plan" || return 1
  while IFS=$'\t' read -r name image build; do
    [[ -n "$name" && "$build" == "1" ]] || continue
    printf '%s\t%s\n' "$name" "$image"
  done <"$plan"
}

# ensure_images makes the project-prefixed images exist before the first chunk.
# It is idempotent: when every build service already has its image, the set is
# reused and nothing is rebuilt. IBEX_JOURNEY_BUILD=1 explicitly forces a build
# of every build service; it is never the default.
ensure_images() {
  local name image mode start elapsed image_ref
  local -a build_names=() build_images=() missing_names=() missing_images=()
  local force="${IBEX_JOURNEY_BUILD:-0}"

  load_build_images >"$TMP_DIR/build-images.tsv" \
    || fail "build-detect" "cannot read the image plan (v1 image-plan); refusing to guess image names"
  while IFS=$'\t' read -r name image; do
    [[ -n "$name" ]] || continue
    build_names+=("$name")
    build_images+=("$image")
  done <"$TMP_DIR/build-images.tsv"

  if (( ${#build_names[@]} == 0 )); then
    fail "build-detect" "the rendered compose config has no build services"
  fi

  if [[ "$force" == 1 ]]; then
    missing_names=("${build_names[@]}")
    missing_images=("${build_images[@]}")
    mode=forced
    echo "images: IBEX_JOURNEY_BUILD=1 -- forcing a build of ${#missing_names[@]} services under project ${JOURNEY_PROJECT}" >&2
  else
    local i
    for i in "${!build_names[@]}"; do
      if ! image_exists "${build_images[$i]}"; then
        missing_names+=("${build_names[$i]}")
        missing_images+=("${build_images[$i]}")
      fi
    done
    if (( ${#missing_names[@]} == 0 )); then
      echo "images: reusing ${#build_names[@]} existing project images (none missing)" >&2
      artifact_set build "$(python3 -c '
import json, sys
print(json.dumps({"mode": "reused", "services": len(sys.argv[1:]), "seconds": 0}))
' "${build_names[@]}")"
      return 0
    fi
    mode=built-missing
    echo "images: missing ${#missing_names[@]} of ${#build_names[@]}: ${missing_images[*]}" >&2
    echo "images: building ${missing_names[*]} under project ${JOURNEY_PROJECT}" >&2
  fi

  start=$SECONDS
  if ! run_v1 build "${missing_names[@]}"; then
    fail "build" "compose build failed for ${missing_names[*]}; see the journey log"
  fi
  elapsed=$(( SECONDS - start ))
  echo "images: build finished in ${elapsed}s" >&2

  for image_ref in "${missing_images[@]}"; do
    image_exists "$image_ref" || fail "build" "image ${image_ref} is still missing after the build"
  done

  # `services` is the whole build plan, `built` only what this run built. A
  # partial build then cannot make len(built) == services true, which is what
  # record_provenance uses to decide whether the set is bound to this run.
  artifact_set build "$(python3 -c '
import json, sys
mode, seconds, total = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
names = sys.argv[4:]
print(json.dumps({"mode": mode, "services": total, "built": names, "seconds": seconds}))
' "$mode" "$elapsed" "${#build_names[@]}" "${missing_names[@]}")"
}

# journey_plane_completeness COMPLETE MISSING_JSON RSS_JSON -> prints
# "complete<TAB>missing_json". At chunk F the measured sample must cover every
# expected application-plane service (TEI excluded); a missing expected service
# marks the sample incomplete and names it while preserving the measured rows.
journey_plane_completeness() {
  local complete="$1" missing_json="$2" measured_json="$3"
  python3 - "$complete" "$missing_json" "$measured_json" <<'PY'
import json
import sys

complete = sys.argv[1] == "1"
missing = json.loads(sys.argv[2])
measured = json.loads(sys.argv[3])
expected = (
    "postgres", "redis", "objectstore", "auth", "embedder", "memory",
    "api", "context", "worker", "edge", "proxy", "console",
)
for service in expected:
    if service not in measured and service not in missing:
        complete = False
        missing.append(service)
if any(service not in measured for service in expected):
    complete = False
print(("1" if complete else "0") + "\t" + json.dumps(missing))
PY
}

record_chunk() {
  local name="$1" services="$2" gate="${3:-1}" avail rss rss_complete rss_missing rss_file plane_state
  avail="$(mem_available_kb)"
  # snapshot_rss sets SNAPSHOT_RSS_COMPLETE/SNAPSHOT_RSS_MISSING, so it must run
  # in this shell; a command substitution would lose the completeness state.
  rss_file="$(mktemp "${TMP_DIR:-${TMPDIR:-/tmp}}/ibex-rss.XXXXXX")" || fail "chunk-$name" "cannot create the cgroup sample file under ${TMP_DIR:-${TMPDIR:-/tmp}}"
  snapshot_rss >"$rss_file"
  rss="$(cat -- "$rss_file")"
  rm -f -- "$rss_file"
  rss_complete="$SNAPSHOT_RSS_COMPLETE"
  rss_missing="$(printf '%s\n' "${SNAPSHOT_RSS_MISSING[@]}" | awk 'NF' | python3 -c 'import json,sys; print(json.dumps([line.strip() for line in sys.stdin if line.strip()]))')"
  if [[ "$name" == "F" ]]; then
    plane_state="$(journey_plane_completeness "$rss_complete" "$rss_missing" "$rss")" || fail "chunk-$name" "cannot check the chunk F cgroup sample completeness"
    rss_complete="${plane_state%%$'\t'*}"
    rss_missing="${plane_state#*$'\t'}"
  fi
  artifact_append chunks "$(python3 -c '
import json, sys
print(json.dumps({
  "name": sys.argv[1],
  "services": [s for s in sys.argv[2].split(",") if s],
  "mem_available_kb": int(sys.argv[3]),
  "services_rss_bytes": json.loads(sys.argv[4]),
  "services_rss_complete": sys.argv[5] == "1",
  "services_rss_missing": json.loads(sys.argv[6]),
}))' "$name" "$services" "$avail" "$rss" "$rss_complete" "$rss_missing")"
  if (( gate )) && (( avail < RESERVE_KB )); then
    block_reserve "chunk-$name" "MemAvailable ${avail} kB fell below the ${RESERVE_KB} kB reserve after chunk $name; the application plane cannot start" "$avail"
  fi
}

# ---------------------------------------------------------------------------
# In-container memory HTTP helper. The PAT arrives on stdin, never argv. The
# helper returns only selected fields, so no memory content is copied into the
# journey's own output.
# ---------------------------------------------------------------------------
MEM_HELPER=$(cat <<'PY'
import json
import sys
import urllib.error
import urllib.request


def resolve(doc, path):
    cur = doc
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def set_path(record, path, value):
    cur = record
    parts = path.split(".")
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def find(doc, memory_id):
    results = ((doc or {}).get("data") or {}).get("results") or []
    wanted = memory_id.lower()
    for index, item in enumerate(results):
        memory = (item or {}).get("memory") or {}
        if str(memory.get("id", "")).lower() == wanted:
            return {
                "found": True,
                "index": index,
                "rank": item.get("rank"),
                "similarity": item.get("similarity"),
                "memory_id": memory.get("id"),
            }
    return {"found": False, "results_seen": len(results)}


def top_results(doc, limit=5):
    results = ((doc or {}).get("data") or {}).get("results") or []
    out = []
    for item in results[:limit]:
        memory = (item or {}).get("memory") or {}
        out.append(
            {
                "memory_id": memory.get("id"),
                "rank": item.get("rank"),
                "similarity": item.get("similarity"),
                "source": item.get("source"),
            }
        )
    return out


def error_code(doc):
    if not isinstance(doc, dict):
        return None
    detail = doc.get("detail")
    if isinstance(detail, dict) and detail.get("code"):
        return detail.get("code")
    error = doc.get("error")
    if isinstance(error, dict) and error.get("code"):
        return error.get("code")
    return None


env = json.load(sys.stdin)
pat = env.get("pat", "")
base = env.get("base", "http://127.0.0.1:8005").rstrip("/")
out = {}
for req in env.get("requests", []):
    headers = {"Accept": "application/json"}
    headers.update(req.get("headers") or {})
    if not req.get("no_auth") and pat:
        headers["Authorization"] = "Bearer " + pat
    body = req.get("body")
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        base + req["path"], data=data, headers=headers, method=req.get("method", "GET")
    )
    status = 0
    doc = None
    content_type = ""
    body_bytes = None
    try:
        with urllib.request.urlopen(request, timeout=float(req.get("timeout", 120))) as resp:
            status = resp.getcode()
            content_type = resp.headers.get("Content-Type", "") if resp.headers else ""
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        status = exc.code
        content_type = (exc.headers.get("Content-Type", "") if exc.headers else "") or ""
        raw = exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 - network failure is reported, not raised
        out[req.get("name")] = {"name": req.get("name"), "status": 0, "error": type(exc).__name__}
        continue
    body_bytes = len(raw.encode("utf-8"))
    try:
        doc = json.loads(raw) if raw else None
    except ValueError:
        doc = None
    # Content type and body length let a caller report why a response was not
    # usable without ever recording the body (which may carry memory content).
    record = {
        "name": req.get("name"),
        "status": status,
        "error_code": error_code(doc),
        "content_type": content_type or None,
        "body_bytes": body_bytes,
    }
    for path in req.get("extract") or []:
        set_path(record, path, resolve(doc, path))
    if req.get("find_memory_id"):
        record["match"] = find(doc, req["find_memory_id"])
    if req.get("include_top"):
        record["top"] = top_results(doc)
    out[req.get("name")] = record
json.dump(out, sys.stdout)
PY
)

ENVELOPE_BUILDER=$(cat <<'PY'
import json
import sys

lines = sys.stdin.read().splitlines()
if len(lines) < 2:
    raise SystemExit("envelope input must contain the PAT and mode")
pat, mode = lines[0], lines[1]
args = lines[2:]
env = {"pat": pat, "base": "http://127.0.0.1:8005"}
if mode == "write":
    agent, phrase = args[0], args[1]
    env["requests"] = [
        {
            "name": "write",
            "method": "POST",
            "path": "/v1/memories",
            "body": {
                "agent_id": agent,
                "content": phrase,
                "category": "factual",
                "confidence": 0.9,
                "visibility": "agent",
            },
            "extract": [
                "data.id",
                "data.org_id",
                "data.agent_id",
                "data.content_tokens",
                "data.status",
                "data.pii_detected",
                "data.quarantine_reason",
                "meta.message",
                "meta.deduplication.is_duplicate",
            ],
        },
        {
            "name": "write_no_token",
            "method": "POST",
            "path": "/v1/memories",
            "no_auth": True,
            "body": {"agent_id": agent, "content": phrase},
        },
    ]
elif mode == "search":
    agent, phrase, paraphrase, memory_id, random_org = (
        args[0],
        args[1],
        args[2],
        args[3],
        args[4],
    )
    semantic_body = {"agent_id": agent, "query": paraphrase, "limit": 10, "min_similarity": 0.0}
    exact_body = {"agent_id": agent, "query": phrase, "limit": 10, "min_similarity": 0.0}
    # The service's default ANN cutoff is 0.70 (vector_search_min_similarity).
    # A 0.5-0.7 semantic hit would be filtered before the journey could assert
    # the 0.5-0.999 band, so the request asks for 0.0 candidates; the assertion
    # still rejects a score outside the band.
    env["requests"] = [
        {
            "name": "semantic",
            "method": "POST",
            "path": "/v1/memories/search",
            "body": semantic_body,
            "find_memory_id": memory_id,
            "include_top": True,
        },
        {
            "name": "exact",
            "method": "POST",
            "path": "/v1/memories/search",
            "body": exact_body,
            "find_memory_id": memory_id,
            "include_top": True,
        },
        {
            "name": "search_org_mismatch",
            "method": "POST",
            "path": "/v1/memories/search",
            "headers": {"X-Ibex-Org-Id": random_org},
            "body": semantic_body,
            "include_top": True,
        },
        {
            "name": "search_org_control",
            "method": "POST",
            "path": "/v1/memories/search",
            "body": semantic_body,
            "find_memory_id": memory_id,
            "include_top": True,
        },
    ]
print(json.dumps(env))
PY
)

envelope_build() {
  # The builder program is passed with -c; the PAT, mode and arguments are read
  # from stdin so no credential or memory content appears in argv.
  python3 -c "$ENVELOPE_BUILDER"
}

# PII_ANALYZER runs the memory service's own Presidio analyzer on the write
# content when the write is quarantined, so the evidence names the entity types
# and confidence that fired. Only entity_type and score are printed; the content
# and offsets are not recorded.
PII_ANALYZER=$(cat <<'PY'
import json
import sys

from app.config import Settings
from app.pii.engine import build_analyzer

analyzer = build_analyzer(Settings())
results = analyzer.analyze(text=sys.stdin.read(), language="en")
print(json.dumps([{"entity_type": r.entity_type, "score": round(float(r.score), 4)} for r in results]))
PY
)

make_envelope() {
  local pat="$1" out="$2" mode="$3"; shift 3
  local -a args=("$@")
  case "$mode" in
    write)
      # The PAT and the synthetic memory content travel on stdin, never argv.
      printf '%s\n' "$pat" "$mode" "${args[0]}" "${args[1]}" | envelope_build >"$out" ;;
    search)
      printf '%s\n' "$pat" "$mode" "${args[0]}" "${args[1]}" "${args[2]}" "${args[3]}" "${args[4]}" | envelope_build >"$out" ;;
    *)
      printf 'unknown envelope mode: %s\n' "$mode" >&2
      return 2 ;;
  esac
}

mem_exec() {
  local envelope="$1" result="$2"
  dev_tool v1 exec memory python3 -c "$MEM_HELPER" >"$result" 2>>"$LOG_FILE" <"$envelope"
}

# ---------------------------------------------------------------------------
# Host-side HTTP helpers. The PAT is written to a 0600 curl config or request
# file, so it never appears in an argv; the cookie jar is 0600 and removed with
# the temp dir.
# ---------------------------------------------------------------------------
# chat_send PAT AGENT PREFIX [SKIP] issues one chat completion and leaves the
# status in CHAT_STATUS, the body/headers in $TMP_DIR/<prefix>.{body,headers}.
# An empty PAT sends no Authorization header (the unauthenticated negative). The
# PAT is written to a 0600 curl config, never argv; each request has its own
# config so two sessions' credentials never share a file.
chat_send() {
  local pat="$1" agent="$2" prefix="$3" skip="${4:-0}" cfg meta
  CHAT_REQID="$(uuid4)"
  CHAT_IDEM="$(uuid4)"
  printf '{"model":"gpt-4o","messages":[{"role":"user","content":"%s"}]}' "$PHRASE" >"$TMP_DIR/chat.req.json"
  local -a args=(
    --cacert "$CA_FILE" -sS --connect-timeout 5 --max-time 90
    -o "$TMP_DIR/${prefix}.body" -D "$TMP_DIR/${prefix}.headers"
    -w '%{http_code}|%{content_type}|%{size_download}'
    -H "X-IBEX-Agent-ID: $agent"
    -H "X-Request-ID: $CHAT_REQID"
    -H "Idempotency-Key: $CHAT_IDEM"
    -H "$JSON_CONTENT_TYPE"
    -H "Accept: application/json"
    --data-binary "@$TMP_DIR/chat.req.json"
  )
  if [[ -n "$pat" ]]; then
    cfg="$TMP_DIR/curl-${prefix}.cfg"
    printf 'header = "Authorization: Bearer %s"\n' "$pat" >"$cfg"
    chmod 0600 "$cfg"
    args+=(--config "$cfg")
  fi
  [[ "$skip" == 1 ]] && args+=(-H "X-IBEX-Skip-Memory: true")
  meta="$(curl "${args[@]}" "$BASE/v1/chat/completions" || true)"
  # '|' is not an IFS whitespace character, so an empty content type keeps the
  # field and the byte count cannot slide into it.
  IFS='|' read -r CHAT_STATUS CHAT_CONTENT_TYPE CHAT_BODY_BYTES <<<"$meta" || true
  [[ -n "${CHAT_STATUS:-}" ]] || CHAT_STATUS=000
  if [[ -n "$pat" ]]; then
    rm -f "$cfg"
  fi
  return 0
}

# chat_once is the campaign's authenticated request with the primary PAT/agent.
chat_once() {
  local skip="$1" prefix="$2"
  chat_send "$PAT" "$AGENT_ID" "$prefix" "$skip"
}

http_get() {
  local url="$1" cookie="$2" body="$3"
  local -a args=(--cacert "$CA_FILE" -sS --connect-timeout 5 --max-time 30 -o "$body" -w '%{http_code}')
  [[ -n "$cookie" ]] && args+=(-b "$cookie")
  curl "${args[@]}" "$url" || true
}

# http_get_meta URL COOKIE BODY -> prints "status|content_type|body_bytes".
# The JSON contract is requested explicitly so the BFF answers an API read with
# its JSON error envelope rather than a content-negotiated page. '|' is the
# separator journey_rules.parse_http_meta parses, so an empty content type keeps
# the byte count in its own field.
http_get_meta() {
  local url="$1" cookie="$2" body="$3"
  local -a args=(
    --cacert "$CA_FILE" -sS --connect-timeout 5 --max-time 30
    -o "$body" -w '%{http_code}|%{content_type}|%{size_download}'
    -H 'Accept: application/json'
  )
  [[ -n "$cookie" ]] && args+=(-b "$cookie")
  curl "${args[@]}" "$url" || true
}

# parse_http_meta PREFIX META -> sets PREFIX_STATUS, PREFIX_CT, PREFIX_BYTES.
# A transport failure leaves the fields empty; STATUS falls back to "000" so a
# later assertion reports "no response" instead of matching an empty string.
parse_http_meta() {
  local prefix="$1" meta="${2:-}" out="" status="" ctype="" size=""
  # One implementation of the split, in journey_rules.parse_http_meta: '|' is not
  # IFS whitespace, so an empty content type keeps the byte count in its field.
  out="$(python3 "$JOURNEY_RULES" parse-http-meta "$meta" 2>/dev/null)" || out=""
  [[ -n "$out" ]] || out="000||"
  IFS='|' read -r status ctype size <<<"$out" || true
  [[ -n "$status" ]] || status="000"
  printf -v "${prefix}_STATUS" '%s' "$status"
  printf -v "${prefix}_CT" '%s' "$ctype"
  printf -v "${prefix}_BYTES" '%s' "$size"
}

# http_failure_detail STATUS CONTENT_TYPE BODY_BYTES CODE -> one observable
# clause for a failure message. Never includes the body.
http_failure_detail() {
  local status="${1:-}" ctype="${2:-}" size="${3:-}" code="${4:-}"
  printf 'status=%s content-type=%s body-bytes=%s error-code=%s' \
    "${status:-<none>}" "${ctype:-<none>}" "${size:-<none>}" "${code:-<none>}"
}

# record_second_org_step STEP STATUS [CODE] [CONTENT_TYPE] [BODY_BYTES] appends
# the observed result of one call to the artifact immediately, so a later failure
# still leaves the real cause in run.json instead of only the last message.
record_second_org_step() {
  local name="$1" status="${2:-}" code="${3:-}" ctype="${4:-}" size="${5:-}"
  artifact_append legs.second_org_steps "$(python3 -c '
import json
import sys

name, status, code, ctype, size = sys.argv[1:6]
print(json.dumps({
    "step": name,
    "status": status or None,
    "code": code or None,
    "content_type": ctype or None,
    "body_bytes": int(size) if size.isdigit() else None,
}))
' "$name" "$status" "$code" "$ctype" "$size")"
}

# ---------------------------------------------------------------------------
# Preflight decisions (testable through V1_B2_JOURNEY_LIB_ONLY)
# ---------------------------------------------------------------------------

# journey_secret_env_file PATH KEY VALUE [KEY VALUE ...] writes one private env
# file for values that must cross a `sudo -n` boundary. The file is created and
# kept 0600; the caller removes it. Values never appear in argv.
journey_secret_env_file() {
  local path="$1"
  shift
  ( umask 077; : >"$path" ) || return 1
  chmod 0600 -- "$path" || return 1
  while (( $# >= 2 )); do
    local key="$1" value="$2"
    shift 2
    printf '%s=%s\n' "$key" "$value" >>"$path" || return 1
  done
  return 0
}

# journey_discard_secrets removes the private env file on every exit path and
# unsets the variable that would make dev-tool read it again.
journey_discard_secrets() {
  if [[ -n "${SECRET_ENV_FILE:-}" ]]; then
    rm -f -- "$SECRET_ENV_FILE" 2>/dev/null || true
  fi
  SECRET_ENV_FILE=""
  unset IBEX_COMPOSE_EXTRA_ENV_FILE
}

# journey_scrub_credentials removes transient credentials and cookie jars from
# TMP_DIR while leaving the state, logs and other diagnostics in place. It runs
# on every exit path, including the failure-preservation branches, so a
# preserved temp tree never retains a PAT envelope or a console session.
journey_scrub_credentials() {
  local file
  if [[ -n "${TMP_DIR:-}" ]]; then
    for file in write.env.json search.env.json orgb-write.env.json org-b-bootstrap.env org-b-api.env \
    cookies cookies-a cookies-b login.body orga-login.body orgb-login.body; do
      rm -f -- "$TMP_DIR/$file" 2>/dev/null || true
    done
    # An interrupted chat can leave its 0600 curl config behind; it holds the
    # Authorization header.
    rm -f -- "$TMP_DIR"/curl-*.cfg 2>/dev/null || true
  fi
  journey_discard_secrets
}

# journey_network_rows NETWORK prints "container|project" for every container
# attached to NETWORK. A failed engine call is returned, never read as empty.
journey_network_rows() {
  local network="$1"
  "${ENGINE[@]}" ps --filter "network=$network" --format '{{.Names}}|{{.Label "com.docker.compose.project"}}'
}

# journey_network_projects reads rows and prints each distinct project label,
# naming an unlabelled container `<no-compose-project>`.
journey_network_projects() {
  local container project
  while IFS='|' read -r container project; do
    [[ -n "$container" ]] || continue
    printf '%s\n' "${project:-<no-compose-project>}"
  done | awk 'NF' | awk '!seen[$0]++'
}

# journey_foreign_network_projects OWN reads rows and prints every project that
# is not OWN.
journey_foreign_network_projects() {
  local own="$1"
  journey_network_projects | awk -v own="$own" '$0 != own'
}

# journey_postgres_ip CID NETWORK prints CID's address on NETWORK, falling back
# to its first address when the rendered network key differs.
journey_postgres_ip() {
  local cid="$1" network="$2" ip
  ip="$("${ENGINE[@]}" inspect --format '{{range $name, $net := .NetworkSettings.Networks}}{{if $net.IPAddress}}{{$name}}={{$net.IPAddress}}{{"\n"}}{{end}}{{end}}' "$cid" 2>/dev/null \
    | awk -F= -v n="$network" -v k="internal" '$1 == n || $1 == k {print $2; exit}')"
  if [[ -z "$ip" ]]; then
    ip="$("${ENGINE[@]}" inspect --format '{{range $name, $net := .NetworkSettings.Networks}}{{if $net.IPAddress}}{{$net.IPAddress}}{{"\n"}}{{end}}{{end}}' "$cid" 2>/dev/null | head -n1)"
  fi
  printf '%s\n' "$ip"
}

# journey_postgres_resolved prints the addresses `postgres` resolves to from the
# journey's own postgres container. More than one address is a possible alias
# collision; the caller compares all of them with the container's own address.
journey_postgres_resolved() {
  dev_tool v1 exec postgres sh -c 'getent ahostsv4 postgres 2>/dev/null || getent hosts postgres 2>/dev/null' 2>/dev/null \
    | awk '{print $1}' | awk 'NF' | sort -u
}

# journey_assert_postgres_identity NETWORK proves the hostname `postgres`
# resolves only to this journey's own postgres container.
journey_assert_postgres_identity() {
  local network="$1" cid ip resolved bad
  cid="$(dev_tool v1 ps -q postgres 2>/dev/null | head -n1 || true)"
  if [[ -z "$cid" ]]; then
    fail "$STEP_DB_IDENTITY" "the journey's postgres container is not running; cannot prove the database hostname identity"
  fi
  ip="$(journey_postgres_ip "$cid" "$network")" || fail "$STEP_DB_IDENTITY" "cannot read the journey's postgres container address on network ${network}"
  if [[ -z "$ip" ]]; then
    fail "$STEP_DB_IDENTITY" "cannot read the journey's postgres container address on network ${network}"
  fi
  resolved="$(journey_postgres_resolved)" || fail "$STEP_DB_IDENTITY" "the postgres container could not resolve 'postgres'; the database hostname identity is unproven"
  if [[ -z "$resolved" ]]; then
    fail "$STEP_DB_IDENTITY" "the postgres container could not resolve 'postgres'; the database hostname identity is unproven"
  fi
  bad="$(printf '%s\n' "$resolved" | grep -vxF "$ip" || true)"
  if [[ -n "$bad" ]]; then
    fail "$STEP_DB_IDENTITY" "postgres resolves to $(printf '%s' "$bad" | tr '\n' ' '); the journey's postgres is ${ip}. A mis-resolved hostname could reach another project's database."
  fi
}

# journey_assert_network_identity NETWORK PROJECT is the pre-one-shot guard: no
# other project may be attached to the fixed network, and `postgres` must
# resolve to this journey's container before migrate/provision/bootstrap run.
journey_assert_network_identity() {
  local network="$1" project="$2" rows foreign
  rows="$(journey_network_rows "$network")" || block_probe "ps-network" "the network attachment probe failed; its output is inconclusive, not empty. See the journey log."
  foreign="$(printf '%s\n' "$rows" | journey_foreign_network_projects "$project")"
  if [[ -n "$foreign" ]]; then
    block_precondition "network-isolation" "profile network '${network}' has containers from project(s): $(printf '%s' "$foreign" | tr '\n' ' '). The compose file pins a fixed network name, so 'postgres' could resolve to another project's database. Stop those stacks (or use a compose file that scopes the network name) and rerun; this journey's project is '${project}'."
  fi
  journey_assert_postgres_identity "$network"
}

# journey_one_shot runs a one-shot service only after proving the network and
# the postgres identity are still this journey's. The check is inside the same
# function as the run, so a caller cannot run the one-shot without it.
journey_one_shot() {
  journey_assert_network_identity "$NETWORK_NAME" "$JOURNEY_PROJECT" || return $?
  run_v1 "$@"
}

# journey_probe_ownership refuses a project that already has any container,
# running or stopped. `ps -q` alone lists only running containers, so a stopped
# objectstore looked like a fresh project and was later removed by `down`.
journey_probe_ownership() {
  v1_probe PRE_PS_IDS ps dev_tool v1 ps --all -q
  PRE_EXISTING=0
  if [[ -n "$PRE_PS_IDS" ]]; then
    PRE_EXISTING=1
    block_precondition "project-running" "project '${JOURNEY_PROJECT}' already has containers (running or stopped); this journey will not observe, adopt or stop a stack it did not start. Use a fresh IBEX_JOURNEY_PROJECT, or remove that stack yourself first."
  fi
}

# journey_bootstrap_parent creates the journey's own `journey-bootstrap`
# parent at 0700 before the resolver plans the leaf. The parent is the journey's
# private state directory, not an operator-supplied override, so the journey
# creates it here; the shared library still refuses a missing parent for an
# override the operator supplied.
journey_bootstrap_parent() {
  local parent
  parent="$(dirname -- "$JOURNEY_BOOTSTRAP_DIR")"
  if [[ ! -d "$parent" ]]; then
    mkdir -p -- "$parent" 2>/dev/null || block_probe "bootstrap-dir" "cannot create the journey bootstrap parent ${parent}"
    chmod 0700 -- "$parent" 2>/dev/null || block_probe "bootstrap-dir" "cannot restrict ${parent} to 0700"
  fi
}

# journey_bootstrap_plan validates the private bind directory through the
# shared read-only resolver. It creates nothing, so the caller can prove the
# rendered bind first.
journey_bootstrap_plan() {
  v1_probe JOURNEY_RESOLVED_DIR bootstrap-dir dev_tool v1 bootstrap-dir
  if [[ "$JOURNEY_RESOLVED_DIR" != "$JOURNEY_BOOTSTRAP_DIR" ]]; then
    block_probe "bootstrap-dir" "dev-tool resolved the bootstrap bind to '${JOURNEY_RESOLVED_DIR}', not the journey's private '${JOURNEY_BOOTSTRAP_DIR}'"
  fi
}

# journey_bootstrap_own creates/tightens the planned leaf through the deliberate
# materialiser, refuses a stale unowned PAT, and only then writes the owner
# marker. Keeping the create and the owner write in one function means a caller
# cannot claim the directory without materialising it. The parent was created by
# journey_bootstrap_parent before the plan, because the resolver refuses a
# missing parent.
journey_bootstrap_own() {
  local cred
  v1_probe JOURNEY_CREATED_DIR bootstrap-dir-create dev_tool v1 bootstrap-dir-create
  if [[ "$JOURNEY_CREATED_DIR" != "$JOURNEY_BOOTSTRAP_DIR" ]]; then
    block_probe "bootstrap-dir-create" "dev-tool created the bootstrap bind at '${JOURNEY_CREATED_DIR}', not the journey's private '${JOURNEY_BOOTSTRAP_DIR}'"
  fi
  # Both credential destinations are checked before the marker is written: the
  # second-org bootstrap replaces org-b.pat by rename, so an unowned org-b.pat is
  # as dangerous as an unowned bootstrap.pat.
  for cred in bootstrap.pat org-b.pat; do
    [[ -f "$JOURNEY_BOOTSTRAP_DIR/$cred" ]] || continue
    if [[ ! -f "$JOURNEY_BOOTSTRAP_DIR/owner" || "$(cat "$JOURNEY_BOOTSTRAP_DIR/owner" 2>/dev/null)" != "$JOURNEY_PROJECT" ]]; then
      block_precondition "bootstrap-pat-owner" "refusing to write ${JOURNEY_BOOTSTRAP_DIR}/${cred}: it exists but is not owned by project '${JOURNEY_PROJECT}' (owner marker missing or different). Use a fresh IBEX_JOURNEY_PROJECT or remove the stale file after verifying it is not a live credential."
    fi
  done
  printf '%s\n' "$JOURNEY_PROJECT" >"$JOURNEY_BOOTSTRAP_DIR/owner"
  chmod 0600 "$JOURNEY_BOOTSTRAP_DIR/owner"
}

# journey_effective_port ENV_VALUE PROCESS_VALUE FALLBACK returns the value
# Compose and the probes use: a non-empty process value wins over the env-file
# value, which wins over the fallback.
journey_effective_port() {
  local env_port="$1" process_port="$2" fallback="${3:-443}"
  if [[ -n "$process_port" ]]; then printf '%s\n' "$process_port"; return 0; fi
  if [[ -n "$env_port" ]]; then printf '%s\n' "$env_port"; return 0; fi
  printf '%s\n' "$fallback"
}

# journey_reserve_evidence_dir ROOT BASE prints a newly reserved directory.
# mktemp's exclusive create makes concurrent invocations at the same commit and
# second take distinct paths, so neither can overwrite the other's record.
journey_reserve_evidence_dir() {
  local root="$1" base="$2"
  mkdir -p -- "$root" 2>/dev/null || return 1
  mktemp -d "${root}/${base}-XXXXXX"
}

# journey_dirty_digest ROOT hashes the tracked diff, status and untracked files.
# A symlink is hashed as its link text, never followed: an untracked link to
# /dev/zero would otherwise block the digest forever.
journey_dirty_digest() {
  local root="$1" file
  {
    git -C "$root" diff HEAD --binary
    git -C "$root" status --porcelain=v1
    git -C "$root" ls-files -o --exclude-standard -z | while IFS= read -r -d '' file; do
      printf '\0%s\0' "$file"
      if [[ -L "$root/$file" ]]; then
        printf 'symlink:%s' "$(readlink -- "$root/$file" 2>/dev/null || true)"
      elif [[ -f "$root/$file" ]]; then
        cat -- "$root/$file" 2>/dev/null || true
      fi
    done
  } | sha256sum | cut -d' ' -f1
}

# journey_mark_started records ownership at the moment the journey starts the
# stack, which is after the port preflight and before the first `up`. A blocked
# preflight therefore leaves started_by_run false; a failed `up` that may have
# created containers leaves it true so teardown remains eligible.
journey_mark_started() {
  STARTED_BY_US=1
  artifact_set teardown.started_by_run true
}

# render_evidence_dir DIR -> 0 when DIR/run.md matches the current renderer.
# An existing run.md is only overwritten when the generated bytes are identical
# or IBEX_EVIDENCE_REWRITE=1 is set, so committed C2b evidence cannot be
# silently dirtied by a changed label or generator.
render_evidence_dir() {
  local dir="$1" tmp rc=0
  if [[ ! -f "$dir/run.json" ]]; then
    printf 'render: missing %s/run.json\n' "$dir" >&2
    return 2
  fi
  tmp="$(mktemp "${TMPDIR:-/tmp}/ibex-render.XXXXXX")"
  if ! render_run_md "$dir/run.json" "$tmp"; then
    rm -f "$tmp"
    return 1
  fi
  if [[ -f "$dir/run.md" ]] && ! cmp -s "$tmp" "$dir/run.md" \
    && [[ "${IBEX_EVIDENCE_REWRITE:-0}" != 1 ]]; then
    printf 'render: %s/run.md differs from the current renderer; refusing to overwrite committed evidence (set IBEX_EVIDENCE_REWRITE=1 to rewrite)\n' "$dir" >&2
    rc=3
  elif [[ -d "$dir/run.md" ]]; then
    printf 'render: %s/run.md is a directory; refusing to move the rendered output into it\n' "$dir" >&2
    rc=1
  else
    if ! mv -T -- "$tmp" "$dir/run.md"; then
      printf 'render: failed to write %s/run.md\n' "$dir" >&2
      rc=1
    else
      printf 'rendered %s/run.md from %s/run.json\n' "$dir" "$dir"
    fi
  fi
  rm -f "$tmp"
  return "$rc"
}

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
# Test hook: source the script for its functions without running the journey.
# Everything above this line is a function or an environment-only default, so a
# test can source with V1_B2_JOURNEY_LIB_ONLY=1 and call fail/block_probe/
# v1_probe/finish/finalize_artifact directly. Nothing below this line executes.
if [[ "${V1_B2_JOURNEY_LIB_ONLY:-0}" == 1 ]]; then
  return 0 2>/dev/null || exit 0
fi

# `render <evidence-dir>` re-renders run.md from the recorded run.json and
# exits. It never starts the stack, creates an artifact, or writes run.json.
if [[ -n "${RENDER_DIR:-}" ]]; then
  render_evidence_dir "$RENDER_DIR"
  exit $?
fi

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/ibex-b2-journey.XXXXXX")"
STATE_FILE="$TMP_DIR/state.json"
LOG_FILE="$TMP_DIR/journey.log"
printf '{}' >"$STATE_FILE"
# Ownership starts false in this process: a caller-exported STARTED_BY_US=1
# must not make the EXIT trap tear down a stack this run never started.
STARTED_BY_US=0
trap finish EXIT

SOURCE_COMMIT="$(git -C "$ROOT_DIR" rev-parse HEAD)"
SHORT_SHA="${SOURCE_COMMIT:0:12}"
EVIDENCE_ROOT="$ROOT_DIR/engineering/evidence/c2b"
OUT_DIR="$(journey_reserve_evidence_dir "$EVIDENCE_ROOT" "$(compact_utc)-${SHORT_SHA}")" || {
  echo 'cannot reserve a distinct evidence directory' >&2
  exit 1
}

DIRTY=0
DIRTY_DIGEST=""
if [[ -n "$(git -C "$ROOT_DIR" status --porcelain=v1 2>/dev/null)" ]]; then
  DIRTY=1
  DIRTY_DIGEST="$(journey_dirty_digest "$ROOT_DIR")"
fi

artifact_set started_at "$(json_str "$(now_utc)")"
artifact_set source "$(python3 -c '
import json, sys
print(json.dumps({"commit": sys.argv[1], "dirty": sys.argv[2] == "1", "dirty_digest": sys.argv[3] or None}))
' "$SOURCE_COMMIT" "$DIRTY" "$DIRTY_DIGEST")"
# Ownership false before any probe or gate, so a pre-start block keeps the
# explicit started_by_run=false marker on the record.
artifact_set teardown '{"started_by_run": false, "performed": false, "preserved_volumes": true}'
artifact_set reserve_mb "$RESERVE_MB"
artifact_set reserve_mb_default 2048
if (( RESERVE_MB != 2048 )); then
  artifact_set reserve_mb_override "$RESERVE_MB"
  artifact_set reserve_override_reason "$(json_str "${IBEX_JOURNEY_RESERVE_REASON:-}")"
fi
artifact_set capacity_requirement "$(python3 -c '
import json, sys
required = int(sys.argv[1])
default = int(sys.argv[2])
print(json.dumps({
  "required_mb": required,
  "default_mb": default,
  "tei_required_mib": int(sys.argv[3]),
  "reserve_mb": int(sys.argv[4]),
  "override": required != default,
}))' "$CAPACITY_REQUIRED_MB" "$CAPACITY_REQUIRED_DEFAULT_MB" "$CAPACITY_TEI_MIB" "$RESERVE_MB")"
PREFLIGHT_MEM_TOTAL_KB="$(mem_total_kb 2>/dev/null || true)"
PREFLIGHT_AVAIL_KB="$(mem_available_kb 2>/dev/null || true)"
PREFLIGHT_SWAP_USED_KB="$(swap_used_kb 2>/dev/null || true)"
journey_check_memory_probe "$PREFLIGHT_MEM_TOTAL_KB" "$PREFLIGHT_AVAIL_KB" "$PREFLIGHT_SWAP_USED_KB"
artifact_set host "$(python3 -c '
import json, shutil, sys
usage = shutil.disk_usage(sys.argv[4])
print(json.dumps({
  "mem_total_kb": int(sys.argv[1]),
  "mem_available_kb": int(sys.argv[2]),
  "swap_used_kb": int(sys.argv[3]),
  "disk_free_bytes": usage.free,
  "disk_total_bytes": usage.total,
}))
' "$PREFLIGHT_MEM_TOTAL_KB" "$PREFLIGHT_AVAIL_KB" "$PREFLIGHT_SWAP_USED_KB" "$ROOT_DIR")"
if (( PREFLIGHT_AVAIL_KB < CAPACITY_REQUIRED_KB )); then
  block_capacity "preflight-memory" "MemAvailable ${PREFLIGHT_AVAIL_KB} kB is below the ${CAPACITY_REQUIRED_KB} kB pre-start requirement (TEI ${CAPACITY_TEI_MIB} MiB + reserve ${RESERVE_MB} MiB); no stack was started" "$PREFLIGHT_AVAIL_KB"
fi
PREFLIGHT_ENVIRONMENT="${IBEX_ENV:-$(env_val IBEX_ENV "")}"
PREFLIGHT_LLM="${IBEX_LLM_MODE:-$(env_val IBEX_LLM_MODE "")}"
artifact_set posture "$(python3 -c '
import json, sys
print(json.dumps({
  "environment": sys.argv[1] or "unknown",
  "llm_mode": sys.argv[2] or "unknown",
  "source": "env",
}))
' "$PREFLIGHT_ENVIRONMENT" "$PREFLIGHT_LLM")"

if [[ ! -f "$V1_ENV" ]]; then
  block_precondition "preflight-env" "missing $V1_ENV; run make v1-secrets before the journey"
fi
if [[ ! -f "$COMPOSE_FILE" ]]; then
  block_precondition "preflight-compose" "missing $COMPOSE_FILE"
fi
if [[ ! -f "$CA_FILE" ]]; then
  block_precondition "preflight-ca" "missing $CA_FILE; run make v1-secrets"
fi

ALLOW_EXISTING_VOLUME=0
if [[ "${IBEX_JOURNEY_ALLOW_EXISTING_VOLUME:-0}" == 1 ]]; then
  ALLOW_EXISTING_VOLUME=1
fi

# Resolve the effective edge port once. The process value wins over the env
# file, matching Compose and the HTTPS probes; the evidence, port probe and
# request URL all use this value.
EDGE_PORT="$(journey_effective_port "$(env_val IBEX_EDGE_PORT 443)" "${IBEX_EDGE_PORT:-}" 443)"

artifact_set inputs "$(python3 -c '
import hashlib, json, sys
def digest(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()
print(json.dumps({
    "compose_digest": digest(sys.argv[1]),
    "env_digest": digest(sys.argv[2]),
    "edge_port": sys.argv[3],
    "journey_project": sys.argv[4],
    "journey_project_default": sys.argv[5],
    "journey_project_explicit": sys.argv[6] == "1",
    "allow_existing_volume": sys.argv[7] == "1",
}))
' "$COMPOSE_FILE" "$V1_ENV" "$EDGE_PORT" \
  "$JOURNEY_PROJECT" "$JOURNEY_PROJECT_DEFAULT" "$JOURNEY_PROJECT_EXPLICIT" "$ALLOW_EXISTING_VOLUME")"

if (( ${#ENGINE[@]} == 0 )); then
  block_precondition "engine" "cannot resolve the container engine from dev-tool (v1 engine); check IBEX_RUNTIME and IBEX_PODMAN_SUDO"
fi

# The journey's private bootstrap parent must exist before any dev-tool command
# renders the Compose config: the strict resolver refuses an override whose
# parent is missing, and `v1 network-plan` below renders config. Only the parent
# at 0700 is created here; the leaf and owner marker are materialised later
# after the rendered-bind proof.
journey_bootstrap_parent

# Serialise the whole journey for one project before any probe inspects the
# network, volumes or bootstrap bind, or writes the owner marker. The lock is
# held by the open descriptor until this process exits, so one acquisition
# covers preflight probes, start, legs, teardown and the evidence write. A second
# run for the same project fails here without touching the stack; a different
# project is unaffected because the name is a digest of the project.
journey_lock_acquire "$journey_state_root" "$JOURNEY_PROJECT" \
  || fail "journey-lock" "another v1-journey run holds the lock for project ${JOURNEY_PROJECT}; refusing to touch the stack"
log "journey lock held at ${JOURNEY_LOCK_PATH}"

# The compose file pins the network name (`ibex-v1-single-node-internal`), so a
# container from another project attached to that network can make `postgres`
# resolve to their database. Refuse before starting anything if any container
# not belonging to this journey's project is attached. The network name comes
# from the rendered config so the compose file stays the source of truth.
v1_probe NETWORK_PLAN network-plan dev_tool v1 network-plan
NETWORK_NAME="$(printf '%s\n' "$NETWORK_PLAN" | awk -F'\t' '$1 == "internal" {print $2; exit}')"
if [[ -z "$NETWORK_NAME" ]]; then
  fail "network" "cannot resolve the profile's internal network name from the compose config (v1 network-plan)"
fi
NETWORK_PRE_EXISTING=0
NETWORK_ATTACHED_PROJECTS=()
NETWORK_OTHER_PROJECTS=()
v1_probe NETWORK_LS network-ls "${ENGINE[@]}" network ls --format '{{.Name}}'
if printf '%s\n' "$NETWORK_LS" | grep -qxF -- "$NETWORK_NAME"; then
  NETWORK_PRE_EXISTING=1
  v1_probe NETWORK_INSPECT network-inspect "${ENGINE[@]}" network inspect "$NETWORK_NAME"
  v1_probe NETWORK_ROWS ps-network journey_network_rows "$NETWORK_NAME"
  mapfile -t NETWORK_ATTACHED_PROJECTS < <(printf '%s\n' "$NETWORK_ROWS" | journey_network_projects)
  mapfile -t NETWORK_OTHER_PROJECTS < <(printf '%s\n' "$NETWORK_ROWS" | journey_foreign_network_projects "$JOURNEY_PROJECT")
fi
NETWORK_ATTACHED_JSON="$(printf '%s\n' "${NETWORK_ATTACHED_PROJECTS[@]}" | awk 'NF' | python3 -c 'import json, sys; print(json.dumps([line.strip() for line in sys.stdin if line.strip()]))')"
NETWORK_OTHER_JSON="$(printf '%s\n' "${NETWORK_OTHER_PROJECTS[@]}" | awk 'NF' | python3 -c 'import json, sys; print(json.dumps([line.strip() for line in sys.stdin if line.strip()]))')"
artifact_set network "$(python3 -c '
import json, sys
print(json.dumps({
  "name": sys.argv[1],
  "pre_existing": sys.argv[2] == "1",
  "attached_projects": json.loads(sys.argv[3]),
  "other_projects": json.loads(sys.argv[4]),
}))
' "$NETWORK_NAME" "$NETWORK_PRE_EXISTING" "$NETWORK_ATTACHED_JSON" "$NETWORK_OTHER_JSON")"
if (( ${#NETWORK_OTHER_PROJECTS[@]} )); then
  block_precondition "network-isolation" "profile network '${NETWORK_NAME}' already has containers from project(s): ${NETWORK_OTHER_PROJECTS[*]}. The compose file pins a fixed network name, so 'postgres' could resolve to another project's database. Stop those stacks (or use a compose file that scopes the network name) and rerun; this journey's project is '${JOURNEY_PROJECT}'."
fi

# Fail before starting anything when an explicitly targeted project already owns
# a Postgres volume. Adopting it can inherit stale credentials or another
# operator's data, and teardown would stop a stack this run did not start. The
# default project is the journey's own: gen-v1-secrets is idempotent, so a rerun
# after a failed attempt reuses the credentials it created itself.
PG_VOLUME="${JOURNEY_PROJECT}_postgres-data"
v1_probe VOLUME_LS volume-ls "${ENGINE[@]}" volume ls --format '{{.Name}}'
if printf '%s\n' "$VOLUME_LS" | grep -qxF -- "$PG_VOLUME"; then
  if (( ALLOW_EXISTING_VOLUME == 1 )); then
    artifact_set existing_volume_override true
  elif (( JOURNEY_PROJECT_EXPLICIT == 0 )); then
    artifact_set existing_volume_reused true
    echo "project: reusing the journey's own default project '${JOURNEY_PROJECT}' volume ${PG_VOLUME}" >&2
  else
    block_precondition "existing-volume" "Compose project '${JOURNEY_PROJECT}' already has a Postgres volume (${PG_VOLUME}). Refusing to adopt or mutate an existing installation: its credentials may not match this .env, and teardown would stop a stack this run did not start. Use the isolated default (unset IBEX_JOURNEY_PROJECT -> '${JOURNEY_PROJECT_DEFAULT}'), choose a fresh IBEX_JOURNEY_PROJECT, or set IBEX_JOURNEY_ALLOW_EXISTING_VOLUME=1 to reuse this project knowingly."
  fi
fi

# The journey exports its own private bootstrap bind directory. Its parent was
# created before the first config render; the leaf is planned through the
# read-only resolver, proven against every rendered /run/ibex bind, and only
# then created/tightened at 0700 through the deliberate materialiser before the
# owner marker is written; the Compose file mounts it at /run/ibex, so the
# bootstrap one-shot writes its PAT there and never into the profile's bootstrap
# directory. A mismatch is a blocked probe, not a warning.
journey_bootstrap_plan
v1_probe BOOTSTRAP_BINDS bootstrap-binds dev_tool v1 bootstrap-binds
if [[ -z "${BOOTSTRAP_BINDS//[[:space:]]/}" ]]; then
  block_probe "bootstrap-binds" "the rendered compose config has no /run/ibex bind; the bootstrap PAT would not reach the container"
fi
while IFS=$'\t' read -r bind_target bind_source; do
  [[ -n "$bind_target" ]] || continue
  if [[ "$bind_source" != "$JOURNEY_BOOTSTRAP_DIR" ]]; then
    block_probe "bootstrap-binds" "the /run/ibex bind source is '${bind_source}', not the journey's private '${JOURNEY_BOOTSTRAP_DIR}'"
  fi
  case "$bind_source/" in
    "$PROFILE_BOOTSTRAP_DIR/"*)
      block_probe "bootstrap-binds" "the /run/ibex bind source is inside the profile bootstrap directory (${PROFILE_BOOTSTRAP_DIR}); a journey must never write a profile PAT"
      ;;
    *) ;;
  esac
done <<<"$BOOTSTRAP_BINDS"
journey_bootstrap_own
BOOTSTRAP_PAT_PRESENT=false
if [[ -s "$JOURNEY_BOOTSTRAP_DIR/bootstrap.pat" ]]; then
  BOOTSTRAP_PAT_PRESENT=true
fi
artifact_set bootstrap "$(python3 -c '
import json, sys
print(json.dumps({"dir": sys.argv[1], "pat_present": sys.argv[2] == "true"}))
' "$JOURNEY_BOOTSTRAP_DIR" "$BOOTSTRAP_PAT_PRESENT")"

BASE="https://localhost:${EDGE_PORT}"

# A project with any container would skip every startup gate below, including
# the --through chunk-A exit, and could then be reported PASS without this run
# owning what it observed. A stopped container is still a stack this run did not
# create and `down` would remove it, so the probe includes stopped containers.
# A preserved volume with no containers is unaffected.
journey_probe_ownership
artifact_set project "$(python3 -c 'import json,sys; print(json.dumps({"pre_existing": sys.argv[1]=="1"}))' "$PRE_EXISTING")"

if (( PRE_EXISTING == 0 )); then
  if (( EDGE_PORT < 1024 )) && (( EUID != 0 )); then
    block_precondition "preflight-port" "edge port ${EDGE_PORT} is privileged and this run is rootless; set IBEX_EDGE_PORT to a port >= 1024 (for example 8443) before make v1-secrets"
  fi
  if ! port_free "$EDGE_PORT"; then
    block_precondition "preflight-port" "edge port ${EDGE_PORT} is already bound by another process"
  fi
fi

# ---------------------------------------------------------------------------
# Bring-up (six gated chunks) when the profile is not already running.
#
# Compose owns the dependency graph, and api/context/console/proxy share the
# edge container's network namespace (`network_mode: service:edge`). The edge
# container therefore has to exist before chunk E can create api/context, so it
# is started at the head of E and chunk F then starts the proxy and console.
# The artifact records the edge service under both chunks' actual snapshots.
# ---------------------------------------------------------------------------
if (( PRE_EXISTING == 0 )); then
  ensure_images
  journey_mark_started

  # Chunk A: stateful dependencies and their one-shots.
  if ! run_v1 up -d postgres redis objectstore; then
    fail "$CHUNK_A" "compose up failed for postgres/redis/objectstore"
  fi
  wait_healthy postgres 180
  wait_healthy redis 120
  wait_healthy objectstore 180
  # A foreign project can attach to the fixed network after the pre-start check
  # and before these one-shots. Revalidate the network and the postgres identity
  # immediately before each service that can write data, so a migration or
  # bootstrap cannot reach another project's database before the mismatch is
  # detected.
  if ! journey_one_shot run --rm migrate; then
    fail "$CHUNK_A" "migrate one-shot failed"
  fi
  if ! journey_one_shot run --rm --no-deps provision; then
    fail "$CHUNK_A" "provision one-shot failed"
  fi
  # The compose file's bootstrap service writes /run/ibex/bootstrap.pat. The
  # bind source is the journey's private directory (proven in preflight), so the
  # PAT lands there and never in the profile's bootstrap directory. No filename
  # override is passed: the compose file's own path is the only one used.
  if ! journey_one_shot run --rm --no-deps bootstrap; then
    fail "$CHUNK_A" "bootstrap one-shot failed"
  fi
  if [[ ! -s "$JOURNEY_BOOTSTRAP_DIR/bootstrap.pat" ]]; then
    fail "$CHUNK_A" "the bootstrap one-shot did not write ${JOURNEY_BOOTSTRAP_DIR}/bootstrap.pat"
  fi
  artifact_set bootstrap.pat_present true
  record_chunk "A" "postgres,redis,objectstore"

  if [[ "$THROUGH" == "$CHUNK_A" ]]; then
    artifact_set stopped_after "$(json_str "$CHUNK_A")"
    artifact_set outcome '"stopped"'
    log "stopping after ${CHUNK_A} (--through ${CHUNK_A})"
    exit 0
  fi

  # Chunk B: TEI alone, then one real embed and its cgroup peak.
  if ! run_v1 up -d tei; then
    fail "chunk-B" "compose up failed for tei"
  fi
  wait_healthy tei "$TEI_TIMEOUT"
  # Record the chunk without gating on the reserve yet: the memory decision for
  # TEI must be made after the forced embed and its peak read, so the artifact
  # carries the measured peak and required headroom rather than a bare reserve
  # failure.
  record_chunk "B" "tei" 0

  TEI_EMBED_STATUS="$(bounded_exec "$TEI_WARMUP_TIMEOUT" dev_tool v1 exec tei curl -sS --max-time "$TEI_WARMUP_TIMEOUT" -o /dev/null -w '%{http_code}' \
    -X POST -H "$JSON_CONTENT_TYPE" \
    --data-binary '{"inputs":"c2b-b2 embed warmup"}' \
    http://127.0.0.1:80/embed 2>>"$LOG_FILE" || true)"
  sleep 5
  TEI_PEAK_BYTES="$(cgroup_read tei memory.peak memory.max_usage_in_bytes 2>/dev/null || true)"
  TEI_AVAIL_AFTER="$(mem_available_kb)"
  if [[ -z "$TEI_PEAK_BYTES" ]]; then
    fail "tei-peak" "cannot read the TEI container's cgroup memory peak"
  fi
  TEI_RESERVE_HELD=true
  (( TEI_AVAIL_AFTER >= RESERVE_KB )) || TEI_RESERVE_HELD=false
  artifact_set tei "$(python3 -c '
import json, sys
peak = int(sys.argv[1])
print(json.dumps({
  "healthy": True,
  "embed_status": int(sys.argv[2] or 0),
  "peak_bytes": peak,
  "cap_bytes": int(sys.argv[3]),
  "reserve_kb": int(sys.argv[4]),
  "mem_available_after_embed_kb": int(sys.argv[5]),
  "reserve_held": sys.argv[6] == "true",
  "peak_source": "memory.peak",
}))' "$TEI_PEAK_BYTES" "$TEI_EMBED_STATUS" "$TEI_CAP_BYTES" "$RESERVE_KB" "$TEI_AVAIL_AFTER" "$TEI_RESERVE_HELD")"
  if (( TEI_PEAK_BYTES > TEI_CAP_BYTES )); then
    block_memory "tei" "TEI peak ${TEI_PEAK_BYTES} bytes exceeds the ${TEI_CAP_BYTES}-byte cap (${TEI_CAP_MIB} MiB)"
  fi
  if (( TEI_AVAIL_AFTER < RESERVE_KB )); then
    block_reserve "tei" "MemAvailable ${TEI_AVAIL_AFTER} kB fell below the ${RESERVE_KB} kB reserve after TEI; the application plane cannot start" "$TEI_AVAIL_AFTER"
  fi
  if [[ "$TEI_EMBED_STATUS" != "200" ]]; then
    fail "tei-embed" "TEI /embed returned ${TEI_EMBED_STATUS:-<no status>}"
  fi

  # Chunk C: auth and embedder.
  if ! run_v1 up -d --no-deps auth embedder; then
    fail "chunk-C" "compose up failed for auth/embedder"
  fi
  wait_healthy auth 180
  wait_healthy embedder 240
  record_chunk "C" "auth,embedder"

  # Chunk D: memory.
  if ! run_v1 up -d --no-deps memory; then
    fail "chunk-D" "compose up failed for memory"
  fi
  wait_healthy memory 180
  record_chunk "D" "memory"

  # Chunk E: edge (shared netns prerequisite), api, context, worker.
  if ! run_v1 up -d --no-deps edge; then
    fail "chunk-E" "compose up failed for edge (api/context shared netns)"
  fi
  if ! run_v1 up -d --no-deps api context worker; then
    fail "chunk-E" "compose up failed for api/context/worker"
  fi
  wait_healthy api 180
  wait_healthy context 180
  wait_healthy worker 180
  record_chunk "E" "api,context,worker"

  # Chunk F: proxy and console.
  if ! run_v1 up -d --no-deps proxy console; then
    fail "chunk-F" "compose up failed for proxy/console"
  fi
  wait_healthy proxy 180
  wait_healthy console 240
  wait_healthy edge 120
  record_chunk "F" "edge,proxy,console"
fi

# Image and dependency provenance comes from the containers that are actually
# running after bring-up, not from a local tag listing. A reusable image that
# predates this run is recorded as `unknown` source binding.
record_images
record_provenance
record_embedding

# The network guard proved no foreign container is attached before start; this
# assertion proves the hostname the memory client actually uses points at this
# journey's postgres. If `postgres` resolves to any other address, the client
# could read or write another project's database.
PG_CID="$(dev_tool v1 ps -q postgres 2>/dev/null | head -n1 || true)"
if [[ -z "$PG_CID" ]]; then
  fail "$STEP_DB_IDENTITY" "the journey's postgres container is not running; cannot prove the database hostname identity"
fi
PG_IP="$(journey_postgres_ip "$PG_CID" "$NETWORK_NAME")"
if [[ -z "$PG_IP" ]]; then
  fail "$STEP_DB_IDENTITY" "cannot read the journey's postgres container address on network ${NETWORK_NAME}"
fi
CLIENT_RESOLVED="$(dev_tool v1 exec memory python -c 'import socket; print("\n".join(sorted({ai[4][0] for ai in socket.getaddrinfo("postgres", 5432, socket.AF_INET, socket.SOCK_STREAM)})))' 2>/dev/null || true)"
if [[ -z "$CLIENT_RESOLVED" ]]; then
  fail "$STEP_DB_IDENTITY" "the memory container could not resolve 'postgres'; the database hostname identity is unproven"
fi
BAD_IPS="$(printf '%s\n' "$CLIENT_RESOLVED" | sed '/^$/d' | grep -vxF "$PG_IP" || true)"
if [[ -n "$BAD_IPS" ]]; then
  fail "$STEP_DB_IDENTITY" "postgres resolves from the memory container to $(printf '%s' "$BAD_IPS" | tr '\n' ' '); the journey's postgres is ${PG_IP}. A mis-resolved hostname could reach another project's database."
fi
artifact_set postgres_identity "$(python3 -c '
import json, sys
resolved = [x for x in sys.argv[4].splitlines() if x]
print(json.dumps({
  "container_id": sys.argv[1],
  "network": sys.argv[2],
  "ip": sys.argv[3],
  "client_resolved": resolved,
  "matches": True,
}))
' "$PG_CID" "$NETWORK_NAME" "$PG_IP" "$CLIENT_RESOLVED")"

# The proxy's own environment is the effective posture: compose interpolates
# IBEX_ENV and IBEX_LLM_MODE from the shell or .env, so reading the running
# proxy is authoritative. Only those two non-secret variables are read. If the
# proxy is not up (a blocked partial run), keep the preflight value.
PROXY_POSTURE="$(dev_tool v1 exec proxy sh -c 'printf "IBEX_ENV=%s\n" "${IBEX_ENV-}"; printf "IBEX_LLM_MODE=%s\n" "${IBEX_LLM_MODE-}"' 2>/dev/null || true)"
PROXY_ENVIRONMENT="unknown"
PROXY_LLM="unknown"
while IFS= read -r line; do
  case "$line" in
    IBEX_ENV=*)
      PROXY_ENVIRONMENT="${line#IBEX_ENV=}"
      [[ -n "$PROXY_ENVIRONMENT" ]] || PROXY_ENVIRONMENT="unknown" ;;
    IBEX_LLM_MODE=*)
      PROXY_LLM="${line#IBEX_LLM_MODE=}"
      [[ -n "$PROXY_LLM" ]] || PROXY_LLM="unknown" ;;
    *) ;;
  esac
done <<<"$PROXY_POSTURE"
if [[ -n "$PROXY_POSTURE" ]]; then
  artifact_set posture "$(python3 -c '
import json, sys
print(json.dumps({
  "environment": sys.argv[1],
  "llm_mode": sys.argv[2],
  "source": "proxy",
}))
' "$PROXY_ENVIRONMENT" "$PROXY_LLM")"
fi

# ---------------------------------------------------------------------------
# Credentials and ids
# ---------------------------------------------------------------------------
PAT_RC=0
PAT="$(dev_tool v1 read-pat 2>>"$LOG_FILE")" || PAT_RC=$?
if (( PAT_RC != 0 )); then
  if (( PAT_RC == 3 )); then
    block_precondition "read-pat" "no readable bootstrap PAT at ${JOURNEY_BOOTSTRAP_DIR}/bootstrap.pat; the one-time PAT is written by the first ${CHUNK_A} bootstrap for project '${JOURNEY_PROJECT}'. Use a fresh IBEX_JOURNEY_PROJECT if this one predates the private bootstrap directory; the profile-wide bootstrap.pat is deliberately not read."
  fi
  block_probe "read-pat" "dev-tool v1 read-pat failed (exit ${PAT_RC}); the bootstrap PAT could not be read, so this is not the same as an absent PAT"
fi
if [[ -z "${PAT:-}" ]]; then
  block_probe "read-pat" "dev-tool v1 read-pat exited 0 with empty output; the bootstrap PAT could not be read"
fi
# The PAT is written into a curl config and a JSON envelope. Refuse a value that
# would break either format rather than corrupt the request or the reason.
if [[ "$PAT" == *'"'* || "$PAT" == *'\'* || "$PAT" == *[[:space:]]* ]]; then
  block_precondition "read-pat" "bootstrap PAT contains a character this journey will not embed; refusing"
fi

v1_probe IDS_JSON ids dev_tool v1 ids
ORG_ID="$(printf '%s' "$IDS_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("org_id",""))' 2>/dev/null || true)"
AGENT_ID="$(printf '%s' "$IDS_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("agent_id",""))' 2>/dev/null || true)"
if [[ -z "$ORG_ID" || -z "$AGENT_ID" ]]; then
  fail "ids" "cannot resolve the bootstrap org/agent ids from the profile database"
fi
v1_probe ORG_COUNT org-count dev_tool v1 pg-exec \
  "SELECT count(*) FROM ibex_core.organizations WHERE deleted_at IS NULL"
if [[ ! "$ORG_COUNT" =~ ^[0-9]+$ ]]; then
  block_probe "org-count" "the organization count query returned '${ORG_COUNT}', not a non-negative integer; the tenant inventory cannot be stated"
fi
artifact_set ids "$(python3 -c 'import json,sys; print(json.dumps({"org_id":sys.argv[1],"agent_id":sys.argv[2],"org_count":int(sys.argv[3] or 0)}))' "$ORG_ID" "$AGENT_ID" "$ORG_COUNT")"

# Run-scoped marker with nothing PII-shaped: no UUID, email, phone, national-id
# or card-number pattern, and no long hex run. Presidio quarantined the earlier
# UUID-bearing marker (202, pii_low_confidence), so the marker is a short random
# word plus four digits, kept prominent in the content so search returns it.
MARKER_WORDS=(plover lantern river quill maple oriole cedar harbor meadow cinder falcon willow amber compass thistle glacier juniper pebble sparrow tundra velvet walnut zephyr birch)
MARKER_WORD="${MARKER_WORDS[$((RANDOM % ${#MARKER_WORDS[@]}))]}"
MARKER_NUMBER=$(printf '%04d' $((RANDOM % 10000)))
MARKER="c2b-journey marker ${MARKER_WORD}-${MARKER_NUMBER}"
# The topic carries a run-unique, letter-only code derived from the run id.
# Each hex digit maps injectively to a letter (0-9a-f -> g-v), so the code is
# unique per run without looking like a digit/hex PII pattern. A rerun against
# the same volume therefore cannot collide with an earlier memory and rank 1
# stays deterministic.
RUN_ID="$(uuid4)"
RUN_CODE="$(printf '%s' "${RUN_ID%%-*}" | tr '0-9a-f' 'ghijklmnopqrstuv')"
TOPIC_WORDS=(observatory lighthouse orangery aviary boathouse clocktower greenhouse millpond)
TOPIC_WORD="${TOPIC_WORDS[$((RANDOM % ${#TOPIC_WORDS[@]}))]}"
TOPIC="${TOPIC_WORD}-${RUN_CODE}"
PHRASE="${MARKER}: the spare key for the ${TOPIC} lives in the blue tin"
# The primary search is a paraphrase that deliberately omits the marker and the
# exact wording, so an exact-match shortcut cannot satisfy its rank/similarity
# assertion. The exact-content query (PHRASE) is kept as the verbatim ceiling.
PARAPHRASE="where is the spare key for the ${TOPIC} kept"
MARKER_DIGEST="$(printf '%s' "$PHRASE" | sha256sum | cut -d' ' -f1)"
PARAPHRASE_DIGEST="$(printf '%s' "$PARAPHRASE" | sha256sum | cut -d' ' -f1)"
artifact_set run_id "$(json_str "$RUN_ID")"
artifact_set marker_digest "$(json_str "$MARKER_DIGEST")"
artifact_set paraphrase_digest "$(json_str "$PARAPHRASE_DIGEST")"

# ---------------------------------------------------------------------------
# Leg 1: Write (inside the memory container; PAT on stdin)
# ---------------------------------------------------------------------------
make_envelope "$PAT" "$TMP_DIR/write.env.json" write "$AGENT_ID" "$PHRASE"
if ! mem_exec "$TMP_DIR/write.env.json" "$TMP_DIR/write.result.json"; then
  fail "write" "the in-container memory HTTP helper failed to run"
fi
WRITE_STATUS="$(json_get "$TMP_DIR/write.result.json" write.status)"
if [[ "$WRITE_STATUS" == "202" ]]; then
  Q_STATUS="$(json_get "$TMP_DIR/write.result.json" write.data.status)"
  Q_REASON="$(json_get "$TMP_DIR/write.result.json" write.data.quarantine_reason)"
  Q_PII="$(json_get "$TMP_DIR/write.result.json" write.data.pii_detected)"
  PII_FINDINGS="$(printf '%s' "$PHRASE" | dev_tool v1 exec memory python -c "$PII_ANALYZER" 2>>"$LOG_FILE" || true)"
  [[ -n "$PII_FINDINGS" ]] || PII_FINDINGS="[]"
  artifact_set write_quarantine "$(python3 -c '
import json, sys
print(json.dumps({
  "status": sys.argv[1] or None,
  "quarantine_reason": sys.argv[2] or None,
  "pii_detected": sys.argv[3] == "true",
}))' "$Q_STATUS" "$Q_REASON" "$Q_PII")"
  artifact_set write_pii_findings "$PII_FINDINGS"
  fail "write" "POST /v1/memories returned 202 (quarantined, reason=${Q_REASON:-<none>}, pii_detected=${Q_PII:-<none>}); PII findings recorded"
fi
[[ "$WRITE_STATUS" == "201" ]] || fail "write" "POST /v1/memories returned ${WRITE_STATUS:-<none>}, want 201"
MEM_ID="$(json_get "$TMP_DIR/write.result.json" write.data.id)"
WRITE_ORG="$(json_get "$TMP_DIR/write.result.json" write.data.org_id)"
WRITE_AGENT="$(json_get "$TMP_DIR/write.result.json" write.data.agent_id)"
WRITE_TOKENS="$(json_get "$TMP_DIR/write.result.json" write.data.content_tokens)"
IS_DUP="$(json_get "$TMP_DIR/write.result.json" write.meta.deduplication.is_duplicate)"
NO_TOKEN_STATUS="$(json_get "$TMP_DIR/write.result.json" write_no_token.status)"
[[ -n "$MEM_ID" ]] || fail "write" "201 response carried no data.id"
[[ "$WRITE_ORG" == "$ORG_ID" ]] || fail "write" "response org_id ${WRITE_ORG} != ${ORG_ID}"
[[ "$WRITE_AGENT" == "$AGENT_ID" ]] || fail "write" "response agent_id ${WRITE_AGENT} != ${AGENT_ID}"
[[ "$IS_DUP" == "false" ]] || fail "write" "deduplication.is_duplicate is ${IS_DUP}, want false"
[[ "$NO_TOKEN_STATUS" == "401" ]] || fail "write" "unauthenticated write returned ${NO_TOKEN_STATUS}, want 401"
artifact_set legs.write "$(python3 -c '
import json, sys
print(json.dumps({
  "status": int(sys.argv[1]),
  "memory_id": sys.argv[2],
  "org_id": sys.argv[3],
  "agent_id": sys.argv[4],
  "content_tokens": int(sys.argv[5]),
  "is_duplicate": sys.argv[6] == "true",
  "negative_no_token_status": int(sys.argv[7]),
}))' "$WRITE_STATUS" "$MEM_ID" "$WRITE_ORG" "$WRITE_AGENT" "$WRITE_TOKENS" "$IS_DUP" "$NO_TOKEN_STATUS")"

# ---------------------------------------------------------------------------
# Leg 2: Search (inside the memory container)
# ---------------------------------------------------------------------------
RANDOM_ORG="$(uuid4)"
make_envelope "$PAT" "$TMP_DIR/search.env.json" search "$AGENT_ID" "$PHRASE" "$PARAPHRASE" "$MEM_ID" "$RANDOM_ORG"
if ! mem_exec "$TMP_DIR/search.env.json" "$TMP_DIR/search.result.json"; then
  fail "search" "the in-container memory HTTP helper failed to run"
fi

# A semantic-search miss is reported with the ids, ranks and similarities that
# came back, never resolved by loosening the assertion.
search_observed() {
  python3 - "$TMP_DIR/search.result.json" <<'PY'
import json
import sys


def summarize(record, kind):
    match = record.get("match") or {}
    return {
        "kind": kind,
        "status": record.get("status"),
        "found": match.get("found"),
        "rank": match.get("rank"),
        "similarity": match.get("similarity"),
        "returned_memory_id": match.get("memory_id"),
        "top": record.get("top") or [],
    }


with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)
print(json.dumps({
    "semantic": summarize(doc.get("semantic", {}), "paraphrase"),
    "exact": summarize(doc.get("exact", {}), "exact-content"),
}))
PY
}

search_fail() {
  local reason="$1" observed
  observed="$(search_observed)"
  artifact_set search_observed "$observed"
  log "search observed (paraphrase): ${observed}"
  fail "search" "$reason"
}

SEM_STATUS="$(json_get "$TMP_DIR/search.result.json" semantic.status)"
SEM_FOUND="$(json_get "$TMP_DIR/search.result.json" semantic.match.found)"
SEM_RANK="$(json_get "$TMP_DIR/search.result.json" semantic.match.rank)"
SEM_SIM="$(json_get "$TMP_DIR/search.result.json" semantic.match.similarity)"
SEM_ID="$(json_get "$TMP_DIR/search.result.json" semantic.match.memory_id)"
EXACT_STATUS="$(json_get "$TMP_DIR/search.result.json" exact.status)"
EXACT_FOUND="$(json_get "$TMP_DIR/search.result.json" exact.match.found)"
EXACT_RANK="$(json_get "$TMP_DIR/search.result.json" exact.match.rank)"
EXACT_SIM="$(json_get "$TMP_DIR/search.result.json" exact.match.similarity)"
EXACT_ID="$(json_get "$TMP_DIR/search.result.json" exact.match.memory_id)"
NEG_ORG_STATUS="$(json_get "$TMP_DIR/search.result.json" search_org_mismatch.status)"
NEG_ORG_CODE="$(json_get "$TMP_DIR/search.result.json" search_org_mismatch.error_code)"
CONTROL_STATUS="$(json_get "$TMP_DIR/search.result.json" search_org_control.status)"
CONTROL_FOUND="$(json_get "$TMP_DIR/search.result.json" search_org_control.match.found)"

[[ "$SEM_STATUS" == "200" ]] || search_fail "paraphrase search returned ${SEM_STATUS:-<none>}, want 200"
[[ "$SEM_FOUND" == "true" ]] || search_fail "paraphrase search did not return the written memory id ${MEM_ID}"
[[ "$SEM_ID" == "$MEM_ID" ]] || search_fail "paraphrase returned memory ${SEM_ID:-<none>}, want ${MEM_ID}"
[[ "$SEM_RANK" == "1" ]] || search_fail "paraphrase rank ${SEM_RANK:-<none>}, want 1"
journey_search_scores_ok "$SEM_SIM" "$EXACT_SIM" \
  || search_fail "search similarities paraphrase=${SEM_SIM:-<none>} exact=${EXACT_SIM:-<none>}, want numeric values with 0.5 < paraphrase < 0.999 and paraphrase < exact"
[[ "$EXACT_STATUS" == "200" ]] || search_fail "exact-content search returned ${EXACT_STATUS:-<none>}, want 200"
[[ "$EXACT_FOUND" == "true" ]] || search_fail "exact-content search did not return the written memory id ${MEM_ID}"
[[ "$EXACT_ID" == "$MEM_ID" ]] || search_fail "exact-content returned memory ${EXACT_ID:-<none>}, want ${MEM_ID}"
[[ "$NEG_ORG_STATUS" == "403" ]] || search_fail "org-mismatch search returned ${NEG_ORG_STATUS}, want 403"
[[ "$NEG_ORG_CODE" == "ORG_MISMATCH" ]] || search_fail "org-mismatch code ${NEG_ORG_CODE:-<none>}, want ORG_MISMATCH"
[[ "$CONTROL_STATUS" == "200" ]] || search_fail "own-org control search returned ${CONTROL_STATUS}, want 200"
[[ "$CONTROL_FOUND" == "true" ]] || search_fail "own-org control search did not find the written memory"

artifact_set legs.search "$(python3 -c '
import json, sys
print(json.dumps({
  "semantic": {
    "kind": "paraphrase",
    "status": int(sys.argv[1]),
    "found": sys.argv[2] == "true",
    "rank": int(sys.argv[3]),
    "similarity": float(sys.argv[4]),
    "memory_id": sys.argv[5],
  },
  "exact": {
    "kind": "exact-content",
    "status": int(sys.argv[6]),
    "found": sys.argv[7] == "true",
    "rank": int(sys.argv[8]),
    "similarity": float(sys.argv[9]),
    "memory_id": sys.argv[10],
  },
  "negative_org_status": int(sys.argv[11]),
  "negative_org_code": sys.argv[12],
  "control_status": int(sys.argv[13]),
  "control_found": sys.argv[14] == "true",
  "random_org": sys.argv[15],
}))' "$SEM_STATUS" "$SEM_FOUND" "$SEM_RANK" "$SEM_SIM" "$SEM_ID" \
  "$EXACT_STATUS" "$EXACT_FOUND" "$EXACT_RANK" "$EXACT_SIM" "$EXACT_ID" \
  "$NEG_ORG_STATUS" "$NEG_ORG_CODE" "$CONTROL_STATUS" "$CONTROL_FOUND" "$RANDOM_ORG")"

# ---------------------------------------------------------------------------
# Leg 3: Chat through the edge, then the evidence attribution proof
# ---------------------------------------------------------------------------
CHAT_OK=0
CHAT_ATTEMPTS=0
for (( attempt = 1; attempt <= CHAT_MAX_ATTEMPTS; attempt++ )); do
  chat_once 0 chat
  CHAT_ATTEMPTS=$attempt
  [[ "$CHAT_STATUS" == "200" ]] || fail "chat" "chat completion returned ${CHAT_STATUS:-<none>}, want 200"
  chat_body_ok "$TMP_DIR/chat.body" || fail "chat" "chat body is not one non-empty assistant message"
  CHAT_ECHO_RID="$(header_value "$TMP_DIR/chat.headers" X-Request-ID)"
  CHAT_FALLBACK="$(header_value "$TMP_DIR/chat.headers" X-IBEX-Context-Fallback)"
  CHAT_MEMORIES="$(header_value "$TMP_DIR/chat.headers" X-IBEX-Memories-Injected)"
  CHAT_TOKENS="$(header_value "$TMP_DIR/chat.headers" X-IBEX-Context-Tokens)"
  [[ "$CHAT_ECHO_RID" == "$CHAT_REQID" ]] || fail "chat" "response X-Request-ID ${CHAT_ECHO_RID:-<none>} does not echo the sent ${CHAT_REQID}"
  if [[ "$CHAT_FALLBACK" == "false" && "$CHAT_MEMORIES" =~ ^[0-9]+$ && "$CHAT_MEMORIES" -ge 1 \
    && "$CHAT_TOKENS" =~ ^[0-9]+$ && "$CHAT_TOKENS" -gt 0 ]]; then
    CHAT_OK=1
    CHAT_SUCCESS_REQID="$CHAT_REQID"
    CHAT_SUCCESS_STATUS="$CHAT_STATUS"
    CHAT_SUCCESS_FALLBACK="$CHAT_FALLBACK"
    CHAT_SUCCESS_MEMORIES="$CHAT_MEMORIES"
    CHAT_SUCCESS_TOKENS="$CHAT_TOKENS"
    break
  fi
  CHAT_FALLBACK_REASON="$(header_value "$TMP_DIR/chat.headers" X-IBEX-Context-Fallback-Reason)"
  if journey_chat_should_retry "$attempt" "$CHAT_MAX_ATTEMPTS" "$CHAT_FALLBACK" "${CHAT_FALLBACK_REASON:-}"; then
    log "chat attempt ${attempt} degraded context assembly (${CHAT_FALLBACK_REASON}); retrying while the cold path warms"
    sleep "$((1 << (attempt - 1)))"
    continue
  fi
  fail "chat" "context headers not acceptable (fallback=${CHAT_FALLBACK:-<none>} reason=${CHAT_FALLBACK_REASON:-<unclassified>} memories=${CHAT_MEMORIES:-<none>} tokens=${CHAT_TOKENS:-<none>})"
done
(( CHAT_OK == 1 )) || fail "chat" "chat did not produce an injecting, non-degraded completion after ${CHAT_MAX_ATTEMPTS} attempts"

# Negative: skip-memory must omit the context headers.
chat_once 1 skip
SKIP_REQID="$CHAT_REQID"
SKIP_STATUS="$CHAT_STATUS"
[[ "$SKIP_STATUS" == "200" ]] || fail "$STEP_CHAT_SKIP" "skip-memory chat returned ${SKIP_STATUS:-<none>}, want 200"
chat_body_ok "$TMP_DIR/skip.body" || fail "$STEP_CHAT_SKIP" "skip-memory chat body is not one non-empty assistant message"
SKIP_HAS_HEADERS=false
for header in X-IBEX-Context-Fallback X-IBEX-Memories-Injected X-IBEX-Context-Tokens; do
  if [[ -n "$(header_value "$TMP_DIR/skip.headers" "$header")" ]]; then
    SKIP_HAS_HEADERS=true
  fi
done
[[ "$SKIP_HAS_HEADERS" == "false" ]] || fail "$STEP_CHAT_SKIP" "skip-memory response still carried a context header"

# Headers alone are weak: an injection that omitted them would pass. The durable
# proof is the candidate table. The proxy writes one evidence_runs row per chat
# request (including skip-memory, as the persisted DB shows), so its presence is
# expected and is recorded; the assertion is that no evidence_score_candidates
# row exists for this request id.
SKIP_RUN_FOUND=false
SKIP_CANDIDATES=0
SKIP_RUN_COUNT=0
for (( second = 0; second < EVIDENCE_POLL_SECONDS; second++ )); do
  v1_probe SKIP_COUNTS skip-evidence dev_tool v1 pg-exec-rows '|' \
    "SELECT (SELECT count(*) FROM ibex_core.evidence_runs WHERE org_id='${ORG_ID}'::uuid AND request_id='${SKIP_REQID}'), (SELECT count(*) FROM ibex_core.evidence_score_candidates WHERE org_id='${ORG_ID}'::uuid AND request_id='${SKIP_REQID}')"
  IFS='|' read -r SKIP_RUN_COUNT SKIP_CANDIDATES <<<"$SKIP_COUNTS"
  if [[ ! "$SKIP_RUN_COUNT" =~ ^[0-9]+$ || ! "$SKIP_CANDIDATES" =~ ^[0-9]+$ ]]; then
    block_probe "skip-evidence" "the skip-memory evidence query returned '${SKIP_COUNTS}', not two non-negative integers; zero candidates is unproven"
  fi
  if (( SKIP_CANDIDATES > 0 )); then
    break
  fi
  if (( SKIP_RUN_COUNT > 0 )); then
    SKIP_RUN_FOUND=true
    break
  fi
  sleep 1
done
if (( SKIP_CANDIDATES > 0 )); then
  fail "$STEP_CHAT_SKIP" "skip-memory request ${SKIP_REQID} produced ${SKIP_CANDIDATES} evidence_score_candidates row(s); headers were absent but assembly evidence was not"
fi
if [[ "$SKIP_RUN_FOUND" != "true" ]]; then
  fail "$STEP_CHAT_SKIP" "no evidence_runs row for skip-memory request ${SKIP_REQID} within ${EVIDENCE_POLL_SECONDS}s; a missing run row is not proof that memory was skipped"
fi

# Evidence attribution: poll for the (org_id, request_id, memory_id) candidate
# with exclusion='included' and a non-null final_rank, joined to its run.
EVIDENCE_FOUND=0
EV_EXCLUSION=""
EV_FINAL_RANK=""
EV_SIM=""
EV_RUN_ID=""
EV_TRACE_ID=""
EVIDENCE_SQL="SELECT c.exclusion, c.final_rank, c.similarity, c.run_id::text, r.trace_id
FROM ibex_core.evidence_score_candidates c
JOIN ibex_core.evidence_runs r ON r.id = c.run_id AND r.org_id = c.org_id
WHERE c.org_id = '${ORG_ID}'::uuid
  AND c.request_id = '${CHAT_SUCCESS_REQID}'
  AND c.memory_id = '${MEM_ID}'::uuid
  AND c.exclusion = 'included'
  AND c.final_rank IS NOT NULL
ORDER BY c.created_at DESC
LIMIT 1"
for (( second = 0; second < EVIDENCE_POLL_SECONDS; second++ )); do
  v1_probe EVIDENCE_LINE evidence-query dev_tool v1 pg-exec-rows '|' "$EVIDENCE_SQL"
  if [[ -n "$EVIDENCE_LINE" ]]; then
    IFS='|' read -r EV_EXCLUSION EV_FINAL_RANK EV_SIM EV_RUN_ID EV_TRACE_ID <<<"$EVIDENCE_LINE"
    EVIDENCE_FOUND=1
    break
  fi
  sleep 1
done
(( EVIDENCE_FOUND == 1 )) || fail "chat-evidence" "no evidence_score_candidates row for request ${CHAT_SUCCESS_REQID} and memory ${MEM_ID} within ${EVIDENCE_POLL_SECONDS}s"
artifact_set legs.chat "$(python3 -c '
import json, sys
print(json.dumps({
  "status": int(sys.argv[1]),
  "assistant": True,
  "request_id": sys.argv[2],
  "echo_matches": True,
  "fallback": sys.argv[3],
  "memories_injected": int(sys.argv[4]),
  "context_tokens": int(sys.argv[5]),
  "attempts": int(sys.argv[6]),
  "evidence": {
    "found": True,
    "exclusion": sys.argv[7],
    "final_rank": int(sys.argv[8]),
    "similarity": float(sys.argv[9]),
    "run_id": sys.argv[10],
    "trace_id": sys.argv[11],
  },
  "negative_skip_status": int(sys.argv[12]),
  "negative_skip_has_context_headers": sys.argv[13] == "true",
  "negative_skip_evidence_run_found": sys.argv[14] == "true",
  "negative_skip_candidates": int(sys.argv[15]),
}))' "$CHAT_SUCCESS_STATUS" "$CHAT_SUCCESS_REQID" "$CHAT_SUCCESS_FALLBACK" "$CHAT_SUCCESS_MEMORIES" "$CHAT_SUCCESS_TOKENS" "$CHAT_ATTEMPTS" \
  "$EV_EXCLUSION" "$EV_FINAL_RANK" "$EV_SIM" "$EV_RUN_ID" "$EV_TRACE_ID" "$SKIP_STATUS" "$SKIP_HAS_HEADERS" \
  "$SKIP_RUN_FOUND" "$SKIP_CANDIDATES")"

# ---------------------------------------------------------------------------
# Leg 4: Console (BFF on the edge; PAT on stdin into a 0600 cookie jar)
# ---------------------------------------------------------------------------
# The PAT travels on stdin to curl's request body, so it never appears in an
# argv. curl buffers a `--data-binary @-` body and sends a Content-Length, which
# the BFF's capped reader requires. The jar is created under umask 077 (0600).
LOGIN_STATUS="$(printf '{"pat":"%s"}' "$PAT" | curl --cacert "$CA_FILE" -sS \
  --connect-timeout 5 --max-time 30 \
  -o "$TMP_DIR/login.body" -c "$TMP_DIR/cookies" -w '%{http_code}' \
  -H "$JSON_CONTENT_TYPE" --data-binary @- \
  "$BASE/api/operator/session/login" || true)"
chmod 0600 "$TMP_DIR/cookies"
[[ "$LOGIN_STATUS" == "200" ]] || fail "console-login" "POST /api/operator/session/login returned ${LOGIN_STATUS:-<none>}, want 200"

DETAIL_STATUS="$(http_get "$BASE/api/operator/memories/${MEM_ID}" "$TMP_DIR/cookies" "$TMP_DIR/detail.body")"
[[ "$DETAIL_STATUS" == "200" ]] || fail "console-detail" "GET /api/operator/memories/${MEM_ID} returned ${DETAIL_STATUS:-<none>}, want 200"
DETAIL_ID="$(json_get "$TMP_DIR/detail.body" id)"
DETAIL_AGENT="$(json_get "$TMP_DIR/detail.body" agent_id)"
DETAIL_TOMBSTONED="$(json_get "$TMP_DIR/detail.body" tombstoned)"
[[ "$DETAIL_ID" == "$MEM_ID" ]] || fail "console-detail" "Console memory id ${DETAIL_ID:-<none>} != ${MEM_ID}"
[[ "$DETAIL_AGENT" == "$AGENT_ID" ]] || fail "console-detail" "Console memory agent ${DETAIL_AGENT:-<none>} != ${AGENT_ID}"
[[ "$DETAIL_TOMBSTONED" == "false" ]] || fail "console-detail" "Console memory tombstoned is ${DETAIL_TOMBSTONED:-<none>}, want false"

NO_COOKIE_STATUS="$(http_get "$BASE/api/operator/memories/${MEM_ID}" "" "$TMP_DIR/nocookie.body")"
[[ "$NO_COOKIE_STATUS" == "401" ]] || fail "console-no-cookie" "GET without a cookie returned ${NO_COOKIE_STATUS:-<none>}, want 401"
artifact_set legs.console "$(python3 -c '
import json, sys
print(json.dumps({
  "login_status": int(sys.argv[1]),
  "detail_status": int(sys.argv[2]),
  "detail_id_matches": sys.argv[3] == "1",
  "detail_agent_matches": sys.argv[4] == "1",
  "tombstoned": sys.argv[5] != "1",
  "negative_no_cookie_status": int(sys.argv[6]),
}))' "$LOGIN_STATUS" "$DETAIL_STATUS" \
  "$([[ "$DETAIL_ID" == "$MEM_ID" ]] && echo 1 || echo 0)" \
  "$([[ "$DETAIL_AGENT" == "$AGENT_ID" ]] && echo 1 || echo 0)" \
  "$([[ "$DETAIL_TOMBSTONED" == "false" ]] && echo 1 || echo 0)" \
  "$NO_COOKIE_STATUS")"

# ---------------------------------------------------------------------------
# Leg 5: Real second-org tenant proof.
#
# The earlier console negative used a random UUID, which proves only that an
# unknown id is absent, not that another tenant's real object is hidden. This
# leg provisions a genuine second organization through the product's own
# bootstrap, writes a real memory as org B, and proves the boundary with two
# real sessions. Nothing here bypasses RLS or the org filter: every read and
# write goes through the memory service, the BFF, or the proxy using that org's
# own credential. The stable slug keeps a rerun against the same project volume
# from creating a third tenant.
# ---------------------------------------------------------------------------
ORG_B_SLUG="ibex-second-org"
ORG_B_NAME="IBEX Second Org"
ORG_B_EMAIL="second-owner@ibex.local"
ORG_B_USER_NAME="Second Owner"
ORG_B_AGENT_NAME="Second Agent"
ORG_B_AGENT_SLUG="second"
ORG_B_PAT_NAME="Second Org PAT"
# A distinct PAT-shaped service token. Org A's token already owns its prefix, and
# the bootstrap refuses to rebind a prefix to another organization
# (`prefix_conflict`). This value is used once by the bootstrap and never
# printed, logged, or recorded.
ORG_B_MEMORY_TOKEN="$(python3 -c 'import base64, os, uuid; print("ibex_pat_%s_%s" % (uuid.uuid4(), base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()))')"

# Org B needs its own AuthService pair: the credential store refuses one digest
# for two organizations. These stay in this shell and the private env file only.
ORG_B_AUTH_LIFECYCLE_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
ORG_B_AUTH_ISSUE_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"

# Provision org B through the product's bootstrap, in the journey's private bind
# directory. This is a data-writing one-shot that runs minutes after preflight,
# so revalidate the network and postgres identity immediately before it too.
journey_assert_network_identity "$NETWORK_NAME" "$JOURNEY_PROJECT"
# The overrides are non-secret. The memory token is delivered through
# a private 0600 env file, never an export or argv: the exported value would be
# dropped by `sudo -n` on the rootful path and a literal `-e` value would reach
# `ps`. The file is removed on this path and by finish on every failure path.
ORG_B_BOOTSTRAP_RC=0
SECRET_ENV_FILE="$TMP_DIR/org-b-bootstrap.env"
if ! journey_secret_env_file "$SECRET_ENV_FILE" \
  IBEX_V1_BOOTSTRAP_DIR "$JOURNEY_BOOTSTRAP_DIR" \
  IBEX_MEMORY_API_TOKEN "$ORG_B_MEMORY_TOKEN" \
  IBEX_AUTH_LIFECYCLE_TOKEN "$ORG_B_AUTH_LIFECYCLE_TOKEN" \
  IBEX_AUTH_ISSUE_TOKEN "$ORG_B_AUTH_ISSUE_TOKEN"; then
  fail "second-org-bootstrap" "cannot write the private env file for the second-org bootstrap"
fi
export IBEX_COMPOSE_EXTRA_ENV_FILE="$SECRET_ENV_FILE"
dev_tool v1 run --rm --no-deps \
    -e IBEX_BOOTSTRAP_ALLOW_SECOND_ORG=true \
    -e "IBEX_BOOTSTRAP_ORG_NAME=$ORG_B_NAME" \
    -e "IBEX_BOOTSTRAP_ORG_SLUG=$ORG_B_SLUG" \
    -e "IBEX_BOOTSTRAP_USER_EMAIL=$ORG_B_EMAIL" \
    -e "IBEX_BOOTSTRAP_USER_NAME=$ORG_B_USER_NAME" \
    -e "IBEX_BOOTSTRAP_AGENT_NAME=$ORG_B_AGENT_NAME" \
    -e "IBEX_BOOTSTRAP_AGENT_SLUG=$ORG_B_AGENT_SLUG" \
    -e "IBEX_BOOTSTRAP_PAT_NAME=$ORG_B_PAT_NAME" \
    -e "IBEX_BOOTSTRAP_PAT_FILE=/run/ibex/org-b.pat" \
    bootstrap >"$TMP_DIR/orgb-bootstrap.out" 2>&1 || ORG_B_BOOTSTRAP_RC=$?
journey_discard_secrets
cat "$TMP_DIR/orgb-bootstrap.out" >>"$LOG_FILE"
record_second_org_step "second-org-bootstrap" "$ORG_B_BOOTSTRAP_RC" "" "" ""
if (( ORG_B_BOOTSTRAP_RC != 0 )); then
  ORG_B_BOOTSTRAP_MSG="$(tail -n 20 "$TMP_DIR/orgb-bootstrap.out" 2>/dev/null || true)"
  fail "second-org-bootstrap" "the second-org bootstrap one-shot (IBEX_BOOTSTRAP_ALLOW_SECOND_ORG=true) exited ${ORG_B_BOOTSTRAP_RC}; the profile did not legally provision a second organization. Bootstrap reported: ${ORG_B_BOOTSTRAP_MSG:-<no output>}"
fi

# The one-shot exiting 0 is not proof it created an organization: the idempotent
# branch exits 0 too. Count the organizations again and stop with the bootstrap's
# own message if a second one is absent, instead of proceeding on an assumption.
v1_probe ORG_COUNT_AFTER_BOOTSTRAP second-org-count dev_tool v1 pg-exec \
  "SELECT count(*) FROM ibex_core.organizations WHERE deleted_at IS NULL"
if [[ ! "$ORG_COUNT_AFTER_BOOTSTRAP" =~ ^[0-9]+$ ]]; then
  block_probe "second-org-count" "the post-bootstrap organization count returned '${ORG_COUNT_AFTER_BOOTSTRAP}', not a non-negative integer"
fi
# Publish the count now. The pre-leg value (1) previously survived a later
# failure and was misread as "the second org was never created".
artifact_set ids.org_count "$ORG_COUNT_AFTER_BOOTSTRAP"
if (( ORG_COUNT_AFTER_BOOTSTRAP < 2 )); then
  ORG_B_BOOTSTRAP_MSG="$(tail -n 20 "$TMP_DIR/orgb-bootstrap.out" 2>/dev/null || true)"
  fail "second-org-bootstrap" "the second-org bootstrap one-shot exited 0 but the profile still has ${ORG_COUNT_AFTER_BOOTSTRAP} organization(s); the second organization was not created. Bootstrap reported: ${ORG_B_BOOTSTRAP_MSG:-<no output>}"
fi

# Resolve org B's ids by slug. This is id discovery for the harness, not the
# isolation proof; every isolation assertion below goes through the product.
v1_probe ORG_B_ORG_ID second-org-id dev_tool v1 pg-exec \
  "SELECT id FROM ibex_core.organizations WHERE slug = '${ORG_B_SLUG}' AND deleted_at IS NULL"
if [[ ! "$ORG_B_ORG_ID" =~ ^[0-9a-fA-F-]{36}$ ]]; then
  fail "second-org-id" "the second organization '${ORG_B_SLUG}' was not found after bootstrap (got '${ORG_B_ORG_ID}'); the profile did not legally provision it"
fi
if [[ "$ORG_B_ORG_ID" == "$ORG_ID" ]]; then
  fail "second-org-id" "the second organization resolved to the first org id ${ORG_ID}; the tenant boundary is not distinct"
fi
v1_probe ORG_B_AGENT_ID second-org-agent dev_tool v1 pg-exec \
  "SELECT id FROM ibex_core.agents WHERE org_id = '${ORG_B_ORG_ID}'::uuid AND slug = '${ORG_B_AGENT_SLUG}' AND deleted_at IS NULL"
if [[ ! "$ORG_B_AGENT_ID" =~ ^[0-9a-fA-F-]{36}$ ]]; then
  fail "second-org-agent" "the second organization's '${ORG_B_AGENT_SLUG}' agent was not found after bootstrap (got '${ORG_B_AGENT_ID}')"
fi

# The API selects credentials per org from IBEX_API_AUTH_CREDENTIALS. A
# non-empty map is exact-org-only, so include every served org: org A (the
# profile .env pair) and org B (its own pair). The map is a secret, so it
# travels in a private 0600 env file and the API is recreated with it.
ORG_A_AUTH_LIFECYCLE_TOKEN="$(env_val IBEX_AUTH_LIFECYCLE_TOKEN)"
ORG_A_AUTH_ISSUE_TOKEN="$(env_val IBEX_AUTH_ISSUE_TOKEN)"
if [[ -z "$ORG_A_AUTH_LIFECYCLE_TOKEN" || -z "$ORG_A_AUTH_ISSUE_TOKEN" ]]; then
  fail "second-org-api-credentials" "profile .env must set IBEX_AUTH_LIFECYCLE_TOKEN and IBEX_AUTH_ISSUE_TOKEN so the credential map includes org A"
fi
ORG_B_API_ENV_FILE="$TMP_DIR/org-b-api.env"
# printf is a shell builtin, so the tokens never appear in an exec'd argv.
ORG_B_AUTH_MAP="$(printf '[{"org_id":"%s","lifecycle_token":"%s","issue_token":"%s"},{"org_id":"%s","lifecycle_token":"%s","issue_token":"%s"}]' \
  "$ORG_ID" "$ORG_A_AUTH_LIFECYCLE_TOKEN" "$ORG_A_AUTH_ISSUE_TOKEN" \
  "$ORG_B_ORG_ID" "$ORG_B_AUTH_LIFECYCLE_TOKEN" "$ORG_B_AUTH_ISSUE_TOKEN")"
if ! journey_secret_env_file "$ORG_B_API_ENV_FILE" \
  IBEX_API_AUTH_CREDENTIALS "$ORG_B_AUTH_MAP"; then
  fail "second-org-api-credentials" "cannot write the private env file for the org A/org B API credentials"
fi
PREV_EXTRA_ENV_FILE="${IBEX_COMPOSE_EXTRA_ENV_FILE:-}"
export IBEX_COMPOSE_EXTRA_ENV_FILE="$ORG_B_API_ENV_FILE"
if ! run_v1 up -d --no-deps api; then
  unset IBEX_COMPOSE_EXTRA_ENV_FILE
  fail "second-org-api-credentials" "could not recreate api with the org B credential map"
fi
if [[ -n "$PREV_EXTRA_ENV_FILE" ]]; then
  export IBEX_COMPOSE_EXTRA_ENV_FILE="$PREV_EXTRA_ENV_FILE"
else
  unset IBEX_COMPOSE_EXTRA_ENV_FILE
fi
rm -f -- "$ORG_B_API_ENV_FILE" 2>/dev/null || true
wait_healthy api 120

# Read org B's one-time PAT from the private bind directory, in place. It is not
# copied, moved, or restored; the same file is read for the proof and then left
# for the operator's teardown policy.
ORG_B_PAT_RC=0
ORG_B_PAT="$(dev_tool v1 read-pat org-b.pat 2>>"$LOG_FILE")" || ORG_B_PAT_RC=$?
if (( ORG_B_PAT_RC != 0 )); then
  if (( ORG_B_PAT_RC == 3 )); then
    block_precondition "second-org-pat" "no readable second-org PAT at ${JOURNEY_BOOTSTRAP_DIR}/org-b.pat; the bootstrap writes it once for a new second org and does not rewrite an existing one. Use a fresh IBEX_JOURNEY_PROJECT or restore the file after verifying it is a live credential."
  fi
  block_probe "second-org-pat" "dev-tool v1 read-pat org-b.pat failed (exit ${ORG_B_PAT_RC}); the second-org PAT could not be read"
fi
[[ -n "$ORG_B_PAT" ]] || block_probe "second-org-pat" "dev-tool v1 read-pat org-b.pat exited 0 with empty output"
if [[ "$ORG_B_PAT" == *'"'* || "$ORG_B_PAT" == *'\'* || "$ORG_B_PAT" == *[[:space:]]* ]]; then
  block_precondition "second-org-pat" "second-org PAT contains a character this journey will not embed; refusing"
fi

# Org B writes a real memory through the memory service and keeps the id. A
# failed write is reported with status, error code, content type and body length
# only; the body itself may carry memory content and is never recorded.
ORG_B_PHRASE="c2b-org-b marker ${MARKER_WORD}-${MARKER_NUMBER}: the second org's spare key is in the green tin"
make_envelope "$ORG_B_PAT" "$TMP_DIR/orgb-write.env.json" write "$ORG_B_AGENT_ID" "$ORG_B_PHRASE"
ORG_B_WRITE_RC=0
mem_exec "$TMP_DIR/orgb-write.env.json" "$TMP_DIR/orgb-write.result.json" || ORG_B_WRITE_RC=$?
if (( ORG_B_WRITE_RC != 0 )); then
  fail "$STEP_SECOND_ORG_WRITE" "the in-container memory HTTP helper failed to run for org B (exit ${ORG_B_WRITE_RC}); see the journey log"
fi
if ! json_ok "$TMP_DIR/orgb-write.result.json"; then
  fail "$STEP_SECOND_ORG_WRITE" "the in-container memory HTTP helper printed no parseable result for org B (exit ${ORG_B_WRITE_RC}); see the journey log"
fi
ORG_B_WRITE_STATUS="$(json_get "$TMP_DIR/orgb-write.result.json" write.status)"
ORG_B_WRITE_CODE="$(json_get "$TMP_DIR/orgb-write.result.json" write.error_code)"
ORG_B_WRITE_CT="$(json_get "$TMP_DIR/orgb-write.result.json" write.content_type)"
ORG_B_WRITE_BYTES="$(json_get "$TMP_DIR/orgb-write.result.json" write.body_bytes)"
record_second_org_step "org-b-write" "$ORG_B_WRITE_STATUS" "$ORG_B_WRITE_CODE" "$ORG_B_WRITE_CT" "$ORG_B_WRITE_BYTES"
[[ "$ORG_B_WRITE_STATUS" == "201" ]] || fail "$STEP_SECOND_ORG_WRITE" "org B POST /v1/memories did not return 201: $(http_failure_detail "$ORG_B_WRITE_STATUS" "$ORG_B_WRITE_CT" "$ORG_B_WRITE_BYTES" "$ORG_B_WRITE_CODE")"
ORG_B_MEM_ID="$(json_get "$TMP_DIR/orgb-write.result.json" write.data.id)"
ORG_B_WRITE_ORG="$(json_get "$TMP_DIR/orgb-write.result.json" write.data.org_id)"
ORG_B_WRITE_AGENT="$(json_get "$TMP_DIR/orgb-write.result.json" write.data.agent_id)"
[[ -n "$ORG_B_MEM_ID" ]] || fail "$STEP_SECOND_ORG_WRITE" "org B 201 response carried no data.id: $(http_failure_detail "$ORG_B_WRITE_STATUS" "$ORG_B_WRITE_CT" "$ORG_B_WRITE_BYTES" "$ORG_B_WRITE_CODE")"
[[ -n "$ORG_B_WRITE_AGENT" ]] || fail "$STEP_SECOND_ORG_WRITE" "org B 201 response carried no data.agent_id: $(http_failure_detail "$ORG_B_WRITE_STATUS" "$ORG_B_WRITE_CT" "$ORG_B_WRITE_BYTES" "$ORG_B_WRITE_CODE")"
[[ "$ORG_B_WRITE_ORG" == "$ORG_B_ORG_ID" ]] || fail "$STEP_SECOND_ORG_WRITE" "org B write response org_id ${ORG_B_WRITE_ORG:-<none>} != ${ORG_B_ORG_ID}"
[[ "$ORG_B_WRITE_AGENT" == "$ORG_B_AGENT_ID" ]] || fail "$STEP_SECOND_ORG_WRITE" "org B write response agent_id ${ORG_B_WRITE_AGENT:-<none>} != ${ORG_B_AGENT_ID}"

# Org B logs into the BFF and reads its own memory. The login body carries the
# session's org id; the detail body carries the agent id (the metadata projection
# deliberately omits org_id). `Accept: application/json` keeps both on the JSON
# contract, and every response is checked for JSON before a field is read.
ORG_B_LOGIN_META="$(printf '{"pat":"%s"}' "$ORG_B_PAT" | curl --cacert "$CA_FILE" -sS \
  --connect-timeout 5 --max-time 30 \
  -o "$TMP_DIR/orgb-login.body" -c "$TMP_DIR/cookies-b" \
  -w '%{http_code}|%{content_type}|%{size_download}' \
  -H "$JSON_CONTENT_TYPE" -H 'Accept: application/json' --data-binary @- \
  "$BASE/api/operator/session/login" || true)"
chmod 0600 "$TMP_DIR/cookies-b"
parse_http_meta ORG_B_LOGIN "$ORG_B_LOGIN_META"
record_second_org_step "org-b-login" "$ORG_B_LOGIN_STATUS" "" "$ORG_B_LOGIN_CT" "$ORG_B_LOGIN_BYTES"
[[ "$ORG_B_LOGIN_STATUS" == "200" ]] || fail "second-org-login" "org B POST /api/operator/session/login did not return 200: $(http_failure_detail "$ORG_B_LOGIN_STATUS" "$ORG_B_LOGIN_CT" "$ORG_B_LOGIN_BYTES")"
json_ok "$TMP_DIR/orgb-login.body" || fail "second-org-login" "org B login response was not JSON: $(http_failure_detail "$ORG_B_LOGIN_STATUS" "$ORG_B_LOGIN_CT" "$ORG_B_LOGIN_BYTES")"
ORG_B_LOGIN_ORG="$(json_get "$TMP_DIR/orgb-login.body" org_id)"
[[ -n "$ORG_B_LOGIN_ORG" ]] || fail "second-org-login" "org B login body carried no org_id: $(http_failure_detail "$ORG_B_LOGIN_STATUS" "$ORG_B_LOGIN_CT" "$ORG_B_LOGIN_BYTES")"
[[ "$ORG_B_LOGIN_ORG" == "$ORG_B_ORG_ID" ]] || fail "second-org-login" "org B login body org_id ${ORG_B_LOGIN_ORG:-<none>} != ${ORG_B_ORG_ID}"

ORG_B_DETAIL_META="$(http_get_meta "$BASE/api/operator/memories/${ORG_B_MEM_ID}" "$TMP_DIR/cookies-b" "$TMP_DIR/orgb-detail.body")"
parse_http_meta ORG_B_DETAIL "$ORG_B_DETAIL_META"
record_second_org_step "org-b-own-read" "$ORG_B_DETAIL_STATUS" "" "$ORG_B_DETAIL_CT" "$ORG_B_DETAIL_BYTES"
[[ "$ORG_B_DETAIL_STATUS" == "200" ]] || fail "second-org-detail" "org B GET its own memory did not return 200: $(http_failure_detail "$ORG_B_DETAIL_STATUS" "$ORG_B_DETAIL_CT" "$ORG_B_DETAIL_BYTES")"
journey_memory_body_matches "$TMP_DIR/orgb-detail.body" "$ORG_B_MEM_ID" "$ORG_B_AGENT_ID" || fail "second-org-detail" "org B's own-memory response did not carry the intended id/agent: $(http_failure_detail "$ORG_B_DETAIL_STATUS" "$ORG_B_DETAIL_CT" "$ORG_B_DETAIL_BYTES")"
IFS='|' read -r ORG_B_OWN_ID_MATCH ORG_B_OWN_AGENT_MATCH <<<"$(journey_memory_match_flags "$TMP_DIR/orgb-detail.body" "$ORG_B_MEM_ID" "$ORG_B_AGENT_ID")" || true

# Org A logs in (its own session) and reads org B's real object: 404, and the
# JSON body carries no B identifier. This is the negative the random-UUID check
# could not prove.
ORG_A_LOGIN_META="$(printf '{"pat":"%s"}' "$PAT" | curl --cacert "$CA_FILE" -sS \
  --connect-timeout 5 --max-time 30 \
  -o "$TMP_DIR/orga-login.body" -c "$TMP_DIR/cookies-a" \
  -w '%{http_code}|%{content_type}|%{size_download}' \
  -H "$JSON_CONTENT_TYPE" -H 'Accept: application/json' --data-binary @- \
  "$BASE/api/operator/session/login" || true)"
chmod 0600 "$TMP_DIR/cookies-a"
parse_http_meta ORG_A_LOGIN "$ORG_A_LOGIN_META"
record_second_org_step "org-a-login" "$ORG_A_LOGIN_STATUS" "" "$ORG_A_LOGIN_CT" "$ORG_A_LOGIN_BYTES"
[[ "$ORG_A_LOGIN_STATUS" == "200" ]] || fail "second-org-a-login" "org A POST /api/operator/session/login did not return 200: $(http_failure_detail "$ORG_A_LOGIN_STATUS" "$ORG_A_LOGIN_CT" "$ORG_A_LOGIN_BYTES")"
json_ok "$TMP_DIR/orga-login.body" || fail "second-org-a-login" "org A login response was not JSON: $(http_failure_detail "$ORG_A_LOGIN_STATUS" "$ORG_A_LOGIN_CT" "$ORG_A_LOGIN_BYTES")"
ORG_A_LOGIN_ORG="$(json_get "$TMP_DIR/orga-login.body" org_id)"
[[ -n "$ORG_A_LOGIN_ORG" ]] || fail "second-org-a-login" "org A login body carried no org_id: $(http_failure_detail "$ORG_A_LOGIN_STATUS" "$ORG_A_LOGIN_CT" "$ORG_A_LOGIN_BYTES")"
[[ "$ORG_A_LOGIN_ORG" == "$ORG_ID" ]] || fail "second-org-a-login" "org A login body org_id ${ORG_A_LOGIN_ORG:-<none>} != ${ORG_ID}"

ORG_B_CROSS_META="$(http_get_meta "$BASE/api/operator/memories/${ORG_B_MEM_ID}" "$TMP_DIR/cookies-a" "$TMP_DIR/orgb-cross.body")"
parse_http_meta ORG_B_CROSS "$ORG_B_CROSS_META"
record_second_org_step "org-a-reads-org-b" "$ORG_B_CROSS_STATUS" "" "$ORG_B_CROSS_CT" "$ORG_B_CROSS_BYTES"
[[ "$ORG_B_CROSS_STATUS" == "404" ]] || fail "second-org-cross" "org A GET org B's memory did not return 404: $(http_failure_detail "$ORG_B_CROSS_STATUS" "$ORG_B_CROSS_CT" "$ORG_B_CROSS_BYTES")"
json_ok "$TMP_DIR/orgb-cross.body" || fail "second-org-cross" "org A's 404 response for org B's memory was not JSON: $(http_failure_detail "$ORG_B_CROSS_STATUS" "$ORG_B_CROSS_CT" "$ORG_B_CROSS_BYTES")"

# A leak scan must never run with an empty identifier: grep -F for the empty
# string matches every body and would manufacture a leak. Assert all three
# values are present first; a missing one is a distinct failure, not a scan.
org_b_identifiers=("$ORG_B_MEM_ID" "$ORG_B_ORG_ID" "$ORG_B_AGENT_ID")
org_b_identifier_names=(memory_id org_id agent_id)
for index in "${!org_b_identifiers[@]}"; do
  [[ -n "${org_b_identifiers[$index]}" ]] || fail "second-org-cross" "the leak scan was not run because org B's ${org_b_identifier_names[$index]} identifier is empty; an empty identifier matches every body"
done

# The 404 body is Nitro's JSON error envelope. Its `url` field echoes the request
# URL org A itself sent, so the memory id there is A's own input, not evidence the
# object exists - but only when that field matches the exact request path this
# caller sent. Scan every string for B's org and agent id, and every string
# except a verified top-level request-url echo for B's memory id. Nothing is
# relaxed: a B identifier in the payload still fails.
ORG_B_CROSS_REQUEST_PATH="/api/operator/memories/${ORG_B_MEM_ID}"
ORG_B_CROSS_SCAN="$(python3 - "$TMP_DIR/orgb-cross.body" "$ORG_B_MEM_ID" "$ORG_B_ORG_ID" "$ORG_B_AGENT_ID" "$ORG_B_CROSS_REQUEST_PATH" <<'PY'
import json
import os
import sys

path, memory_id, org_id, agent_id, expected_url = sys.argv[1:6]
with open(path, encoding="utf-8") as handle:
    doc = json.load(handle)

sys.path.insert(0, os.path.dirname(os.environ["JOURNEY_RULES"]))
from journey_rules import leak_scan
identifiers = {"memory_id": memory_id, "org_id": org_id, "agent_id": agent_id}
print(json.dumps(leak_scan(doc, identifiers, expected_url)))

PY
)"
artifact_set legs.second_org_cross_scan "$ORG_B_CROSS_SCAN"
ORG_B_CROSS_LEAK="$(python3 -c 'import json,sys; print("true" if json.loads(sys.argv[1]).get("leak") else "false")' "$ORG_B_CROSS_SCAN")"
ORG_B_CROSS_HITS="$(python3 -c 'import json,sys; print(",".join(json.loads(sys.argv[1]).get("hits") or []) or "<none>")' "$ORG_B_CROSS_SCAN")"
[[ "$ORG_B_CROSS_LEAK" == "false" ]] || fail "second-org-cross" "org A's 404 JSON body contains a B identifier outside the request-url echo (${ORG_B_CROSS_HITS}); the not-found response leaks existence: $(http_failure_detail "$ORG_B_CROSS_STATUS" "$ORG_B_CROSS_CT" "$ORG_B_CROSS_BYTES")"

# Positive controls: org A reads its own memory (200), and org B's object is
# still readable by B afterwards.
ORG_B_CONTROL_META="$(http_get_meta "$BASE/api/operator/memories/${MEM_ID}" "$TMP_DIR/cookies-a" "$TMP_DIR/orgb-control.body")"
parse_http_meta ORG_B_CONTROL "$ORG_B_CONTROL_META"
record_second_org_step "org-a-own-read" "$ORG_B_CONTROL_STATUS" "" "$ORG_B_CONTROL_CT" "$ORG_B_CONTROL_BYTES"
[[ "$ORG_B_CONTROL_STATUS" == "200" ]] || fail "second-org-control" "org A GET its own memory did not return 200: $(http_failure_detail "$ORG_B_CONTROL_STATUS" "$ORG_B_CONTROL_CT" "$ORG_B_CONTROL_BYTES")"
journey_memory_body_matches "$TMP_DIR/orgb-control.body" "$MEM_ID" "$AGENT_ID" || fail "second-org-control" "org A's own-memory response did not carry the intended id/agent: $(http_failure_detail "$ORG_B_CONTROL_STATUS" "$ORG_B_CONTROL_CT" "$ORG_B_CONTROL_BYTES")"

ORG_B_RECHECK_META="$(http_get_meta "$BASE/api/operator/memories/${ORG_B_MEM_ID}" "$TMP_DIR/cookies-b" "$TMP_DIR/orgb-recheck.body")"
parse_http_meta ORG_B_RECHECK "$ORG_B_RECHECK_META"
record_second_org_step "org-b-recheck" "$ORG_B_RECHECK_STATUS" "" "$ORG_B_RECHECK_CT" "$ORG_B_RECHECK_BYTES"
[[ "$ORG_B_RECHECK_STATUS" == "200" ]] || fail "second-org-recheck" "org B could no longer read its own memory after org A's 404: $(http_failure_detail "$ORG_B_RECHECK_STATUS" "$ORG_B_RECHECK_CT" "$ORG_B_RECHECK_BYTES")"
journey_memory_body_matches "$TMP_DIR/orgb-recheck.body" "$ORG_B_MEM_ID" "$ORG_B_AGENT_ID" || fail "second-org-recheck" "org B's re-read did not carry the intended id/agent: $(http_failure_detail "$ORG_B_RECHECK_STATUS" "$ORG_B_RECHECK_CT" "$ORG_B_RECHECK_BYTES")"

# Chat negatives through the edge: unauthenticated 401; org A's token naming
# org B's agent 403; the same request with org A's own agent 200.
chat_send "" "$AGENT_ID" chat-noauth 0
CHAT_NOAUTH_STATUS="$CHAT_STATUS"
record_second_org_step "chat-noauth" "$CHAT_NOAUTH_STATUS" "" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES"
[[ "$CHAT_NOAUTH_STATUS" == "401" ]] || fail "chat-noauth" "unauthenticated chat through the edge did not return 401: $(http_failure_detail "$CHAT_NOAUTH_STATUS" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES")"
json_ok "$TMP_DIR/chat-noauth.body" || fail "chat-noauth" "the unauthenticated chat response was not JSON: $(http_failure_detail "$CHAT_NOAUTH_STATUS" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES")"

chat_send "$PAT" "$ORG_B_AGENT_ID" chat-crossorg 0
CHAT_CROSS_STATUS="$CHAT_STATUS"
record_second_org_step "chat-crossorg" "$CHAT_CROSS_STATUS" "" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES"
[[ "$CHAT_CROSS_STATUS" == "403" ]] || fail "chat-crossorg" "org A's token naming org B's agent did not return 403: $(http_failure_detail "$CHAT_CROSS_STATUS" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES")"
json_ok "$TMP_DIR/chat-crossorg.body" || fail "chat-crossorg" "the cross-org chat response was not JSON: $(http_failure_detail "$CHAT_CROSS_STATUS" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES")"
CHAT_CROSS_CODE="$(json_get "$TMP_DIR/chat-crossorg.body" error.code)"
# The proxy's cross-org agent contract is AGENT_NOT_AUTHORIZED; ORG_MISMATCH is
# accepted too if the contract changes to name the org directly.
case "$CHAT_CROSS_CODE" in
  AGENT_NOT_AUTHORIZED|ORG_MISMATCH) ;;
  *) fail "chat-crossorg" "org A's token naming org B's agent returned 403 ${CHAT_CROSS_CODE:-<no-code>}; want AGENT_NOT_AUTHORIZED or ORG_MISMATCH" ;;
esac

chat_send "$PAT" "$AGENT_ID" chat-orgcontrol 0
CHAT_ORG_CONTROL_STATUS="$CHAT_STATUS"
record_second_org_step "chat-own-agent" "$CHAT_ORG_CONTROL_STATUS" "" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES"
[[ "$CHAT_ORG_CONTROL_STATUS" == "200" ]] || fail "chat-orgcontrol" "the same chat with org A's own agent did not return 200: $(http_failure_detail "$CHAT_ORG_CONTROL_STATUS" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES")"
chat_body_ok "$TMP_DIR/chat-orgcontrol.body" || fail "chat-orgcontrol" "the own-agent chat response was not one non-empty assistant message: $(http_failure_detail "$CHAT_ORG_CONTROL_STATUS" "$CHAT_CONTENT_TYPE" "$CHAT_BODY_BYTES")"

v1_probe ORG_COUNT_AFTER second-org-count dev_tool v1 pg-exec \
  "SELECT count(*) FROM ibex_core.organizations WHERE deleted_at IS NULL"
if [[ ! "$ORG_COUNT_AFTER" =~ ^[0-9]+$ ]]; then
  block_probe "second-org-count" "the post-leg organization count returned '${ORG_COUNT_AFTER}', not a non-negative integer"
fi
artifact_set ids.org_count_after_bootstrap "$ORG_COUNT_AFTER_BOOTSTRAP"
artifact_set ids.org_count "$ORG_COUNT_AFTER"

artifact_set legs.second_org "$(python3 -c '
import json, sys
print(json.dumps({
  "org_id": sys.argv[1],
  "agent_id": sys.argv[2],
  "org_count_after_bootstrap": int(sys.argv[18]),
  "login_status": int(sys.argv[3]),
  "login_org_id": sys.argv[4],
  "write_status": int(sys.argv[5]),
  "write_org_id": sys.argv[20],
  "write_agent_id": sys.argv[21],
  "write_error_code": sys.argv[22] or None,
  "write_content_type": sys.argv[23] or None,
  "write_body_bytes": int(sys.argv[24]) if sys.argv[24].isdigit() else None,
  "memory_id": sys.argv[6],
  "own_read_status": int(sys.argv[7]),
  "own_read_id_matches": sys.argv[25] == "true",
  "own_read_agent_matches": sys.argv[26] == "true",
  "a_login_status": int(sys.argv[8]),
  "a_login_org_id": sys.argv[9],
  "cross_read_status": int(sys.argv[10]),
  "cross_body_has_b_identifier": sys.argv[11] == "true",
  "cross_scan": json.loads(sys.argv[19]),
  "a_positive_control_status": int(sys.argv[12]),
  "b_recheck_status": int(sys.argv[13]),
  "noauth_chat_status": int(sys.argv[14]),
  "cross_org_chat_status": int(sys.argv[15]),
  "cross_org_chat_code": sys.argv[16],
  "own_agent_chat_status": int(sys.argv[17]),
}))' \
  "$ORG_B_ORG_ID" "$ORG_B_AGENT_ID" "$ORG_B_LOGIN_STATUS" "$ORG_B_LOGIN_ORG" \
  "$ORG_B_WRITE_STATUS" "$ORG_B_MEM_ID" "$ORG_B_DETAIL_STATUS" \
  "$ORG_A_LOGIN_STATUS" "$ORG_A_LOGIN_ORG" \
  "$ORG_B_CROSS_STATUS" "$ORG_B_CROSS_LEAK" "$ORG_B_CONTROL_STATUS" "$ORG_B_RECHECK_STATUS" \
  "$CHAT_NOAUTH_STATUS" "$CHAT_CROSS_STATUS" "$CHAT_CROSS_CODE" "$CHAT_ORG_CONTROL_STATUS" \
  "$ORG_COUNT_AFTER_BOOTSTRAP" "$ORG_B_CROSS_SCAN" \
  "$ORG_B_WRITE_ORG" "$ORG_B_WRITE_AGENT" "$ORG_B_WRITE_CODE" "$ORG_B_WRITE_CT" "$ORG_B_WRITE_BYTES" \
  "$ORG_B_OWN_ID_MATCH" "$ORG_B_OWN_AGENT_MATCH")"

artifact_set outcome '"pass"'
finished_at_now="$(now_utc)"
artifact_set finished_at "$(json_str "$finished_at_now")"
# The EXIT trap finalizes the artifact after teardown, so the teardown state is
# part of the same document; do not finalize here.

# Collect the PASS report; finish prints it once, only after teardown succeeded
# and the published record was re-read with outcome pass.
PASS_LINES=(
  "PASS: v1 B2 journey"
  "  memory: ${MEM_ID} (org ${WRITE_ORG}, agent ${WRITE_AGENT}, ${WRITE_TOKENS} tokens, duplicate=${IS_DUP})"
  "  search paraphrase: rank ${SEM_RANK} similarity ${SEM_SIM} (id match)"
  "  search exact content: rank ${EXACT_RANK} similarity ${EXACT_SIM}; org-mismatch ${NEG_ORG_STATUS} ${NEG_ORG_CODE}; own-org control ${CONTROL_STATUS} found"
  "  chat: request ${CHAT_SUCCESS_REQID}, fallback ${CHAT_SUCCESS_FALLBACK}, memories ${CHAT_SUCCESS_MEMORIES}, tokens ${CHAT_SUCCESS_TOKENS}, evidence run ${EV_RUN_ID} final_rank ${EV_FINAL_RANK}"
  "  console: login 200, detail 200 (id+agent match, tombstoned=false), no-cookie ${NO_COOKIE_STATUS}"
  "  second org: B own read ${ORG_B_DETAIL_STATUS} (org ${ORG_B_ORG_ID}), A reads B ${ORG_B_CROSS_STATUS} (body_has_b_identifier=${ORG_B_CROSS_LEAK}), A own ${ORG_B_CONTROL_STATUS}, B re-read ${ORG_B_RECHECK_STATUS}; chat unauth ${CHAT_NOAUTH_STATUS}, cross-org agent ${CHAT_CROSS_STATUS} ${CHAT_CROSS_CODE}, own agent ${CHAT_ORG_CONTROL_STATUS}"
  "  evidence: ${OUT_DIR}"
)
