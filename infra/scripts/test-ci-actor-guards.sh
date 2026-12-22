#!/usr/bin/env bash
# Regression tests for the actor guards that exempt `dependabot[bot]` in CI.
#
# Two unrelated reasons, one actor. Benchmark collection needs the bot App credentials, and
# GitHub withholds repository secrets from Dependabot runs, so the collectors must skip rather
# than fail. The PR title check enforces an imperative subject, which a machine-generated
# `chore(deps): Bump ...` title cannot satisfy.
#
# Both guards must skip the bot and must not change behaviour for any other actor.
#
# No YAML library: repo-guards runs this without PyYAML installed, and adding a pip install to
# a guard step costs more than the two extractions below. Both files are hand-formatted at a
# fixed indentation, so line extraction is exact rather than heuristic.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

pass=0
fail=0
ok() { printf 'PASS: %s\n' "$1"; pass=$((pass + 1)); }
no() { printf 'FAIL: %s\n' "$1"; fail=$((fail + 1)); }

# extract_run_block <workflow> <step-id>: prints the step's `run: |` body, de-indented.
extract_run_block() {
  awk -v want="      - id: $2" '
    $0 == want { in_step = 1; next }
    in_step && /^        run: \|/ { in_run = 1; next }
    in_run {
      # Stop at the first non-empty line that is not block content (10 spaces).
      if ($0 !~ /^          / && $0 !~ /^[[:space:]]*$/) { exit }
      sub(/^          /, "")
      print
    }
  ' "$1"
}

# --- the memory decision, executed for real -------------------------------------------------
extract_run_block "$ROOT/.github/workflows/memory-benchmark.yml" decide >"$WORK/decide.sh"
if [[ ! -s "$WORK/decide.sh" ]]; then
  no "could not extract the memory decide step"
  printf '\n%d passed, %d failed\n' "$pass" "$fail"
  exit 1
fi

run_decide() { # actor event filtered -> prints bench_active value
  : >"$WORK/out"
  ACTOR="$1" EVENT_NAME="$2" FILTERED="$3" GITHUB_OUTPUT="$WORK/out" \
    bash "$WORK/decide.sh" >/dev/null 2>&1 || { echo "error"; return; }
  sed -n 's/^bench_active=//p' "$WORK/out"
}

case "$(run_decide 'dependabot[bot]' pull_request true)" in
  false) ok "dependabot pull request skips the collectors" ;;
  *) no "dependabot pull request did not skip" ;;
esac

case "$(run_decide 'dependabot[bot]' pull_request false)" in
  false) ok "dependabot skips even when the path filter matched" ;;
  *) no "dependabot ran with a matching path filter" ;;
esac

case "$(run_decide 'Rick1330' pull_request true)" in
  true) ok "a human pull request still activates on a matching filter" ;;
  *) no "human pull request no longer activates" ;;
esac

case "$(run_decide 'Rick1330' pull_request false)" in
  false) ok "a human pull request still skips on a non-matching filter" ;;
  *) no "human pull request ignores the path filter now" ;;
esac

case "$(run_decide 'Rick1330' schedule '')" in
  true) ok "a scheduled run still activates" ;;
  *) no "scheduled run no longer activates" ;;
esac

case "$(run_decide 'Rick1330' workflow_dispatch '')" in
  true) ok "a manual run still activates" ;;
  *) no "manual run no longer activates" ;;
esac

# --- the benchmark decision, asserted structurally ------------------------------------------
raw="$(grep -m1 '^      run_benchmarks: ' "$ROOT/.github/workflows/benchmark.yml" || true)"
if [[ -z "$raw" ]]; then
  no "could not find run_benchmarks in benchmark.yml"
