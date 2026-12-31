#!/usr/bin/env bash
# Bind every per-image SPDX SBOM to the digest that release-manifest.json
# publishes, and stamp the first-party package licences that Syft cannot infer.
#
# Usage:
#   bind-release-sboms.sh [--manifest release-manifest.json] [--sboms-dir sboms]
#
# For each service in `.images` of the manifest this requires
# `<sboms-dir>/<service>.sbom.spdx.json`, requires exactly one SPDX document
# root package whose `versionInfo` equals the manifest digest, stamps the
# project packages' `licenseDeclared` and `licenseConcluded` (Apache-2.0 AND MIT
# for `memory`, Apache-2.0 otherwise), and verifies the stamped result before
# replacing the asset. A service that fails is reported and checked alongside
# the others; the script exits 1 if any failed, leaving its original file
# unchanged.
#
# The resulting assets are digest-bound but unsigned; signing is decision D-A
# and out of scope here.
set -euo pipefail

usage() {
  cat <<'USAGE'
usage: bind-release-sboms.sh [--manifest <release-manifest.json>] [--sboms-dir <dir>]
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
          printf '::error::bind-release-sboms: unhandled option: %s\n' "$opt" >&2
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
  printf '::error::bind-release-sboms: jq is not available\n' >&2
  exit 2
fi
if [[ ! -r "$manifest" ]]; then
  printf '::error::bind-release-sboms: manifest is not readable: %s\n' "$manifest" >&2
  exit 1
fi
if ! jq -e '.images | type == "object" and length > 0' "$manifest" >/dev/null 2>&1; then
  printf '::error::bind-release-sboms: manifest has no images: %s\n' "$manifest" >&2
  exit 1
fi
if ! mapfile -t services < <(jq -r '.images | keys[]' "$manifest"); then
  printf '::error::bind-release-sboms: cannot read images from %s\n' "$manifest" >&2
  exit 1
fi
if (( ${#services[@]} == 0 )); then
  printf '::error::bind-release-sboms: manifest has no images: %s\n' "$manifest" >&2
  exit 1
fi

rc=0
for service in "${services[@]}"; do
  sbom="${sboms_dir}/${service}.sbom.spdx.json"
  digest="$(jq -r --arg s "$service" '.images[$s]' "$manifest")"
  if [[ ! -f "$sbom" ]]; then
    printf '::error::missing SBOM for %s (%s)\n' "$service" "$digest" >&2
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

  # The image SBOMs name the project package and the first-party distributions,
  # but Syft cannot infer a licence for either, so every one of them ships as
  # NOASSERTION -- the field a consumer reads to learn the terms. The Go images
  # name their root package after the module or the registry reference, so the
  # matcher covers the document root and the module path as well as the
  # workspace wheels; matching only on `ibex-*` names silently skipped auth,
  # proxy and relay and then failed the assertion on those images.
  case "$service" in
    # services/memory ships contributor-authored code retained under MIT.
    memory) project_license="Apache-2.0 AND MIT" ;;
    *) project_license="Apache-2.0" ;;
  esac

  tmp="${sbom}.tmp.$$"
  if ! jq --arg lic "$project_license" '
    def is_project:
      (.SPDXID | startswith("SPDXRef-DocumentRoot"))
      or (.name | startswith("github.com/Rick1330/ibex-harness"))
      or (.name | test("^(ibex[-_].*|authclient|apierror[-_]py)$"));
    ((.packages // [])[] | select(is_project) | .licenseDeclared) = $lic
    | ((.packages // [])[] | select(is_project) | .licenseConcluded) = $lic
  ' "$sbom" >"$tmp" 2>/dev/null; then
    printf '::error::cannot stamp %s\n' "$sbom" >&2
    rm -f "$tmp"
    rc=1
    continue
  fi

  if ! jq -e --arg lic "$project_license" '
    ([.packages[] | select(.SPDXID | startswith("SPDXRef-DocumentRoot"))]) as $root
    | ($root | length) > 0
    and ([$root[] | .licenseConcluded == $lic] | all)
    and ([.packages[]
          | select((.name | startswith("github.com/Rick1330/ibex-harness"))
                   or (.name | test("^(ibex[-_].*|authclient|apierror[-_]py)$")))
          | select(.licenseConcluded == "NOASSERTION")]
         | length == 0)
  ' "$tmp" >/dev/null 2>&1; then
    printf '::error::%s does not state %s for its project packages\n' "$sbom" "$project_license" >&2
    rm -f "$tmp"
    rc=1
    continue
  fi

  if ! mv "$tmp" "$sbom"; then
    printf '::error::cannot replace %s\n' "$sbom" >&2
    rm -f "$tmp"
    rc=1
    continue
  fi
  printf 'ok      %s %s (%s)\n' "$sbom" "$digest" "$project_license"
done

if [[ "$rc" -ne 0 ]]; then
  exit 1
fi
