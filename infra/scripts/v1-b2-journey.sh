#!/usr/bin/env bash
# C2b/B2 integrated journey: write -> search -> chat -> console, with evidence.
#
# This script orchestrates and asserts; it does not implement product behaviour.
# It drives the v1-single-node profile through the pass-throughs that
# dev-tool.sh owns (`v1 image-plan`, `v1 engine`, `v1 exec`, `v1 run`, `v1 ids`,
# `v1 read-pat`) so the .env, Compose project name, runtime selection and
# bootstrap-directory guard stay in one place. `v1 exec` and `v1 run` pass
# arbitrary argv into the project's containers and are NOT read-only; the
# journey keeps them because the bootstrap needs `compose run -e`.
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
# The journey's bootstrap PAT lives under bootstrap/journeys/<project>/, so it
# never replaces the profile-wide bootstrap.pat that the operator's real
# installation owns; a PAT found at that path without a matching owner marker is
# refused rather than overwritten.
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
# The host this runs on is memory-tight, so the profile is started in six gated
# chunks and the run refuses to continue below the application-plane reserve
# (2048 MiB by default). TEI (the CPU embedding server) is the largest consumer:
# after it is healthy it is forced through one real embed request and its cgroup
# memory peak must stay under the documented-footprint cap (8,900 MiB). If it
# cannot fit, the run stops, writes outcome `blocked-memory` with the measured
# numbers, and exits non-zero. There is no degraded mode.
#
# Scope of this record: with the profile's default IBEX_LLM_MODE=mock, the run
# establishes transport and pipeline plumbing — edge TLS/routing, PAT auth and
# tenant scoping, memory write/search (including embedding retrieval), context
# assembly and evidence attribution, and the console BFF session/read — and the
# exercised negatives. It does NOT establish LLM model quality, answer quality,
# production readiness, capacity, latency SLOs, real-provider behavior/cost, or
# a genuinely foreign-memory cross-tenant result where only a random UUID was
# available. The mock provider returns a fixed body; do not read this record as
# a model or production claim. run.md and run.json carry the scope explicitly.
set -euo pipefail

# Every file this run creates is a credential or an artifact; keep the default
# mode private. The evidence directory and run.json are not secrets, but 0600 is
# a safe default and the cookie jar, curl config and PAT envelope all land here.
umask 077

# Narrow test hook: stop after chunk A (the bootstrap + PAT reconcile) so the
# ownership invariant can be proved without starting the application plane.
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
if [[ -n "$THROUGH" && "$THROUGH" != "chunk-A" ]]; then
  printf 'unsupported --through value: %s (only chunk-A is supported)\n' "$THROUGH" >&2
  exit 2
fi
if [[ -n "$RENDER_DIR" && -n "$THROUGH" ]]; then
  printf 'render does not accept --through\n' >&2
  exit 2
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEV_TOOL="$ROOT_DIR/infra/scripts/dev-tool.sh"
COMPOSE_FILE="$ROOT_DIR/infra/compose/v1-single-node/compose.yml"
V1_ENV="$ROOT_DIR/infra/compose/v1-single-node/.env"
CA_FILE="$ROOT_DIR/infra/compose/v1-single-node/secrets/ca.crt"
DOTENV="$ROOT_DIR/infra/scripts/lib/dotenv.py"

# Application-plane reserve floor. Derived from the measured application plane
# (~1.16 GiB with the full profile up) plus margin, not from a policy number:
# the reference 16 GB host has ample headroom above it. IBEX_JOURNEY_RESERVE_MB
# exists for constrained hosts and is recorded in the evidence as an override.
RESERVE_MB="${IBEX_JOURNEY_RESERVE_MB:-2048}"
RESERVE_KB=$((RESERVE_MB * 1024))
# TEI (bge-m3 CPU) is documented at roughly 8 GB RSS (ADR-0097 and the
# deployment doc). The cap is that documented footprint plus a small margin, so
# the gate tests whether the host can run the documented profile — not an
# arbitrary number below it. Override with IBEX_V1_JOURNEY_TEI_MAX_MB only when
# the documented footprint itself changes.
TEI_CAP_MIB="${IBEX_V1_JOURNEY_TEI_MAX_MB:-8900}"
TEI_CAP_BYTES=$((TEI_CAP_MIB * 1024 * 1024))
TEI_TIMEOUT="${IBEX_JOURNEY_TEI_TIMEOUT:-7200}"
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
# The journey's bootstrap PAT is project-scoped under the same host bind mount
# the compose file already uses. It never replaces the profile-wide
# bootstrap.pat that the operator's real installation owns.
BOOTSTRAP_ROOT="$ROOT_DIR/infra/compose/v1-single-node/bootstrap"
JOURNEY_BOOTSTRAP_REL="journeys/${JOURNEY_PROJECT}/bootstrap.pat"
JOURNEY_BOOTSTRAP_DIR="$BOOTSTRAP_ROOT/journeys/${JOURNEY_PROJECT}"
export IBEX_V1_BOOTSTRAP_PAT_REL="$JOURNEY_BOOTSTRAP_REL"

# Profile-PAT safety-net state. profile_pat_backup fills these; the exit path
# reconciles them even when the run fails before chunk A.
PROFILE_PAT=""
PROFILE_PAT_BACKUP=""
PROFILE_PAT_BACKUP_DIGEST=""
PROFILE_PAT_PRE_STATE=""
PROFILE_PAT_RECONCILED=0

# volume_exists NAME reports whether the selected engine has a named volume.
volume_exists() {
  "${ENGINE[@]}" volume ls --format '{{.Name}}' 2>/dev/null | grep -Fxq "$1"
}

