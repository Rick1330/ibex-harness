#!/usr/bin/env bash
# Local proof runner for P1-10 reproducible service image builds.
#
# Builds each selected services/<service>/Dockerfile twice from scratch
# (--no-cache) with SOURCE_DATE_EPOCH set to the checked-out commit timestamp
# (or an explicit Unix timestamp) and timestamp rewriting enabled, then compares
# the image config ID and every layer diffID. Prints per-image digests and
# durations; exits nonzero on any mismatch or build failure.
#
# This is a proof runner, not a CI gate: cold builds need the registry/archive
# (apt, Go module proxy, uv/pnpm) and take minutes per image. Run it locally
# after Dockerfile or build-tool changes, for example:
#
#   bash infra/scripts/verify-image-reproducibility.sh auth embedder console
#   bash infra/scripts/verify-image-reproducibility.sh --epoch 1798686081 api
#
# Go services (auth, proxy, relay) copy packages/proto/gen into the build stage,
# so run `cd packages/proto && buf generate` first.
#
# Usage:
#   verify-image-reproducibility.sh [--epoch <unix|auto>] [--runtime <podman|docker>]
#                                   [--keep] [service ...]
#
#   --epoch <unix|auto>  SOURCE_DATE_EPOCH value. `auto` (default) uses
#                        `git log -1 --format=%ct HEAD`.
#   --runtime <name>     Force podman or docker. Default: podman if present,
#                        otherwise docker (buildx with rewrite-timestamp=true).
#   --keep               Keep the freshly built probe images instead of removing
#                        their probe tags after inspection.
#   service ...          Service names under services/. Default: all services.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
epoch_arg="auto"
runtime=""
keep=0
services=()

usage() {
  sed -n '2,31p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

die() {
  printf 'ERROR: %s\n' "$1" >&2
  exit 2
}

while (( $# > 0 )); do
  case "$1" in
    --epoch)
      (( $# >= 2 )) || die "--epoch requires a value"
      epoch_arg="$2"
      shift 2
      ;;
    --epoch=*)
      epoch_arg="${1#*=}"
      shift
      ;;
    --runtime)
      (( $# >= 2 )) || die "--runtime requires a value"
      runtime="$2"
      shift 2
      ;;
    --runtime=*)
      runtime="${1#*=}"
      shift
      ;;
    --keep)
      keep=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      while (( $# > 0 )); do
        services+=("$1")
        shift
      done
      ;;
    -*)
      die "unknown option: $1"
      ;;
    *)
      services+=("$1")
      shift
      ;;
  esac
done

if [[ "$epoch_arg" == "auto" ]]; then
  epoch="$(git -C "$ROOT" log -1 --format=%ct HEAD)"
else
  epoch="$epoch_arg"
fi
if [[ ! "$epoch" =~ ^[0-9]+$ ]]; then
  die "SOURCE_DATE_EPOCH must be numeric or 'auto', got: '${epoch}'"
fi

if [[ -z "$runtime" ]]; then
  if command -v podman >/dev/null 2>&1; then
    runtime="podman"
  elif command -v docker >/dev/null 2>&1; then
    runtime="docker"
  else
    die "neither podman nor docker is available"
  fi
fi
case "$runtime" in
  podman|docker) ;;
  *) die "unsupported runtime: ${runtime}" ;;
esac
command -v "$runtime" >/dev/null 2>&1 || die "${runtime} is not installed"