else
  expr="${raw#      run_benchmarks: }"
  expr="${expr#\${{ }"
  expr="${expr% }}"
  expr="${expr%"${expr##*[![:space:]]}"}"

  case "$expr" in
    *"github.actor != 'dependabot[bot]'"*) ok "benchmark guard excludes dependabot" ;;
    *) no "benchmark guard does not exclude dependabot" ;;
  esac

  case "$expr" in
    "github.actor != 'dependabot[bot]' &&"*) ok "the guard is the outermost condition" ;;
    *) no "the guard is not outermost, so another condition could bypass it" ;;
  esac

  for condition in "github.event_name == 'schedule'" \
    "github.event_name == 'workflow_dispatch'" \
    "github.event_name == 'pull_request'" \
    "github.event_name == 'push'"; do
    case "$expr" in
      *"$condition"*) ok "benchmark expression still carries: $condition" ;;
      *) no "benchmark expression lost: $condition" ;;
    esac
  done
fi


# --- the PR title guard ---------------------------------------------------------------------
title_if="$(grep -m1 '^        if: github.event.pull_request.user.login' "$ROOT/.github/workflows/semantic-pr.yml" || true)"
case "$title_if" in
  *"dependabot[bot]"*) ok "the PR title check exempts dependabot" ;;
  *) no "the PR title check would reject Dependabot's capitalised subject" ;;
esac

# A guard that skips the job entirely must not also skip humans.
case "$title_if" in
  "        if: github.event.pull_request.user.login != 'dependabot[bot]'") ok "the title guard keys on the PR author, not the run actor" ;;
  *) no "the title guard keys on the run actor, so a maintainer edit re-blocks the bot" ;;
esac

# The exemption must be on the step, never on the job: `semantic-pr-title` is a required
# context, and a skipped job leaves it unreported, which blocks every Dependabot PR.
if grep -qE "^    if: github\.event\.pull_request\.user\.login" "$ROOT/.github/workflows/semantic-pr.yml"; then
  no "the title exemption is on the job, so the required context goes unreported"
else
  ok "the title exemption is on the step, so the job still reports"
fi

# P2-25: every service Dockerfile must be covered by the Dependabot docker blocks.
docker_dirs="$(awk '
  /^- package-ecosystem: docker$/ { in_docker = 1; in_dirs = 0; next }
  /^- package-ecosystem:/ { in_docker = 0; in_dirs = 0; next }
  in_docker && /^  directory: \/services\/[a-z0-9-]+$/ {
    sub(/^  directory: /, ""); print; next
  }
  in_docker && /^  directories:$/ { in_dirs = 1; next }
  in_docker && in_dirs && /^  [a-zA-Z][a-zA-Z0-9_-]*:/ { in_dirs = 0 }
  in_docker && in_dirs && /^  - \/services\/[a-z0-9-]+$/ { sub(/^  - /, ""); print }