# image_exists REF reports whether the selected engine has the image locally.
image_exists() {
  "${ENGINE[@]}" image inspect "$1" >/dev/null 2>&1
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

json_str() { python3 -c 'import json, sys; print(json.dumps(sys.argv[1]))' "$1"; }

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
  python3 - "$1" "$2" <<'PY'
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

# header_value FILE NAME -> last matching header value, case-insensitively.
header_value() {
  python3 - "$1" "$2" <<'PY'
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
  python3 - "$1" <<'PY'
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
  python3 - "$1" <<'PY'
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
LOG_FILE=""

artifact_set() {
  python3 - "$STATE_FILE" "$1" "$2" <<'PY'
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
  python3 - "$STATE_FILE" "$1" "$2" <<'PY'
import json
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
# committed artifact can be re-rendered without running the stack. Sections are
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
backup = doc.get("profile_pat_backup")
if backup:
    header.append(f"- profile PAT backup: taken={backup.get('taken')} digest={backup.get('digest')}")
reconcile = doc.get("profile_pat_reconcile")
if reconcile:
    header.append(
        f"- profile PAT reconcile: changed={reconcile.get('changed')} "
        f"restored={reconcile.get('restored')} removed={reconcile.get('removed')} "
        f"unchanged={reconcile.get('unchanged')} digest={reconcile.get('digest')}"
    )
if doc.get("stopped_after"):
    header.append(f"- stopped after: {doc.get('stopped_after')}")
if doc.get("scoped_pat_present") is not None:
    header.append(f"- project-scoped PAT present: {doc.get('scoped_pat_present')}")
posture = doc.get("posture", {})
header.append(
    f"- posture: {posture.get('environment')}, LLM `{posture.get('llm_mode')}` "
    f"(source: {posture.get('source')})"
)
reserve_line = f"- application-plane reserve: {doc.get('reserve_mb')} MiB"
if doc.get("reserve_mb_override") is not None:
    reserve_line += f" (override; default {doc.get('reserve_mb_default')} MiB; reason: {doc.get('reserve_override_reason')})"
header.append(reserve_line)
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

memory = ["## Memory timeline", "", "| chunk | MemAvailable (kB) | services RSS (bytes) |", "|---|---|---|"]
for chunk in doc.get("chunks", []):
    rss = chunk.get("services_rss_bytes", {})
    rss_text = ", ".join(f"{k}={v}" for k, v in sorted(rss.items())) or "n/a"
    memory.append(f"| {chunk.get('name')} | {chunk.get('mem_available_kb')} | {rss_text} |")
tei = doc.get("tei", {})
memory += [
    "",
    f"- TEI peak: {tei.get('peak_bytes')} bytes (cap {tei.get('cap_bytes')}), "
    f"embed status {tei.get('embed_status')}, reserve held: {tei.get('reserve_held')}",
]
reserve_block = doc.get("reserve_blocked")
if reserve_block:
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
legs_lines.append(row("console no-cookie / random", f"{console.get('negative_no_cookie_status')} / {console.get('negative_random_status')}"))
legs_lines.append(row("cross-tenant strength", console.get("cross_tenant_strength")))
legs_lines.append(row("console second org available", console.get("second_org_available")))
sections.append(block(*legs_lines))

provenance = ["## Provenance", ""]
provenance.append(f"- org_id / agent_id: `{doc.get('ids', {}).get('org_id')}` / `{doc.get('ids', {}).get('agent_id')}`")
provenance.append(f"- organizations in profile: {doc.get('ids', {}).get('org_count')}")
provenance.append(f"- marker digest (content not stored): `{doc.get('marker_digest')}`")
images = doc.get("images", {})
if images:
    provenance.append("- images:")
    for name, info in sorted(images.items()):
        provenance.append(f"  - `{name}`: `{info.get('id')}` ({info.get('digest')})")
sections.append(block(*provenance))

teardown = doc.get("teardown", {})
sections.append(block(
    "## Teardown", "",
    f"- performed: {teardown.get('performed')}",
    f"- preserved volumes: {teardown.get('preserved_volumes')}",
    f"- down clean: {teardown.get('down_clean')}",
))

text = "\n\n".join("\n".join(section) for section in sections if section) + "\n"
with open(sys.argv[2], "w", encoding="utf-8") as handle:
    handle.write(text)
PY
}

finalize_artifact() {
  if (( ARTIFACT_FINALIZED == 1 )); then
    return 0
  fi
  ARTIFACT_FINALIZED=1
  [[ -n "$OUT_DIR" ]] || return 0
  python3 - "$STATE_FILE" "$OUT_DIR/run.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)

doc.setdefault("schema", "ibex.c2b.b2-journey.v1")
doc.setdefault("outcome", "fail")
doc.setdefault("failing_step", None)

posture = doc.get("posture", {})
scope_llm = posture.get("llm_mode") or "unknown"
if scope_llm == "mock":
    scope_statement = (
        "With IBEX_LLM_MODE=mock, this run proves transport and pipeline "
        "plumbing, not model quality or production readiness. The mock provider "
        "returns a fixed body."
    )
    model_bullet = "LLM model quality or answer quality: the mock provider returns a fixed body"
else:
    scope_statement = (
        "This run does not establish model quality or production readiness, "
        "regardless of the configured provider."
    )
    model_bullet = "LLM model quality or answer quality"
doc["scope"] = {
    "llm_mode": scope_llm,
    "statement": scope_statement,
    "establishes": [
        "edge TLS termination and path routing",
        "PAT authentication and tenant scoping on the exercised routes",
        "memory write and search plumbing, including embedding retrieval and the semantic paraphrase",
        "chat transport through the proxy with context assembly, response headers and durable evidence attribution",
        "console BFF session login and operator memory read",
        "the exercised negative paths (401, 403 ORG_MISMATCH, 404, skip-memory)",
    ],
    "does_not_establish": [
        model_bullet,
        "production readiness, capacity, latency SLOs or HA/failover behaviour",
        "real-provider cost, rate limits or vendor behaviour",
        "cross-tenant isolation against a genuinely foreign memory where only a random UUID was available; the run records that strength",
    ],
}
with open(sys.argv[2], "w", encoding="utf-8") as handle:
    json.dump(doc, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY
  render_run_md "$OUT_DIR/run.json" "$OUT_DIR/run.md"
}

finish() {
  local rc=$? pat_rc=0
  set +e
  trap - EXIT
  # The PAT safety net runs on every termination, not only after a successful
  # bootstrap: a failure at build, `up`, `migrate` or `provision` must still
  # restore the operator's bytes and remove the backup. The explicit
  # post-bootstrap call sets PROFILE_PAT_RECONCILED, so this is a no-op then.
  if [[ -n "$STATE_FILE" && -f "$STATE_FILE" && "${PROFILE_PAT_RECONCILED:-0}" != 1 ]]; then
    profile_pat_reconcile || pat_rc=$?
  fi
  if [[ -n "$STATE_FILE" && -f "$STATE_FILE" ]]; then
    if [[ "${STARTED_BY_US:-0}" == 1 ]]; then
      artifact_set teardown.performed true
      if dev_tool v1 down >>"$LOG_FILE" 2>&1; then
        artifact_set teardown.down_clean true
      else
        artifact_set teardown.down_clean false
      fi
      artifact_set teardown.preserved_volumes true
    else
      artifact_set teardown.performed false
      artifact_set teardown.preserved_volumes true
    fi
    artifact_set finished_at "$(json_str "$(now_utc)")"
  fi
  if (( pat_rc != 0 )) && (( rc == 0 )); then
    rc=1
  fi
  finalize_artifact
  [[ -n "$TMP_DIR" ]] && rm -rf "$TMP_DIR"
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

# block_reserve is the application-plane reserve gate: TEI fits its documented
# footprint, but the remaining host memory cannot hold the rest of the stack
# without crossing the 3 GiB reserve. The outcome is blocked-precondition (the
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

# profile_pat_backup copies the profile-wide bootstrap.pat, byte-for-byte at
# mode 0600, to a private directory outside the bind mount. It runs before
# anything starts. The backup exists so the invariant does not depend on
# compose's `run -e` handling: if the bootstrap writes to the profile-wide path
# anyway, this run's PAT is moved and the operator's bytes are restored.
profile_pat_backup() {
  PROFILE_PAT="$BOOTSTRAP_ROOT/bootstrap.pat"
  PROFILE_PAT_BACKUP=""
  PROFILE_PAT_BACKUP_DIGEST=""
  PROFILE_PAT_PRE_STATE="absent"
  PROFILE_PAT_RECONCILED=0
  if [[ ! -f "$PROFILE_PAT" ]]; then
    artifact_set profile_pat_backup '{"taken": false, "pre_state": "absent"}'
    return 0
  fi
  PROFILE_PAT_PRE_STATE="present"
  local backup_root="${XDG_STATE_HOME:-$HOME/.local/state}/ibex/journey-pat-backup"
  mkdir -p "$backup_root"
  chmod 0700 "$backup_root"
  PROFILE_PAT_BACKUP="$(mktemp "$backup_root/$(compact_utc)-${JOURNEY_PROJECT}.XXXXXX")"
  install -m 0600 "$PROFILE_PAT" "$PROFILE_PAT_BACKUP"
  PROFILE_PAT_BACKUP_DIGEST="$(sha256sum "$PROFILE_PAT_BACKUP" | cut -d' ' -f1)"
  artifact_set profile_pat_backup "$(python3 -c '
import json, sys
print(json.dumps({"taken": True, "pre_state": "present", "digest": sys.argv[1]}))
' "$PROFILE_PAT_BACKUP_DIGEST")"
}

# profile_pat_reconcile enforces the ownership invariant after the bootstrap
# one-shot. If the profile-wide file changed, this run's PAT is moved to the
# project-scoped path and the operator's bytes are restored; if it did not
# exist before, the profile-wide path is left absent. The restore is verified
# byte-for-byte (digest) and the mode is 0600. Only digests are recorded.
profile_pat_reconcile() {
  if [[ "${PROFILE_PAT_RECONCILED:-0}" == 1 ]]; then
    return 0
  fi
  PROFILE_PAT_RECONCILED=1
  if [[ -z "${PROFILE_PAT_PRE_STATE:-}" ]]; then
    return 0
  fi
  local current_digest="" changed=false restored_digest
  [[ -f "$PROFILE_PAT" ]] && current_digest="$(sha256sum "$PROFILE_PAT" | cut -d' ' -f1)"
  if [[ "$PROFILE_PAT_PRE_STATE" == "present" ]]; then
    [[ "$current_digest" != "$PROFILE_PAT_BACKUP_DIGEST" ]] && changed=true
  else
    [[ -f "$PROFILE_PAT" ]] && changed=true
  fi
  if [[ "$changed" != true ]]; then
    artifact_set profile_pat_reconcile '{"changed": false, "restored": false, "unchanged": true}'
    [[ -n "$PROFILE_PAT_BACKUP" ]] && rm -f "$PROFILE_PAT_BACKUP"
    return 0
  fi
  # The bootstrap wrote its PAT over the profile-wide file: that is this run's
  # credential, so move it to the project-scoped path before restoring the
  # operator's bytes over the profile-wide path.
  mkdir -p "$JOURNEY_BOOTSTRAP_DIR"
  chmod 0700 "$JOURNEY_BOOTSTRAP_DIR"
  mv -f "$PROFILE_PAT" "$JOURNEY_BOOTSTRAP_DIR/bootstrap.pat"
  chmod 0600 "$JOURNEY_BOOTSTRAP_DIR/bootstrap.pat"
  if [[ "$PROFILE_PAT_PRE_STATE" == "present" ]]; then
    install -m 0600 "$PROFILE_PAT_BACKUP" "$PROFILE_PAT"
    restored_digest="$(sha256sum "$PROFILE_PAT" | cut -d' ' -f1)"
    if [[ "$restored_digest" != "$PROFILE_PAT_BACKUP_DIGEST" ]]; then
      artifact_set profile_pat_reconcile '{"changed": true, "restored": false, "error": "digest-mismatch"}'
      return 1
    fi
    artifact_set profile_pat_reconcile "$(python3 -c '
import json, sys
print(json.dumps({"changed": True, "restored": True, "digest": sys.argv[1]}))
' "$restored_digest")"
    rm -f "$PROFILE_PAT_BACKUP"
  else
    if [[ -e "$PROFILE_PAT" ]]; then
      artifact_set profile_pat_reconcile '{"changed": true, "removed": false, "error": "profile-pat-still-present"}'
      return 1
    fi
    artifact_set profile_pat_reconcile '{"changed": true, "removed": true}'
  fi
  return 0
}

# ---------------------------------------------------------------------------
# Compose helpers (all through dev-tool.sh)
# ---------------------------------------------------------------------------
run_v1() { dev_tool v1 "$@" >>"$LOG_FILE" 2>&1; }

service_ready() {
  local svc="$1"
  case "$svc" in
    postgres) dev_tool v1 exec postgres pg_isready -q >/dev/null 2>&1 ;;
    redis) [[ "$(dev_tool v1 exec redis redis-cli ping 2>/dev/null || true)" == *PONG* ]] ;;
    objectstore) dev_tool v1 exec objectstore mc ready local >/dev/null 2>&1 ;;
    tei) dev_tool v1 exec tei curl -fsS http://127.0.0.1:80/health >/dev/null 2>&1 ;;
    auth) dev_tool v1 exec auth wget -qO- http://127.0.0.1:8081/ready >/dev/null 2>&1 ;;
    embedder) dev_tool v1 exec embedder python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8004/ready', timeout=3)" >/dev/null 2>&1 ;;
    memory) dev_tool v1 exec memory python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8005/ready', timeout=3)" >/dev/null 2>&1 ;;
    api) dev_tool v1 exec api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/ready', timeout=3)" >/dev/null 2>&1 ;;
    worker) dev_tool v1 exec worker python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8007/ready', timeout=3)" >/dev/null 2>&1 ;;
    proxy) dev_tool v1 exec proxy wget -qO- http://127.0.0.1:8080/ready >/dev/null 2>&1 ;;
    console) dev_tool v1 exec console node -e "fetch('http://127.0.0.1:3000/ready').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" >/dev/null 2>&1 ;;
    edge) dev_tool v1 exec edge curl -fsS --cacert /run/secrets/ca.crt https://127.0.0.1:8443/_edge/health >/dev/null 2>&1 ;;
    context) dev_tool v1 exec context python -c "import grpc,sys; from grpc_health.v1 import health_pb2, health_pb2_grpc; c=grpc.insecure_channel('127.0.0.1:9092'); r=health_pb2_grpc.HealthStub(c).Check(health_pb2.HealthCheckRequest(), timeout=3); sys.exit(0 if r.status==health_pb2.HealthCheckResponse.SERVING else 1)" >/dev/null 2>&1 ;;
    *) return 1 ;;
  esac
}

