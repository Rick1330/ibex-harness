#!/usr/bin/env bash
# Static guard for P1-10: service image builds must be reproducible.
#
# Checks repository files only (no Docker/Podman invocation):
#   1. Every services/*/Dockerfile removes the wall-clock apt/dpkg logs, the apt
#      EIPP log (eipp.log.xz) and the ldconfig aux-cache in the runtime apt RUN
#      layer.
#   2. Every docker/setup-buildx-action step in docker-publish.yml and
#      image-security-refresh.yml pins the Buildx version and BuildKit image.
#   3. Every build-push-action step sets rewrite-timestamp=true, provenance:
#      false and sbom: false, and its job resolves SOURCE_DATE_EPOCH from the
#      checked-out commit before the build step (after checkout).
#   4. docker-publish.yml build-* jobs keep type=docker outputs; push-* jobs
#      use type=image,push=true (no bare `push: true`).
#   5. image-security-refresh.yml includes auth/proxy/relay in the refresh
#      matrix and ships the refresh-postgres scan job (no cache scopes).
#
# Usage: check-image-build-reproducibility.sh [REPO_ROOT]
# Exit 0 when all checks pass, 1 otherwise.
set -euo pipefail

ROOT="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
DOCKER_WORKFLOW="$ROOT/.github/workflows/docker-publish.yml"
REFRESH_WORKFLOW="$ROOT/.github/workflows/image-security-refresh.yml"

BUILDX_VERSION="v0.35.0"
BUILDKIT_IMAGE="moby/buildkit:buildx-stable-1@sha256:806a47f64ca083ba5729962932a9a5221cce2caf09948e20e671161835091f0c"
CLEANUP_CMD="rm -f /var/log/apt/history.log /var/log/apt/term.log /var/log/apt/eipp.log.xz /var/log/dpkg.log /var/log/alternatives.log /var/cache/ldconfig/aux-cache"

fail=0
bad() {
  printf 'FAIL: %s\n' "$1" >&2
  fail=1
}
pass() {
  printf 'PASS: %s\n' "$1"
}

# Full-line YAML/shell comments are dropped before asserting so a commented
# value cannot satisfy a guard.
active_lines() {
  awk '!/^[[:space:]]*#/ && NF { print }'
}

job_names() {
  awk '
    /^jobs:/ { injobs = 1; next }
    injobs && /^[^[:space:]]/ { injobs = 0 }
    injobs && /^  [a-z0-9_-]+:$/ {
      line = $0
      sub(/^  /, "", line)
      sub(/:$/, "", line)
      print line
    }
  ' "$1"
}

job_block() {
  local file="$1" job="$2"
  awk -v key="  ${job}:" '
    $0 == key { found = 1; next }
    found && /^  [a-z0-9_-]+:$/ { exit }
    found { print }
  ' "$file"
}