' "$ROOT/.github/dependabot.yml")"
missing_docker=0
for dockerfile in "$ROOT"/services/*/Dockerfile; do
  svc="$(basename "$(dirname "$dockerfile")")"
  if ! grep -Fxq -- "/services/$svc" <<< "$docker_dirs"; then
    no "Dependabot docker config does not cover /services/$svc"
    missing_docker=1
  fi
done
if [[ "$missing_docker" -eq 0 ]]; then
  ok "Dependabot docker config covers every service Dockerfile"
fi

# P2-25: the API Python base must stay on the CI-tested 3.12 series; ignore
# major/minor Python updates for the API docker entry only, keeping patch/digest.
api_docker_ignore="$(awk '
  /^- package-ecosystem: docker$/ { in_docker = 1; is_api = 0; in_ignore = 0; next }
  /^- package-ecosystem:/ { in_docker = 0; is_api = 0; in_ignore = 0; next }
  in_docker && /^  directory: \/services\/api$/ { is_api = 1; next }
  in_docker && is_api && /^  ignore:$/ { in_ignore = 1; next }
  in_docker && is_api && in_ignore && /^  [a-zA-Z]/ { in_ignore = 0 }
  in_docker && is_api && in_ignore { print }
' "$ROOT/.github/dependabot.yml")"
expected_api_ignore=$'  - dependency-name: python\n    update-types:\n    - version-update:semver-major\n    - version-update:semver-minor'
if [[ "$api_docker_ignore" == "$expected_api_ignore" ]]; then
  ok "the API Docker updater ignores exactly Python semver-major/minor and keeps patch/digest refreshes"
else
  no "the API Docker updater does not ignore exactly Python semver-major/minor"
fi

docker_ignore_blocks="$(awk '
  /^- package-ecosystem: docker$/ {
    if (in_docker && has_ignore) { if (is_api) api++; else other++ }
    in_docker = 1; is_api = 0; has_ignore = 0; next
  }
  /^- package-ecosystem:/ {
    if (in_docker && has_ignore) { if (is_api) api++; else other++ }
    in_docker = 0; is_api = 0; has_ignore = 0; next
  }
  in_docker && /^  directory: \/services\/api$/ { is_api = 1; next }
  in_docker && /^  ignore:$/ { has_ignore = 1; next }
  END {
    if (in_docker && has_ignore) { if (is_api) api++; else other++ }
    print api + 0, other + 0
  }
' "$ROOT/.github/dependabot.yml")"
if [[ "$docker_ignore_blocks" == "1 0" ]]; then
  ok "the Docker ignore applies only to /services/api, not globally"
else
  no "the Docker ignore is missing from /services/api or applied to other directories ($docker_ignore_blocks)"
fi

# P2-25: every service FROM must name an explicit non-latest tag before its digest, so
# Dependabot resolves the intended tag instead of falling back to `latest` for a
# digest-only reference. The digest remains the immutable content pin.
from_tag_problems() {
  awk '
  /^[[:space:]]*[Ff][Rr][Oo][Mm][[:space:]]/ {
    ref = ""
    for (i = 2; i <= NF; i++) {
      if ($i ~ /^--/) continue
      ref = $i
      break
    }
    if (ref == "") {
      print FILENAME ":" FNR " <missing ref>"
      next
    }
    prefix = ref
    sub(/@sha256:.*$/, "", prefix)
    digest = ref
    sub(/^.*@sha256:/, "", digest)
    if (ref !~ /^[^@]+@sha256:[0-9a-f]+$/) {
      print FILENAME ":" FNR " " ref
      next
    }
    if (length(digest) != 64) {
      print FILENAME ":" FNR " " ref
      next
    }
    if (prefix !~ /:[^:\/]+$/) {
      print FILENAME ":" FNR " " ref
      next
    }
    tag = prefix
    sub(/^.*:/, "", tag)
    if (tag == "" || tolower(tag) == "latest") {
      print FILENAME ":" FNR " " ref
    }
  }
  ' "$@"
}

bad_froms="$(from_tag_problems "$ROOT"/services/*/Dockerfile)"

if [[ -n "$bad_froms" ]]; then
  while IFS= read -r bad; do
    no "service Dockerfile FROM needs a non-latest tag before its digest: ${bad#"$ROOT"/}"
  done <<< "$bad_froms"
else
  ok "every service Dockerfile FROM has an explicit non-latest tag before its digest"
fi

# P2-25 regression: Dockerfile keywords are case-insensitive and FROM allows repeated flags.
cat >"$WORK/from-lowercase-untagged.Dockerfile" <<'EOF'
from python@sha256:0000000000000000000000000000000000000000000000000000000000000000
EOF
if [[ -n "$(from_tag_problems "$WORK/from-lowercase-untagged.Dockerfile")" ]]; then
  ok "the FROM guard catches a lowercase untagged reference"
else
  no "the FROM guard misses a lowercase untagged reference"
fi

cat >"$WORK/from-multiflag-tagged.Dockerfile" <<'EOF'
FROM --platform=linux/amd64 --network=none python:3.12-slim-bookworm@sha256:0000000000000000000000000000000000000000000000000000000000000000
EOF
if [[ -z "$(from_tag_problems "$WORK/from-multiflag-tagged.Dockerfile")" ]]; then
  ok "the FROM guard accepts multiple flags before a tagged reference"
else
  no "the FROM guard rejects a valid multi-flag tagged reference"
fi

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[[ "$fail" -eq 0 ]]