wait_healthy() {
  local svc="$1" timeout="${2:-120}" start
  start=$SECONDS
  while :; do
    if service_ready "$svc"; then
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
snapshot_rss() {
  local ids out="{" first=1 svc pid rel bytes
  local -a id_arr=()
  ids="$(dev_tool v1 ps -q 2>/dev/null | tr '\n' ' ' || true)"
  [[ -n "${ids// /}" ]] || { printf '{}'; return 0; }
  read -r -a id_arr <<<"$ids"
  while IFS='|' read -r svc pid; do
    [[ -n "$svc" ]] || continue
    [[ "$pid" =~ ^[0-9]+$ ]] && (( pid > 0 )) || continue
    rel="$(awk -F: '$1=="0"{print $3}' "/proc/$pid/cgroup" 2>/dev/null || true)"
    [[ -n "$rel" ]] || continue
    bytes="$(cat "/sys/fs/cgroup${rel}/memory.current" 2>/dev/null || true)"
    [[ -n "$bytes" ]] || continue
    (( first )) && first=0 || out+=","
    out+=$(printf '"%s":%s' "$svc" "$bytes")
  done < <("${ENGINE[@]}" inspect --format '{{index .Config.Labels "com.docker.compose.service"}}|{{.State.Pid}}' "${id_arr[@]}" 2>/dev/null || true)
  printf '%s}' "$out"
}

record_images() {
  local json
  json="$("${ENGINE[@]}" images --format '{{.Repository}}:{{.Tag}}|{{.Digest}}|{{.ID}}' 2>/dev/null \
    | awk -F'|' '$1 ~ /ibex/ {print}' \
    | python3 -c '
import json, sys
out = {}
for line in sys.stdin:
    line = line.rstrip("\n")
    if not line:
        continue
    parts = line.split("|")
    if len(parts) != 3:
        continue
    out[parts[0]] = {"digest": parts[1], "id": parts[2]}
print(json.dumps(out))' )" || json='{}'
  artifact_set images "$json"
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

  artifact_set build "$(python3 -c '
import json, sys
mode, seconds = sys.argv[1], int(sys.argv[2])
names = sys.argv[3:]
print(json.dumps({"mode": mode, "services": len(names), "built": names, "seconds": seconds}))
' "$mode" "$elapsed" "${missing_names[@]}")"
}

record_chunk() {
  local name="$1" services="$2" gate="${3:-1}" avail rss
  avail="$(mem_available_kb)"
  rss="$(snapshot_rss)"
  artifact_append chunks "$(python3 -c '
import json, sys
print(json.dumps({
  "name": sys.argv[1],
  "services": [s for s in sys.argv[2].split(",") if s],
  "mem_available_kb": int(sys.argv[3]),
  "services_rss_bytes": json.loads(sys.argv[4]),
}))' "$name" "$services" "$avail" "$rss")"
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
    try:
        with urllib.request.urlopen(request, timeout=float(req.get("timeout", 120))) as resp:
            status = resp.getcode()
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw = exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 - network failure is reported, not raised
        out[req.get("name")] = {"name": req.get("name"), "status": 0, "error": type(exc).__name__}
        continue
    try:
        doc = json.loads(raw) if raw else None
    except ValueError:
        doc = None
    record = {"name": req.get("name"), "status": status, "error_code": error_code(doc)}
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
  local out="$1" mode="$2"; shift 2
  case "$mode" in
    write)
      # The PAT and the synthetic memory content travel on stdin, never argv.
      printf '%s\n' "$PAT" "$mode" "$1" "$2" | envelope_build >"$out" ;;
    search)
      printf '%s\n' "$PAT" "$mode" "$1" "$2" "$3" "$4" "$5" | envelope_build >"$out" ;;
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
chat_once() {
  local skip="$1" prefix="$2"
  CHAT_REQID="$(uuid4)"
  CHAT_IDEM="$(uuid4)"
  printf '{"model":"gpt-4o","messages":[{"role":"user","content":"%s"}]}' "$PHRASE" >"$TMP_DIR/chat.req.json"
  printf 'header = "Authorization: Bearer %s"\n' "$PAT" >"$TMP_DIR/curl.cfg"
  chmod 0600 "$TMP_DIR/curl.cfg"
  local -a args=(
    --cacert "$CA_FILE" -sS --connect-timeout 5 --max-time 90
    -o "$TMP_DIR/${prefix}.body" -D "$TMP_DIR/${prefix}.headers" -w '%{http_code}'
    --config "$TMP_DIR/curl.cfg"
    -H "X-IBEX-Agent-ID: $AGENT_ID"
    -H "X-Request-ID: $CHAT_REQID"
    -H "Idempotency-Key: $CHAT_IDEM"
    -H "Content-Type: application/json"
    --data-binary "@$TMP_DIR/chat.req.json"
  )
  [[ "$skip" == 1 ]] && args+=(-H "X-IBEX-Skip-Memory: true")
  CHAT_STATUS="$(curl "${args[@]}" "$BASE/v1/chat/completions" || true)"
  rm -f "$TMP_DIR/curl.cfg"
}

