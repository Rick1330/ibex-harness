#!/usr/bin/env bash
# Append the ADR-0097 §10 1.0 exclusion list to a GitHub Release body.
#
# The release body is written from the CHANGELOG by release-please; the
# exclusions are verbatim from ADR-0097 §10 and are appended once, marked by an
# HTML comment so reruns (tag push, release event, or dispatch repair) are
# idempotent.
#
# Usage:
#   append-release-exclusions.sh --tag vX.Y.Z [--repo owner/name]
#
# Environment:
#   GITHUB_REPOSITORY  owner/name when --repo is omitted
#   GH_TOKEN           token used by gh release view/edit
set -euo pipefail

usage() {
  cat <<'USAGE'
usage: append-release-exclusions.sh --tag <vX.Y.Z> [--repo <owner/name>]
USAGE
}

tag=""
repo=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tag=*) tag="${1#*=}" ;;
    --repo=*) repo="${1#*=}" ;;
    --tag|--repo)
      opt="$1"
      shift
      if [[ $# -eq 0 ]]; then
        usage >&2
        exit 2
      fi
      case "$opt" in
        --tag) tag="$1" ;;
        --repo) repo="$1" ;;
        *)
          printf '::error::append-release-exclusions: unhandled option: %s\n' "$opt" >&2
          exit 2
          ;;
      esac
      ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done

if [[ ! "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  printf '::error::append-release-exclusions: unsupported release tag: %s\n' "$tag" >&2
  exit 2
fi
if [[ -z "$repo" ]]; then
  repo="${GITHUB_REPOSITORY:-}"
fi
if [[ -z "$repo" ]]; then
  printf '::error::append-release-exclusions: --repo or GITHUB_REPOSITORY is required\n' >&2
  exit 2
fi
if [[ ! "$repo" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] ||
  [[ "$repo" == *".."* ]]; then
  printf '::error::append-release-exclusions: invalid repository: %s\n' "$repo" >&2
  exit 2
fi
if ! command -v gh >/dev/null 2>&1; then
  printf '::error::append-release-exclusions: gh is not available\n' >&2
  exit 2
fi
if [[ ! "$tag" =~ ^v1\. ]]; then
  printf 'skipping release %s: the 1.0 exclusions apply to v1 releases only\n' "$tag"
  exit 0
fi

tmp_dir="$(mktemp -d "${TMPDIR:-/tmp}/ibex-release-exclusions.XXXXXX")"
cleanup() {
  rm -rf "$tmp_dir"
}
trap cleanup EXIT

body_file="$tmp_dir/body.md"
notes_file="$tmp_dir/notes.md"
block_file="$tmp_dir/block.md"
marker="<!-- ibex-release-exclusions:v1 -->"

cat >"$block_file" <<'EOF'
<!-- ibex-release-exclusions:v1 -->
## 1.0 exclusions

Out of 1.0 scope, verbatim from ADR-0097 §10:

- Kubernetes, Helm and any HA topology; no rolling upgrade; a restart is an outage.
- Hosted or measured SLOs; no p99 claim, and no benchmark result is an SLO.
- Response-bound evidence acknowledgement. Evidence is acknowledged post-response, on the durable outbox commit.
- The run envelope as a runtime artifact: no persistence, replay, or approval consumption exists in the repository today, so 1.0 cannot claim it.
- `DecisionService`, MCP writes (MCP memory is read-only and default-off; MCP operator is not published).
- The platform-tier Console surfaces (ADR-0089). Only the `core` surfaces are in scope.
- ClickHouse and MinIO/S3 projections, the reranker, and the observability stack: optional, default off.
- Multi-user authentication. `PrincipalContext` is unsigned and confined to a loopback namespace, so per-user
  authentication and any non-loopback deployment are unsupported.
EOF

# True only when the exact exclusion block appears contiguously in the body.
block_is_present() {
  local body="$1" block="$2"
  awk '
    NR == FNR { block_lines[++n] = $0; next }
    { body_lines[++m] = $0 }
    END {
      if (n == 0 || m < n) exit 1
      for (i = 1; i <= m - n + 1; i++) {
        for (j = 1; j <= n; j++) {
          if (body_lines[i + j - 1] != block_lines[j]) break
          if (j == n) exit 0
        }
      }
      exit 1
    }
  ' "$block" "$body"
}

view_raw="$tmp_dir/view.raw"
if ! gh release view "$tag" --repo "$repo" --json body --jq '.body // ""' >"$view_raw" 2>"$tmp_dir/view.err"; then
  printf '::error::append-release-exclusions: could not read release %s: %s\n' \
    "$tag" "$(cat "$tmp_dir/view.err")" >&2
  exit 1
fi
# gh --jq appends one newline to the string output; remove only that byte so
# the original release body is preserved byte-for-byte.
if [[ -s "$view_raw" ]] && (( $(tail -c 1 "$view_raw" | wc -l) == 1 )); then
  truncate -s -1 "$view_raw"
fi
mv "$view_raw" "$body_file"

if grep -Fq -- "$marker" "$body_file"; then
  if block_is_present "$body_file" "$block_file"; then
    printf 'release %s already carries the 1.0 exclusions\n' "$tag"
    exit 0
  fi
  printf '::error::append-release-exclusions: release %s carries the exclusions marker without the complete 1.0 block; refusing to edit\n' \
    "$tag" >&2
  exit 1
fi

{
  if [[ -s "$body_file" && -n "$(tr -d '[:space:]' <"$body_file")" ]]; then
    cat "$body_file"
    if (( $(tail -c 1 "$body_file" | wc -l) == 0 )); then
      printf '\n'
    fi
    printf '\n'
  fi
  cat "$block_file"
} >"$notes_file"

if ! gh release edit "$tag" --repo "$repo" --notes-file "$notes_file" 2>"$tmp_dir/edit.err"; then
  printf '::error::append-release-exclusions: could not update release %s: %s\n' \
    "$tag" "$(cat "$tmp_dir/edit.err")" >&2
  exit 1
fi

printf 'appended 1.0 exclusions to release %s\n' "$tag"
