#!/usr/bin/env bash
# Assert that a release SBOM blob verifies against its Sigstore bundle and the
# GitHub Actions keyless identity of the workflow that signed it.
#
# Usage:
#   verify-release-sbom.sh --tag vX.Y.Z \
#     --file sbom.spdx.json --bundle sbom.spdx.json.sigstore \
#     [--ref refs/tags/vX.Y.Z]
#
# Environment:
#   GITHUB_REPOSITORY  owner/name of the repository (required)
#
# --ref is the ref of the signing workflow run. It defaults to the release tag
# (`refs/tags/<tag>`); the documented workflow_dispatch repair from main is the
# only other accepted identity (`refs/heads/main`).
#
# Exits 0 only when the bundle verifies with cosign for:
#   identity https://github.com/<owner>/<repo>/.github/workflows/release.yml@<ref>
#   issuer   https://token.actions.githubusercontent.com
set -euo pipefail

usage() {
  cat <<'USAGE'
usage: verify-release-sbom.sh --tag <vX.Y.Z> --file <sbom.json> --bundle <sbom.json.sigstore> [--ref <ref>]
USAGE
}

tag=""
file=""
bundle=""
ref=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tag=*) tag="${1#*=}" ;;
    --file=*) file="${1#*=}" ;;
    --bundle=*) bundle="${1#*=}" ;;
    --ref=*) ref="${1#*=}" ;;
    --tag|--file|--bundle|--ref)
      opt="$1"
      shift
      if [[ $# -eq 0 ]]; then
        usage >&2
        exit 2
      fi
      case "$opt" in
        --tag) tag="$1" ;;
        --file) file="$1" ;;
        --bundle) bundle="$1" ;;
        --ref) ref="$1" ;;
        *)
          printf '::error::verify-release-sbom: unhandled option: %s\n' "$opt" >&2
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
  printf '::error::verify-release-sbom: unsupported release tag: %s\n' "$tag" >&2
  exit 2
fi
if [[ -z "$file" || -z "$bundle" ]]; then
  printf '::error::verify-release-sbom: --file and --bundle are required\n' >&2
  exit 2
fi
if [[ -z "${GITHUB_REPOSITORY:-}" ]]; then
  printf '::error::verify-release-sbom: GITHUB_REPOSITORY is not set\n' >&2
  exit 2
fi

if [[ -z "$ref" ]]; then
  ref="refs/tags/${tag}"
fi
if [[ "$ref" != "refs/tags/${tag}" && "$ref" != "refs/heads/main" ]]; then
  printf '::error::verify-release-sbom: unsupported signing ref: %s\n' "$ref" >&2
  exit 2
fi
if [[ ! -r "$file" ]]; then
  printf '::error::missing SBOM asset: %s\n' "$file" >&2
  exit 1
fi
if [[ ! -r "$bundle" ]]; then
  printf '::error::missing SBOM signature bundle: %s\n' "$bundle" >&2
  exit 1
fi
if ! command -v cosign >/dev/null 2>&1; then
  printf '::error::verify-release-sbom: cosign is not available\n' >&2
  exit 2
fi

certificate_identity="https://github.com/${GITHUB_REPOSITORY}/.github/workflows/release.yml@${ref}"
certificate_issuer="https://token.actions.githubusercontent.com"
if verify_output="$(cosign verify-blob "$file" \
  --bundle "$bundle" \
  --certificate-identity "$certificate_identity" \
  --certificate-oidc-issuer "$certificate_issuer" 2>&1)"; then
  printf 'verified %s with keyless signature from %s\n' "$file" "$certificate_identity"
  exit 0
fi

printf '::error::unverified SBOM: %s signature verification failed\n' "$file" >&2
printf '%s\n' "$verify_output" | sed 's/^/    /' >&2
exit 1