http_get() {
  local url="$1" cookie="$2" body="$3"
  local -a args=(--cacert "$CA_FILE" -sS --connect-timeout 5 --max-time 30 -o "$body" -w '%{http_code}')
  [[ -n "$cookie" ]] && args+=(-b "$cookie")
  curl "${args[@]}" "$url" || true
}

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
# `render <evidence-dir>` re-renders run.md from the recorded run.json and
# exits. It never starts the stack, creates an artifact, or writes run.json.
if [[ -n "${RENDER_DIR:-}" ]]; then
  if [[ ! -f "$RENDER_DIR/run.json" ]]; then
    printf 'render: missing %s/run.json\n' "$RENDER_DIR" >&2
    exit 2
  fi
  render_run_md "$RENDER_DIR/run.json" "$RENDER_DIR/run.md"
  printf 'rendered %s/run.md from %s/run.json\n' "$RENDER_DIR" "$RENDER_DIR"
  exit 0
fi

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/ibex-b2-journey.XXXXXX")"
STATE_FILE="$TMP_DIR/state.json"
LOG_FILE="$TMP_DIR/journey.log"
printf '{}' >"$STATE_FILE"
trap finish EXIT

SOURCE_COMMIT="$(git -C "$ROOT_DIR" rev-parse HEAD)"
SHORT_SHA="${SOURCE_COMMIT:0:12}"
OUT_DIR="$ROOT_DIR/engineering/evidence/c2b/$(compact_utc)-${SHORT_SHA}"
mkdir -p "$OUT_DIR"

