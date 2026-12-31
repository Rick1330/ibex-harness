#!/usr/bin/env bash
# Verify the per-image SPDX SBOM assets published alongside a release manifest.
#
# Usage:
#   verify-release-image-sboms.sh [--manifest release-manifest.json] [--sboms-dir sboms]
#
# For each service in `.images` of release-manifest.json this checks, offline
# and without any network or signing tooling, that:
#   - `<sboms-dir>/<service>.sbom.spdx.json` exists and parses as JSON;
#   - the document has SPDX top-level fields (`spdxVersion` starts `SPDX-`,
#     `SPDXID` is `SPDXRef-DOCUMENT`);
#   - exactly one document root package exists and its `versionInfo` equals the
#     digest the manifest publishes for that service;
#   - every project package (document root, module-path name, `ibex-*`,
#     `ibex_*`, `authclient`, `apierror_py`, `apierror-py`) states the expected
#     licence (`Apache-2.0 AND MIT` for `memory`, `Apache-2.0` otherwise) in
#     both `licenseDeclared` and `licenseConcluded`, with no `NOASSERTION`.
#
# These per-image SBOMs are digest-bound but unsigned. Signing them is decision
# D-A and is deliberately out of scope for this verifier: it does not invoke
# cosign and makes no signature claim. Every service is checked; the script
# exits 1 if any failed and prints one `ok` line per passing service.
set -euo pipefail

usage() {
  cat <<'USAGE'
usage: verify-release-image-sboms.sh [--manifest <release-manifest.json>] [--sboms-dir <dir>]
USAGE
}

manifest="release-manifest.json"
sboms_dir="sboms"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --manifest=*) manifest="${1#*=}" ;;
    --sboms-dir=*) sboms_dir="${1#*=}" ;;
    --manifest|--sboms-dir)
      opt="$1"
      shift
      if [[ $# -eq 0 ]]; then
        usage >&2
        exit 2
      fi
      case "$opt" in
        --manifest) manifest="$1" ;;
        --sboms-dir) sboms_dir="$1" ;;
        *)
          printf '::error::verify-release-image-sboms: unhandled option: %s\n' "$opt" >&2
          exit 2
          ;;
      esac
      ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done

if ! command -v jq >/dev/null 2>&1; then
  printf '::error::verify-release-image-sboms: jq is not available\n' >&2
  exit 2
fi
if [[ ! -r "$manifest" ]]; then
  printf '::error::verify-release-image-sboms: manifest is not readable: %s\n' "$manifest" >&2
  exit 1
fi
if ! jq -e '.images | type == "object" and length > 0' "$manifest" >/dev/null 2>&1; then
  printf '::error::verify-release-image-sboms: manifest has no images: %s\n' "$manifest" >&2
  exit 1
fi
if ! mapfile -t services < <(jq -r '.images | keys[]' "$manifest"); then
  printf '::error::verify-release-image-sboms: cannot read images from %s\n' "$manifest" >&2
  exit 1
fi
if (( ${#services[@]} == 0 )); then
  printf '::error::verify-release-image-sboms: manifest has no images: %s\n' "$manifest" >&2
  exit 1
fi

rc=0
for service in "${services[@]}"; do
  sbom="${sboms_dir}/${service}.sbom.spdx.json"
  digest="$(jq -r --arg s "$service" '.images[$s]' "$manifest")"
  if [[ ! "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    printf '::error::manifest digest for %s is not sha256:<64 lowercase hex>: %s\n' \
      "$service" "$digest" >&2
    rc=1
    continue
  fi
  if [[ ! -f "$sbom" ]]; then
    printf '::error::missing SBOM for %s (%s)\n' "$service" "$digest" >&2
    rc=1
    continue
  fi
  if ! jq -se 'length == 1 and (.[0] | type == "object")' "$sbom" >/dev/null 2>&1; then
    printf '::error::%s is not exactly one JSON object\n' "$sbom" >&2
    rc=1
    continue
  fi
  if ! jq -e '
    (.spdxVersion | type == "string" and startswith("SPDX-"))
    and .SPDXID == "SPDXRef-DOCUMENT"
  ' "$sbom" >/dev/null 2>&1; then
    printf '::error::%s is not an SPDX document (missing spdxVersion or SPDXID)\n' "$sbom" >&2
    rc=1
    continue
  fi
  if ! jq -e --arg d "$digest" \
    '[(.packages // [])[] | select((.SPDXID // "") | startswith("SPDXRef-DocumentRoot"))]
     | length == 1 and .[0].versionInfo == $d' \
    "$sbom" >/dev/null 2>&1; then
    printf '::error::%s does not describe %s@%s\n' "$sbom" "$service" "$digest" >&2
    rc=1
    continue
  fi

  case "$service" in
    memory) project_license="Apache-2.0 AND MIT" ;;
    *) project_license="Apache-2.0" ;;
  esac
  if ! jq -e --arg lic "$project_license" '
    def is_project:
      (.SPDXID | startswith("SPDXRef-DocumentRoot"))
      or (.name | startswith("github.com/Rick1330/ibex-harness"))
      or (.name | test("^(ibex[-_].*|authclient|apierror[-_]py)$"));
    ([.packages[] | select(.SPDXID | startswith("SPDXRef-DocumentRoot"))]) as $root
    | ($root | length) == 1
    and ([$root[] | .licenseDeclared == $lic and .licenseConcluded == $lic] | all)
    and ([.packages[]
          | select(is_project)
          | select(.licenseDeclared != $lic or .licenseConcluded != $lic)]
         | length == 0)
  ' "$sbom" >/dev/null 2>&1; then
    printf '::error::%s does not state %s for its project packages (or leaves NOASSERTION)\n' \
      "$sbom" "$project_license" >&2
    rc=1
    continue
  fi
  printf 'ok      %s %s (%s)\n' "$sbom" "$digest" "$project_license"
done

if [[ "$rc" -ne 0 ]]; then
  exit 1
fi