if (( ${#services[@]} == 0 )); then
  mapfile -t services < <(
    for dockerfile in "$ROOT"/services/*/Dockerfile; do
      [[ -f "$dockerfile" ]] || continue
      basename "$(dirname "$dockerfile")"
    done | sort
  )
fi
(( ${#services[@]} > 0 )) || die "no service Dockerfiles found under ${ROOT}/services"

for svc in "${services[@]}"; do
  [[ "$svc" =~ ^[a-z0-9-]+$ ]] || die "invalid service name: ${svc}"
  [[ -f "$ROOT/services/${svc}/Dockerfile" ]] || die "missing services/${svc}/Dockerfile"
done

tmpdir="$(mktemp -d)"
cleanup() { rm -rf "$tmpdir"; }
trap cleanup EXIT

build_image() {
  local svc="$1" tag="$2" log="$3" index="$4" tar=""
  if [[ "$runtime" == "podman" ]]; then
    podman build --no-cache \
      --source-date-epoch "$epoch" \
      --rewrite-timestamp \
      -t "$tag" \
      -f "$ROOT/services/${svc}/Dockerfile" \
      "$ROOT" >"$log" 2>&1
  else
    tar="${tmpdir}/${svc}-${index}.tar"
    rm -f "$tar"
    SOURCE_DATE_EPOCH="$epoch" docker buildx build --no-cache \
      --tag "$tag" \
      --file "$ROOT/services/${svc}/Dockerfile" \
      --output "type=docker,dest=${tar},rewrite-timestamp=true" \
      "$ROOT" >"$log" 2>&1
    docker load -i "$tar" >/dev/null
  fi
}

inspect_image_id() {
  local tag="$1"
  if [[ "$runtime" == "podman" ]]; then
    podman image inspect --format '{{.Id}}' "$tag"
  else
    docker image inspect --format '{{.Id}}' "$tag"
  fi
}

inspect_layers() {
  local tag="$1"
  if [[ "$runtime" == "podman" ]]; then
    podman image inspect --format '{{range .RootFS.Layers}}{{println .}}{{end}}' "$tag"
  else
    docker image inspect --format '{{range .RootFS.Layers}}{{println .}}{{end}}' "$tag"
  fi
}

remove_probe_tags() {
  local tag_a="$1" tag_b="$2"
  (( keep == 0 )) || return 0
  if [[ "$runtime" == "podman" ]]; then
    podman rmi -f "$tag_a" "$tag_b" >/dev/null 2>&1 || true
  else
    docker image rm -f "$tag_a" "$tag_b" >/dev/null 2>&1 || true
  fi
}

fail=0
echo "runtime=${runtime} SOURCE_DATE_EPOCH=${epoch} services=${services[*]}"

for svc in "${services[@]}"; do
  echo "=== ${svc} ==="
  tag_a="ibex-repro-probe-${svc}:a-${epoch}"
  tag_b="ibex-repro-probe-${svc}:b-${epoch}"
  log_a="${tmpdir}/${svc}-a.log"
  log_b="${tmpdir}/${svc}-b.log"

  start="$(date +%s)"
  if ! build_image "$svc" "$tag_a" "$log_a" a; then
    printf 'ERROR: build A failed for %s; last log lines:\n' "$svc" >&2
    tail -n 30 "$log_a" >&2 || true
    exit 1
  fi
  dur_a=$(( $(date +%s) - start ))

  start="$(date +%s)"
  if ! build_image "$svc" "$tag_b" "$log_b" b; then
    printf 'ERROR: build B failed for %s; last log lines:\n' "$svc" >&2
    tail -n 30 "$log_b" >&2 || true
    exit 1
  fi
  dur_b=$(( $(date +%s) - start ))

  id_a="$(inspect_image_id "$tag_a")"
  id_b="$(inspect_image_id "$tag_b")"
  layers_a="$(inspect_layers "$tag_a")"
  layers_b="$(inspect_layers "$tag_b")"
  count_a="$(printf '%s\n' "$layers_a" | sed '/^$/d' | wc -l | tr -d ' ')"
  count_b="$(printf '%s\n' "$layers_b" | sed '/^$/d' | wc -l | tr -d ' ')"

  echo "  A: config_id=${id_a} layers=${count_a} duration=${dur_a}s"
  echo "  B: config_id=${id_b} layers=${count_b} duration=${dur_b}s"

  if [[ "$id_a" == "$id_b" ]]; then
    echo "  image config ID: MATCH"
  else
    echo "  image config ID: MISMATCH"
    fail=1
  fi

  if [[ "$layers_a" == "$layers_b" ]]; then
    echo "  layer diffIDs: MATCH (${count_a} layers)"
  else
    echo "  layer diffIDs: MISMATCH (A=${count_a}, B=${count_b})"
    diff <(printf '%s\n' "$layers_a") <(printf '%s\n' "$layers_b") || true
  fi

  if [[ "$id_a" == "$id_b" && "$layers_a" == "$layers_b" ]]; then
    echo "  result: REPRODUCIBLE"
  else
    echo "  result: NOT REPRODUCIBLE"
    fail=1
  fi

  remove_probe_tags "$tag_a" "$tag_b"
done

if (( fail != 0 )); then
  printf 'RESULT: NON-REPRODUCIBLE for at least one image (SOURCE_DATE_EPOCH=%s)\n' "$epoch" >&2
  exit 1
fi
printf 'RESULT: REPRODUCIBLE for %d image(s) at SOURCE_DATE_EPOCH=%s\n' "${#services[@]}" "$epoch"