DIRTY=0
DIRTY_DIGEST=""
if [[ -n "$(git -C "$ROOT_DIR" status --porcelain=v1 2>/dev/null)" ]]; then
  DIRTY=1
  DIRTY_DIGEST="$({ git -C "$ROOT_DIR" diff HEAD --binary
    git -C "$ROOT_DIR" status --porcelain=v1
    git -C "$ROOT_DIR" ls-files -o --exclude-standard -z | while IFS= read -r -d '' file; do
      printf '\0%s\0' "$file"
      cat "$ROOT_DIR/$file" 2>/dev/null || true
    done; } | sha256sum | cut -d' ' -f1)"
fi

artifact_set started_at "$(json_str "$(now_utc)")"
artifact_set source "$(python3 -c '
import json, sys
print(json.dumps({"commit": sys.argv[1], "dirty": sys.argv[2] == "1", "dirty_digest": sys.argv[3] or None}))
' "$SOURCE_COMMIT" "$DIRTY" "$DIRTY_DIGEST")"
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
' "$(mem_total_kb)" "$(mem_available_kb)" "$(swap_used_kb)" "$ROOT_DIR")"
artifact_set reserve_mb "$RESERVE_MB"
artifact_set reserve_mb_default 2048
if (( RESERVE_MB != 2048 )); then
  artifact_set reserve_mb_override "$RESERVE_MB"
  artifact_set reserve_override_reason "$(json_str "${IBEX_JOURNEY_RESERVE_REASON:-}")"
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
' "$COMPOSE_FILE" "$V1_ENV" "$(env_val IBEX_EDGE_PORT 443)" \
  "$JOURNEY_PROJECT" "$JOURNEY_PROJECT_DEFAULT" "$JOURNEY_PROJECT_EXPLICIT" "$ALLOW_EXISTING_VOLUME")"