# Emit one line per step block that contains the literal pattern $2: the step's
# active (non-comment) lines joined by spaces. A step starts at `      - `.
step_blocks_for() {
  local file="$1" pat="$2"
  awk -v pat="$pat" '
    function emit() {
      if (inblock) {
        gsub(/\n/, "|", buf)
        sub(/\|$/, "", buf)
        print buf
      }
      inblock = 0
      buf = ""
    }
    function append(line) {
      if (line !~ /^[[:space:]]*#/) { buf = buf line "\n" }
    }
    /^jobs:/ { injobs = 1; next }
    injobs && /^[^[:space:]]/ { emit(); injobs = 0; next }
    !injobs { next }
    /^  [a-z0-9_-]+:$/ { emit(); next }
    /^      - / {
      emit()
      if (index($0, pat) > 0) {
        inblock = 1
        append($0)
      }
      next
    }
    inblock { append($0); next }
    index($0, pat) > 0 {
      inblock = 1
      append($0)
    }
    END { emit() }
  ' "$file"
}

# Print the RUN instruction text (continuations joined, full-line comments skipped)
# that runs apt-get in the final `AS runtime` stage of a Dockerfile.
runtime_apt_run() {
  local dockerfile="$1"
  awk '
    /^FROM / {
      if (in_runtime) { exit }
      in_runtime = ($0 ~ / AS runtime[[:space:]]*$/)
      next
    }
    in_runtime && /^RUN / {
      line = $0
      while (line ~ /\\[[:space:]]*$/) {
        sub(/\\[[:space:]]*$/, "", line)
        while ((getline nextline) > 0) {
          if (nextline ~ /^[[:space:]]*#/) { continue }
          break
        }
        line = line " " nextline
      }
      if (line ~ /apt-get/) { print line; exit }
    }
  ' "$dockerfile"
}

# True when the joined step block has one active line equal to the exact wanted
# value (trimmed). Inline comments make the value fail rather than satisfy it.
block_has_line() {
  local block="$1" want="$2"
  awk -F'|' -v want="$want" '
    { for (i = 1; i <= NF; i++) {
        line = $i
        sub(/^[[:space:]]+/, "", line)
        sub(/[[:space:]]+$/, "", line)
        if (line == want) ok = 1
      } }
    END { exit ok ? 0 : 1 }
  ' <<<"$block"
}

# True when the joined step block has an active line matching the regex.
block_has_pattern() {
  local block="$1" pattern="$2"
  awk -F'|' -v pattern="$pattern" '
    { for (i = 1; i <= NF; i++) {
        line = $i
        sub(/^[[:space:]]+/, "", line)
        sub(/[[:space:]]+$/, "", line)
        if (line ~ pattern) ok = 1
      } }
    END { exit ok ? 0 : 1 }
  ' <<<"$block"
}

check_dockerfiles() {
  local dockerfile rel run joined
  local -a dockerfiles=()
  shopt -s nullglob
  dockerfiles=("$ROOT"/services/*/Dockerfile)
  shopt -u nullglob
  if (( ${#dockerfiles[@]} < 11 )); then
    bad "expected at least 11 services/*/Dockerfile files, found ${#dockerfiles[@]}"
    return
  fi
  for dockerfile in "${dockerfiles[@]}"; do
    rel="${dockerfile#"$ROOT"/}"
    if [[ ! -f "$dockerfile" ]]; then
      bad "${rel}: missing"
      continue
    fi
    run="$(runtime_apt_run "$dockerfile")"
    if [[ -z "$run" ]]; then
      bad "${rel}: no apt-get RUN found in the runtime stage"
      continue
    fi
    joined="$(printf '%s' "$run" | sed 's/\\//g' | tr -s '[:space:]' ' ')"
    if [[ "$joined" != *"$CLEANUP_CMD"* ]]; then
      bad "${rel}: runtime apt RUN must clean apt/dpkg logs, the apt EIPP log and ldconfig aux-cache with '${CLEANUP_CMD}'"
    fi
  done
  if (( ${#dockerfiles[@]} >= 11 )); then
    pass "all ${#dockerfiles[@]} service Dockerfiles clean apt/dpkg logs, the apt EIPP log and ldconfig aux-cache in the runtime apt RUN"
  fi
}

check_buildx_pins() {
  local file="$1" rel="$2" block count=0
  while IFS= read -r block; do
    [[ -n "$block" ]] || continue
    count=$((count + 1))
    if ! block_has_line "$block" "version: ${BUILDX_VERSION}"; then
      bad "${rel}: setup-buildx-action step #${count} is not pinned to version ${BUILDX_VERSION}"
    fi
    if ! block_has_line "$block" "driver-opts: image=${BUILDKIT_IMAGE}"; then
      bad "${rel}: setup-buildx-action step #${count} is not pinned to image ${BUILDKIT_IMAGE}"
    fi
  done < <(step_blocks_for "$file" 'uses: docker/setup-buildx-action@')
  if (( count == 0 )); then
    bad "${rel}: no setup-buildx-action steps found"
  else
    pass "${rel}: ${count} setup-buildx-action step(s) pin version ${BUILDX_VERSION} and the BuildKit image digest"
  fi
}

check_build_push_steps() {
  local file="$1" rel="$2" block count=0
  while IFS= read -r block; do
    [[ -n "$block" ]] || continue
    count=$((count + 1))
    if ! block_has_pattern "$block" '^outputs:.*rewrite-timestamp=true$'; then
      bad "${rel}: build-push-action step #${count} is missing rewrite-timestamp=true"
    fi
    if ! block_has_line "$block" "provenance: false"; then
      bad "${rel}: build-push-action step #${count} is missing provenance: false"
    fi
    if ! block_has_line "$block" "sbom: false"; then
      bad "${rel}: build-push-action step #${count} is missing sbom: false"
    fi
  done < <(step_blocks_for "$file" 'uses: docker/build-push-action@')
  if (( count == 0 )); then
    bad "${rel}: no build-push-action steps found"
  else
    pass "${rel}: ${count} build-push-action step(s) set rewrite-timestamp=true, provenance: false and sbom: false"
  fi
}

check_epoch_step_order() {
  local file="$1" rel="$2" job="$3" block order
  block="$(job_block "$file" "$job" | active_lines)"
  order="$(awk '
    /uses: actions\/checkout@/ { print "checkout"; exit }
    /uses: \.\/\.github\/actions\/source-date-epoch/ { print "epoch"; exit }
  ' <<<"$block")"
  if [[ "$order" != "checkout" ]]; then
    bad "${rel}: ${job} does not check out the repository before resolving SOURCE_DATE_EPOCH"
    return
  fi
  order="$(awk '
    /uses: \.\/\.github\/actions\/source-date-epoch/ { print "epoch"; exit }
    /uses: docker\/build-push-action@/ { print "build"; exit }
  ' <<<"$block")"
  if [[ "$order" != "epoch" ]]; then
    bad "${rel}: ${job} resolved SOURCE_DATE_EPOCH after the build step or not at all"
  fi
}

check_job_build_steps() {
  local file="$1" rel="$2" job block
  while IFS= read -r job; do
    [[ -n "$job" ]] || continue
    block="$(job_block "$file" "$job" | active_lines)"
    if [[ "$block" != *"uses: docker/build-push-action@"* ]]; then
      continue
    fi
    check_epoch_step_order "$file" "$rel" "$job"
  done < <(job_names "$file")
}

check_docker_publish_outputs() {
  local rel=".github/workflows/docker-publish.yml" job block
  local builds=0 pushes=0
  while IFS= read -r job; do
    [[ -n "$job" ]] || continue
    case "$job" in
      build-*)
        builds=$((builds + 1))
        block="$(job_block "$DOCKER_WORKFLOW" "$job" | active_lines)"
        if ! grep -Eq '^[[:space:]]*outputs:[[:space:]]*type=docker,dest=/tmp/[a-z0-9-]+\.tar,rewrite-timestamp=true$' <<<"$block"; then
          bad "${rel}: ${job} must keep a type=docker output with rewrite-timestamp=true"
        fi
        ;;
      push-*)
        pushes=$((pushes + 1))
        block="$(job_block "$DOCKER_WORKFLOW" "$job" | active_lines)"
        if ! grep -Eq '^[[:space:]]*outputs:[[:space:]]*type=image,push=true,rewrite-timestamp=true$' <<<"$block"; then
          bad "${rel}: ${job} must use outputs: type=image,push=true,rewrite-timestamp=true"
        fi
        if grep -Eq '^[[:space:]]*push:[[:space:]]*true$' <<<"$block"; then
          bad "${rel}: ${job} still uses bare push: true"
        fi
        if ! grep -Eq '^[[:space:]]*tags:' <<<"$block"; then
          bad "${rel}: ${job} is missing its tags"
        fi
        ;;
    esac
  done < <(job_names "$DOCKER_WORKFLOW")
  if (( builds == 0 || pushes == 0 )); then
    bad "${rel}: expected build-* and push-* jobs, found ${builds} build and ${pushes} push"
  else
    pass "${rel}: ${builds} build-* jobs keep type=docker outputs; ${pushes} push-* jobs use type=image,push=true"
  fi
}

check_refresh_policy() {
  local rel=".github/workflows/image-security-refresh.yml" service block
  block="$(job_block "$REFRESH_WORKFLOW" refresh-image | active_lines)"
  for service in auth proxy relay; do
    if ! grep -Fxq "          - ${service}" <<<"$block"; then
      bad "${rel}: refresh-image matrix is missing ${service}"
    fi
  done
  if ! job_names "$REFRESH_WORKFLOW" | grep -Fxq 'refresh-postgres'; then
    bad "${rel}: refresh-postgres job is missing"
    return
  fi
  block="$(job_block "$REFRESH_WORKFLOW" refresh-postgres | active_lines)"
  if grep -Eq '^[[:space:]]*cache-(from|to):' <<<"$block"; then
    bad "${rel}: refresh-postgres must not write or read BuildKit cache scopes"
  fi
  if ! grep -Fq 'context: infra/compose/v1-single-node/postgres' <<<"$block" ||
    ! grep -Fq 'file: infra/compose/v1-single-node/postgres/Dockerfile' <<<"$block"; then
    bad "${rel}: refresh-postgres must build infra/compose/v1-single-node/postgres/Dockerfile from its own context"
  fi
  if ! grep -Fq 'trivy image --input' <<<"$block" ||
    ! grep -Fq -- '--severity CRITICAL,HIGH' <<<"$block" ||
    ! grep -Fq -- '--ignore-unfixed' <<<"$block" ||
    ! grep -Fq -- '--exit-code 1' <<<"$block"; then
    bad "${rel}: refresh-postgres must run Trivy CRITICAL/HIGH --ignore-unfixed --exit-code 1"
  fi
  if ! grep -Fq 'name: image-security-refresh-postgres' <<<"$block"; then
    bad "${rel}: refresh-postgres must upload image-security-refresh-postgres evidence"
  fi
  pass "${rel}: refresh matrix includes auth, proxy, relay and refresh-postgres scans postgres"
}

if [[ ! -f "$DOCKER_WORKFLOW" || ! -f "$REFRESH_WORKFLOW" ]]; then
  bad "workflow files not found under ${ROOT}"
  exit 1
fi

check_dockerfiles
check_buildx_pins "$DOCKER_WORKFLOW" ".github/workflows/docker-publish.yml"
check_buildx_pins "$REFRESH_WORKFLOW" ".github/workflows/image-security-refresh.yml"
check_build_push_steps "$DOCKER_WORKFLOW" ".github/workflows/docker-publish.yml"
check_build_push_steps "$REFRESH_WORKFLOW" ".github/workflows/image-security-refresh.yml"
check_job_build_steps "$DOCKER_WORKFLOW" ".github/workflows/docker-publish.yml"
check_job_build_steps "$REFRESH_WORKFLOW" ".github/workflows/image-security-refresh.yml"
check_docker_publish_outputs
check_refresh_policy

if (( fail != 0 )); then
  printf 'FAIL: image build reproducibility guard failed\n' >&2
  exit 1
fi
printf 'OK: image build reproducibility guard passed\n'
