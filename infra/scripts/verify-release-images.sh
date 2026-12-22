#!/usr/bin/env bash
# Assert that every versioned release image exists in the registry and carries
# a keyless Sigstore signature from the release publishing workflow.
#
# The reusable docker-publish workflow can finish green while every publish job
# is skipped, so its job status is not evidence that an image was published.
# This inspects the published artifact at the release tag instead, resolves the
# immutable digest, and verifies the keyless signature attached to that digest
# against the release-tag workflow identity. It fails naming every service that
# is absent or unverified.
#
# Usage:
#   verify-release-images.sh --tag vX.Y.Z --services auth,proxy,api \
#     [--registry ghcr.io]
#
# Environment:
#   GITHUB_REPOSITORY  owner/name of the repository (required)
#
# Exits 0 only when every service resolves to a sha256 digest at the tag and
# that digest verifies with cosign for:
#   identity https://github.com/<owner>/<repo>/.github/workflows/docker-publish.yml@refs/tags/<tag>
#   issuer   https://token.actions.githubusercontent.com
set -euo pipefail

usage() {
  cat <<'USAGE'
usage: verify-release-images.sh --tag <vX.Y.Z> --services <svc[,svc...]> [--registry <host>]
USAGE
}

tag=""
services_csv=""
registry="ghcr.io"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tag=*) tag="${1#*=}" ;;
    --services=*) services_csv="${1#*=}" ;;
    --registry=*) registry="${1#*=}" ;;
    --tag|--services|--registry)
      opt="$1"
      shift
      if [[ $# -eq 0 ]]; then
        usage >&2
        exit 2
      fi
      case "$opt" in
        --tag) tag="$1" ;;
        --services) services_csv="$1" ;;
        --registry) registry="$1" ;;
        # Unreachable while the arm above admits exactly these three options.
        # It fails closed so that adding an option in one place only cannot
        # silently drop its value and carry on with an empty tag or service set.
        *)
          printf '::error::verify-release-images: unhandled option: %s\n' "$opt" >&2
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
  printf '::error::verify-release-images: unsupported release tag: %s\n' "$tag" >&2
  exit 2
fi
if [[ -z "$services_csv" ]]; then
  printf '::error::verify-release-images: --services is required\n' >&2
  exit 2
fi
if [[ -z "${GITHUB_REPOSITORY:-}" ]]; then
  printf '::error::verify-release-images: GITHUB_REPOSITORY is not set\n' >&2
  exit 2
fi
if ! command -v docker >/dev/null 2>&1; then
  printf '::error::verify-release-images: docker is not available\n' >&2
  exit 2
fi
if ! command -v cosign >/dev/null 2>&1; then
  printf '::error::verify-release-images: cosign is not available\n' >&2
  exit 2
fi

repository_lc="${GITHUB_REPOSITORY,,}"
# In a reusable workflow, the Fulcio SAN is the called workflow's job_workflow_ref:
# docker-publish.yml at the caller's tag ref, not release-docker.yml.
certificate_identity="https://github.com/${GITHUB_REPOSITORY}/.github/workflows/docker-publish.yml@refs/tags/${tag}"
certificate_issuer="https://token.actions.githubusercontent.com"
IFS=',' read -r -a services <<<"$services_csv"
missing=()
unverified=()

for service in "${services[@]}"; do
  if [[ ! "$service" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
    printf '::error::verify-release-images: invalid service name: %s\n' "$service" >&2
    exit 2
  fi
  reference="${registry}/${repository_lc}/${service}:${tag}"
  digest=""
  if digest="$(docker buildx imagetools inspect "$reference" \
    --format '{{json .Manifest.Digest}}')"; then
    digest="${digest//\"/}"
    if [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]; then
      digest_reference="${registry}/${repository_lc}/${service}@${digest}"
      if verify_output="$(cosign verify "$digest_reference" \
        --certificate-identity "$certificate_identity" \
        --certificate-oidc-issuer "$certificate_issuer" 2>&1)"; then
        printf 'ok      %s %s signed\n' "$reference" "$digest"
        continue
      fi
      printf '::error::unverified release image: %s (%s) signature verification failed\n' \
        "$reference" "$digest"
      printf '%s\n' "$verify_output" | sed 's/^/    /' >&2
      unverified+=("$service")
      continue
    fi
  fi
  printf '::error::missing release image: %s\n' "$reference"
  missing+=("$service")
done

if (( ${#missing[@]} > 0 )); then
  printf '::error::%s published no image for: %s\n' "$tag" "${missing[*]}" >&2
fi
if (( ${#unverified[@]} > 0 )); then
  printf '::error::%s signature verification failed for: %s\n' "$tag" "${unverified[*]}" >&2
fi

if (( ${#missing[@]} > 0 || ${#unverified[@]} > 0 )); then
  exit 1
fi

printf 'verified %d release images at %s with keyless signatures\n' "${#services[@]}" "$tag"