if (( ${#ENGINE[@]} == 0 )); then
  block_precondition "engine" "cannot resolve the container engine from dev-tool (v1 engine); check IBEX_RUNTIME and IBEX_PODMAN_SUDO"
fi

# The compose file pins the network name (`ibex-v1-single-node-internal`), so a
# container from another project attached to that network can make `postgres`
# resolve to their database. Refuse before starting anything if any container
# not belonging to this journey's project is attached. The network name comes
# from the rendered config so the compose file stays the source of truth.
NETWORK_PLAN="$(dev_tool v1 network-plan 2>/dev/null || true)"
NETWORK_NAME="$(printf '%s\n' "$NETWORK_PLAN" | awk -F'\t' '$1 == "internal" {print $2; exit}')"
if [[ -z "$NETWORK_NAME" ]]; then
  fail "network" "cannot resolve the profile's internal network name from the compose config (v1 network-plan)"
fi
NETWORK_PRE_EXISTING=0
NETWORK_ATTACHED_PROJECTS=()
NETWORK_OTHER_PROJECTS=()
if "${ENGINE[@]}" network inspect "$NETWORK_NAME" >/dev/null 2>&1; then
  NETWORK_PRE_EXISTING=1
  NETWORK_ROWS="$("${ENGINE[@]}" ps --filter "network=$NETWORK_NAME" --format '{{.Names}}|{{.Label "com.docker.compose.project"}}' 2>/dev/null || true)"
  while IFS='|' read -r network_container network_project; do
    [[ -n "$network_container" ]] || continue
    network_project="${network_project:-<no-compose-project>}"
    NETWORK_ATTACHED_PROJECTS+=("$network_project")
    [[ "$network_project" == "$JOURNEY_PROJECT" ]] || NETWORK_OTHER_PROJECTS+=("$network_project")
  done <<<"$NETWORK_ROWS"
  if (( ${#NETWORK_ATTACHED_PROJECTS[@]} )); then
    mapfile -t NETWORK_ATTACHED_PROJECTS < <(printf '%s\n' "${NETWORK_ATTACHED_PROJECTS[@]}" | awk '!seen[$0]++')
  fi
  if (( ${#NETWORK_OTHER_PROJECTS[@]} )); then
    mapfile -t NETWORK_OTHER_PROJECTS < <(printf '%s\n' "${NETWORK_OTHER_PROJECTS[@]}" | awk '!seen[$0]++')
  fi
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
if volume_exists "$PG_VOLUME"; then
  if (( ALLOW_EXISTING_VOLUME == 1 )); then
    artifact_set existing_volume_override true
  elif (( JOURNEY_PROJECT_EXPLICIT == 0 )); then
    artifact_set existing_volume_reused true
    echo "project: reusing the journey's own default project '${JOURNEY_PROJECT}' volume ${PG_VOLUME}" >&2
  else
    block_precondition "existing-volume" "Compose project '${JOURNEY_PROJECT}' already has a Postgres volume (${PG_VOLUME}). Refusing to adopt or mutate an existing installation: its credentials may not match this .env, and teardown would stop a stack this run did not start. Use the isolated default (unset IBEX_JOURNEY_PROJECT -> '${JOURNEY_PROJECT_DEFAULT}'), choose a fresh IBEX_JOURNEY_PROJECT, or set IBEX_JOURNEY_ALLOW_EXISTING_VOLUME=1 to reuse this project knowingly."
  fi
fi

# Project-scoped bootstrap PAT. Create the directory and refuse a conflicting
# PAT now, before anything starts: the path is journeys/<project>/... so it
# cannot collide with the profile-wide bootstrap.pat the operator's real
# installation owns, and an unexplained file there is not overwritten.
mkdir -p "$JOURNEY_BOOTSTRAP_DIR"
chmod 0700 "$JOURNEY_BOOTSTRAP_DIR"
if [[ -f "$JOURNEY_BOOTSTRAP_DIR/bootstrap.pat" ]]; then
  if [[ ! -f "$JOURNEY_BOOTSTRAP_DIR/owner" || "$(cat "$JOURNEY_BOOTSTRAP_DIR/owner" 2>/dev/null)" != "$JOURNEY_PROJECT" ]]; then
    block_precondition "bootstrap-pat-owner" "refusing to write ${JOURNEY_BOOTSTRAP_DIR}/bootstrap.pat: it exists but is not owned by project '${JOURNEY_PROJECT}' (owner marker missing or different). Use a fresh IBEX_JOURNEY_PROJECT or remove the stale file after verifying it is not a live credential."
  fi
fi
printf '%s\n' "$JOURNEY_PROJECT" >"$JOURNEY_BOOTSTRAP_DIR/owner"
chmod 0600 "$JOURNEY_BOOTSTRAP_DIR/owner"

# Safety net: preserve the profile-wide PAT before anything starts. The
# bootstrap override is the primary mechanism; this guarantees the operator's
# file is restored even if compose ignores the override.
profile_pat_backup

EDGE_PORT="$(env_val IBEX_EDGE_PORT 443)"
EDGE_PORT="${IBEX_EDGE_PORT:-$EDGE_PORT}"
BASE="https://localhost:${EDGE_PORT}"
PG_USER="$(env_val POSTGRES_USER ibex)"
PG_DB="$(env_val POSTGRES_DB ibex)"

PRE_EXISTING=0
if [[ -n "$(dev_tool v1 ps -q 2>/dev/null || true)" ]]; then
  PRE_EXISTING=1
fi
artifact_set project "$(python3 -c 'import json,sys; print(json.dumps({"pre_existing": sys.argv[1]=="1"}))' "$PRE_EXISTING")"
artifact_set teardown "$(python3 -c 'import json,sys; print(json.dumps({"started_by_run": sys.argv[1] == "0", "performed": False, "preserved_volumes": True}))' "$PRE_EXISTING")"

if (( PRE_EXISTING == 0 )); then
  if (( EDGE_PORT < 1024 )) && (( EUID != 0 )); then
    block_precondition "preflight-port" "edge port ${EDGE_PORT} is privileged and this run is rootless; set IBEX_EDGE_PORT to a port >= 1024 (for example 8443) before make v1-secrets"
  fi
  if ! port_free "$EDGE_PORT"; then
    block_precondition "preflight-port" "edge port ${EDGE_PORT} is already bound by another process"
  fi
fi

record_images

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
  STARTED_BY_US=1

  # Chunk A: stateful dependencies and their one-shots.
  if ! run_v1 up -d postgres redis objectstore; then
    fail "chunk-A" "compose up failed for postgres/redis/objectstore"
  fi
  wait_healthy postgres 180
  wait_healthy redis 120
  wait_healthy objectstore 180
  # Test-only failure injection for the exit-path PAT restore proof. It fails
  # after the backup has been taken and the first services have started, before
  # the bootstrap can write a PAT.
  if [[ "${IBEX_JOURNEY_INJECT_CHUNK_A_FAILURE:-0}" == 1 ]]; then
    fail "chunk-A" "injected failure before migrate (IBEX_JOURNEY_INJECT_CHUNK_A_FAILURE=1)"
  fi
  if ! run_v1 run --rm migrate; then
    fail "chunk-A" "migrate one-shot failed"
  fi
  if ! run_v1 run --rm --no-deps provision; then
    fail "chunk-A" "provision one-shot failed"
  fi
  # Project-scoped PAT: the compose file's bootstrap service writes to
  # /run/ibex/bootstrap.pat; overriding the path keeps the journey's credential
  # under journeys/<project>/ and leaves the profile-wide bootstrap.pat alone.
  # The ownership check ran in preflight, before anything started.
  if ! run_v1 run --rm --no-deps -e "IBEX_BOOTSTRAP_PAT_FILE=/run/ibex/${JOURNEY_BOOTSTRAP_REL}" bootstrap; then
    fail "chunk-A" "bootstrap one-shot failed"
  fi
  profile_pat_reconcile || fail "pat-restore" "profile-wide bootstrap.pat was not restored byte-for-byte; the backup remains under the state directory"
  record_chunk "A" "postgres,redis,objectstore"

  if [[ "$THROUGH" == "chunk-A" ]]; then
    SCOPED_PAT_PRESENT=false
    [[ -f "$JOURNEY_BOOTSTRAP_DIR/bootstrap.pat" ]] && SCOPED_PAT_PRESENT=true
    artifact_set scoped_pat_present "$(python3 -c 'import json,sys; print("true" if sys.argv[1] == "true" else "false")' "$SCOPED_PAT_PRESENT")"
    artifact_set stopped_after "$(json_str "chunk-A")"
    artifact_set outcome '"stopped"'
    log "stopping after chunk-A (--through chunk-A)"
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

  TEI_EMBED_STATUS="$(dev_tool v1 exec tei curl -sS -o /dev/null -w '%{http_code}' \
    -X POST -H 'Content-Type: application/json' \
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

# The network guard proved no foreign container is attached before start; this
# assertion proves the hostname the memory client actually uses points at this
# journey's postgres. If `postgres` resolves to any other address, the client
# could read or write another project's database.
PG_CID="$(dev_tool v1 ps -q postgres 2>/dev/null | head -n1 || true)"
if [[ -z "$PG_CID" ]]; then
  fail "db-identity" "the journey's postgres container is not running; cannot prove the database hostname identity"
fi
PG_IP="$("${ENGINE[@]}" inspect --format '{{range $name, $net := .NetworkSettings.Networks}}{{if $net.IPAddress}}{{$name}}={{$net.IPAddress}}{{"\n"}}{{end}}{{end}}' "$PG_CID" 2>/dev/null \
  | awk -F= -v n="$NETWORK_NAME" -v k="internal" '$1 == n || $1 == k {print $2; exit}')"
if [[ -z "$PG_IP" ]]; then
  PG_IP="$("${ENGINE[@]}" inspect --format '{{range $name, $net := .NetworkSettings.Networks}}{{if $net.IPAddress}}{{$net.IPAddress}}{{"\n"}}{{end}}{{end}}' "$PG_CID" 2>/dev/null | head -n1)"
fi
if [[ -z "$PG_IP" ]]; then
  fail "db-identity" "cannot read the journey's postgres container address on network ${NETWORK_NAME}"
fi
CLIENT_RESOLVED="$(dev_tool v1 exec memory python -c 'import socket; print("\n".join(sorted({ai[4][0] for ai in socket.getaddrinfo("postgres", 5432, socket.AF_INET, socket.SOCK_STREAM)})))' 2>/dev/null || true)"
if [[ -z "$CLIENT_RESOLVED" ]]; then
  fail "db-identity" "the memory container could not resolve 'postgres'; the database hostname identity is unproven"
fi
BAD_IPS="$(printf '%s\n' "$CLIENT_RESOLVED" | sed '/^$/d' | grep -vxF "$PG_IP" || true)"
if [[ -n "$BAD_IPS" ]]; then
  fail "db-identity" "postgres resolves from the memory container to $(printf '%s' "$BAD_IPS" | tr '\n' ' '); the journey's postgres is ${PG_IP}. A mis-resolved hostname could reach another project's database."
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
PAT="$(dev_tool v1 read-pat 2>/dev/null)" || true
if [[ -z "${PAT:-}" ]]; then
  block_precondition "read-pat" "no readable bootstrap PAT at ${BOOTSTRAP_ROOT}/${JOURNEY_BOOTSTRAP_REL}; the one-time PAT is written by the first chunk-A bootstrap for project '${JOURNEY_PROJECT}'. If this project predates the project-scoped PAT path, use a fresh IBEX_JOURNEY_PROJECT (or restore the project-scoped PAT); the profile-wide bootstrap.pat is deliberately not read."
fi
# The PAT is written into a curl config and a JSON envelope. Refuse a value that
# would break either format rather than corrupt the request or the reason.
if [[ "$PAT" == *'"'* || "$PAT" == *'\'* || "$PAT" == *[[:space:]]* ]]; then
  block_precondition "read-pat" "bootstrap PAT contains a character this journey will not embed; refusing"
fi

IDS_JSON="$(dev_tool v1 ids 2>>"$LOG_FILE" || true)"
ORG_ID="$(printf '%s' "$IDS_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("org_id",""))' 2>/dev/null || true)"
AGENT_ID="$(printf '%s' "$IDS_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("agent_id",""))' 2>/dev/null || true)"
if [[ -z "$ORG_ID" || -z "$AGENT_ID" ]]; then
  fail "ids" "cannot resolve the bootstrap org/agent ids from the profile database"
fi
ORG_COUNT="$(dev_tool v1 exec postgres psql -U "$PG_USER" -d "$PG_DB" -Atc \
  "SELECT count(*) FROM ibex_core.organizations WHERE deleted_at IS NULL" 2>/dev/null || true)"
ORG_COUNT="${ORG_COUNT:-0}"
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
make_envelope "$TMP_DIR/write.env.json" write "$AGENT_ID" "$PHRASE"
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
make_envelope "$TMP_DIR/search.env.json" search "$AGENT_ID" "$PHRASE" "$PARAPHRASE" "$MEM_ID" "$RANDOM_ORG"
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
python3 -c 'import sys; s=float(sys.argv[1]); sys.exit(0 if 0.5 < s < 0.999 else 1)' "$SEM_SIM" \
  || search_fail "paraphrase similarity ${SEM_SIM:-<none>}, want 0.5 < similarity < 0.999 (an exact-match shortcut cannot satisfy this)"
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
  if [[ "$CHAT_FALLBACK" == "true" && "$attempt" -lt "$CHAT_MAX_ATTEMPTS" ]]; then
    log "chat attempt ${attempt} degraded context assembly (fallback true); retrying while the cold path warms"
    sleep "$((1 << (attempt - 1)))"
    continue
  fi
  fail "chat" "context headers not acceptable (fallback=${CHAT_FALLBACK:-<none>} memories=${CHAT_MEMORIES:-<none>} tokens=${CHAT_TOKENS:-<none>})"
done
(( CHAT_OK == 1 )) || fail "chat" "chat did not produce an injecting, non-degraded completion after ${CHAT_MAX_ATTEMPTS} attempts"

# Negative: skip-memory must omit the context headers.
chat_once 1 skip
SKIP_REQID="$CHAT_REQID"
SKIP_STATUS="$CHAT_STATUS"
[[ "$SKIP_STATUS" == "200" ]] || fail "chat-skip" "skip-memory chat returned ${SKIP_STATUS:-<none>}, want 200"
chat_body_ok "$TMP_DIR/skip.body" || fail "chat-skip" "skip-memory chat body is not one non-empty assistant message"
SKIP_HAS_HEADERS=false
for header in X-IBEX-Context-Fallback X-IBEX-Memories-Injected X-IBEX-Context-Tokens; do
  if [[ -n "$(header_value "$TMP_DIR/skip.headers" "$header")" ]]; then
    SKIP_HAS_HEADERS=true
  fi
done
[[ "$SKIP_HAS_HEADERS" == "false" ]] || fail "chat-skip" "skip-memory response still carried a context header"

# Headers alone are weak: an injection that omitted them would pass. The durable
# proof is the candidate table. The proxy writes one evidence_runs row per chat
# request (including skip-memory, as the persisted DB shows), so its presence is
# expected and is recorded; the assertion is that no evidence_score_candidates
# row exists for this request id.
SKIP_RUN_FOUND=false
SKIP_CANDIDATES=0
SKIP_RUN_COUNT=0
for (( second = 0; second < EVIDENCE_POLL_SECONDS; second++ )); do
  SKIP_COUNTS="$(dev_tool v1 exec postgres psql -U "$PG_USER" -d "$PG_DB" -At -F '|' -c \
    "SELECT (SELECT count(*) FROM ibex_core.evidence_runs WHERE org_id='${ORG_ID}'::uuid AND request_id='${SKIP_REQID}'), (SELECT count(*) FROM ibex_core.evidence_score_candidates WHERE org_id='${ORG_ID}'::uuid AND request_id='${SKIP_REQID}')" \
    2>/dev/null || true)"
  IFS='|' read -r SKIP_RUN_COUNT SKIP_CANDIDATES <<<"$SKIP_COUNTS"
  [[ "$SKIP_RUN_COUNT" =~ ^[0-9]+$ ]] || SKIP_RUN_COUNT=0
  [[ "$SKIP_CANDIDATES" =~ ^[0-9]+$ ]] || SKIP_CANDIDATES=0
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
  fail "chat-skip" "skip-memory request ${SKIP_REQID} produced ${SKIP_CANDIDATES} evidence_score_candidates row(s); headers were absent but assembly evidence was not"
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
  EVIDENCE_LINE="$(dev_tool v1 exec postgres psql -U "$PG_USER" -d "$PG_DB" -At -F '|' -c "$EVIDENCE_SQL" 2>/dev/null || true)"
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
  -H 'Content-Type: application/json' --data-binary @- \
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
RANDOM_MEMORY="$(uuid4)"
RANDOM_STATUS="$(http_get "$BASE/api/operator/memories/${RANDOM_MEMORY}" "$TMP_DIR/cookies" "$TMP_DIR/random.body")"
[[ "$RANDOM_STATUS" == "404" ]] || fail "console-random" "GET a random memory id returned ${RANDOM_STATUS:-<none>}, want 404"

# A second org would let this prove a genuinely foreign memory; no second PAT is
# bootstrapped by this profile, so the strengths differ and are labelled.
CROSS_TENANT_STRENGTH="weak-random-uuid"
if (( ORG_COUNT > 1 )); then
  CROSS_TENANT_STRENGTH="weak-random-uuid-second-org-present-no-pat"
fi
artifact_set legs.console "$(python3 -c '
import json, sys
print(json.dumps({
  "login_status": int(sys.argv[1]),
  "detail_status": int(sys.argv[2]),
  "detail_id_matches": True,
  "detail_agent_matches": True,
  "tombstoned": False,
  "negative_no_cookie_status": int(sys.argv[3]),
  "negative_random_status": int(sys.argv[4]),
  "second_org_available": int(sys.argv[6]) > 1,
  "cross_tenant_strength": sys.argv[5],
}))' "$LOGIN_STATUS" "$DETAIL_STATUS" "$NO_COOKIE_STATUS" "$RANDOM_STATUS" "$CROSS_TENANT_STRENGTH" "$ORG_COUNT")"

artifact_set outcome '"pass"'
finished_at_now="$(now_utc)"
artifact_set finished_at "$(json_str "$finished_at_now")"
# The EXIT trap finalizes the artifact after teardown, so the teardown state is
# part of the same document; do not finalize here.

printf 'PASS: v1 B2 journey\n'
printf '  memory: %s (org %s, agent %s, %s tokens, duplicate=%s)\n' "$MEM_ID" "$WRITE_ORG" "$WRITE_AGENT" "$WRITE_TOKENS" "$IS_DUP"
printf '  search paraphrase: rank %s similarity %s (id match)\n' "$SEM_RANK" "$SEM_SIM"
printf '  search exact content: rank %s similarity %s; org-mismatch %s %s; own-org control %s found\n' \
  "$EXACT_RANK" "$EXACT_SIM" "$NEG_ORG_STATUS" "$NEG_ORG_CODE" "$CONTROL_STATUS"
printf '  chat: request %s, fallback %s, memories %s, tokens %s, evidence run %s final_rank %s\n' \
  "$CHAT_SUCCESS_REQID" "$CHAT_SUCCESS_FALLBACK" "$CHAT_SUCCESS_MEMORIES" "$CHAT_SUCCESS_TOKENS" "$EV_RUN_ID" "$EV_FINAL_RANK"
printf '  console: login 200, detail 200 (id+agent match, tombstoned=false), no-cookie %s, random %s (%s)\n' \
  "$NO_COOKIE_STATUS" "$RANDOM_STATUS" "$CROSS_TENANT_STRENGTH"
printf '  evidence: %s\n' "$OUT_DIR"
