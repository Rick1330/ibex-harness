#!/usr/bin/env bash
# Regression tests for the PR vs main/nightly CI tiering policy.
#
# The workflow YAML is the source of truth; these assertions catch an accidental
# change to an event condition, a missing nightly prerequisite, or a Docker
# Publish path that stops validating files copied into an image.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CI="$ROOT/.github/workflows/ci.yml"
DOCKER="$ROOT/.github/workflows/docker-publish.yml"
fail=0

pass() { printf 'PASS: %s\n' "$1"; }
bad() {
  printf 'FAIL: %s\n' "$1" >&2
  fail=1
}

job_if() {
  local job="$1"
  awk -v key="  ${job}:" '
    $0 == key { found = 1 }
    found && /^    if:/ { print; exit }
    found && /^  [a-z0-9_-]+:$/ && $0 != key { exit }
  ' "$CI"
}

job_block() {
  local job="$1"
  awk -v key="  ${job}:" '
    $0 == key { found = 1 }
    found && /^  [a-z0-9_-]+:$/ && $0 != key { exit }
    found { print }
  ' "$CI"
}

file_block() {
  local file="$1" job="$2"
  awk -v key="  ${job}:" '
    $0 == key { found = 1 }
    found && /^  [a-z0-9_-]+:$/ && $0 != key { exit }
    found { print }
  ' "$file"
}

# Drop full-line YAML and shell comments (and blank lines) before asserting on
# executable configuration, so a commented-out command or filter cannot satisfy
# a guard that the active workflow does not.
active_lines() {
  awk '!/^[[:space:]]*#/ && NF { print }'
}

version_ge() {
  local have="${1#v}" need="${2#v}"
  [[ "$have" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 1
  [[ "$(printf '%s\n%s\n' "$need" "$have" | sort -V | head -n1)" == "$need" ]]
}

# GHSA-fx35-mq7g-6g98: cosign verify-blob identity/issuer checks are bypassed
# with a legacy bundle through v3.1.2, patched in v3.1.3. A cosign installer
# step must be an immutable SHA pin with an explicit patched cosign-release.
cosign_installer_gaps() {
  local block="$1" line version saw=0 active installer_lines
  active="$(active_lines <<<"$block")"
  installer_lines="$(grep -E 'sigstore/cosign-installer@' <<<"$active" || true)"
  if [[ -z "$installer_lines" ]]; then
    printf 'cosign-installer is missing\n'
  elif grep -Ev '^[[:space:]]*(-[[:space:]]*)?uses:[[:space:]]*sigstore/cosign-installer@[0-9a-f]{40}([[:space:]]|$)' <<<"$installer_lines"; then
    printf 'cosign-installer is not pinned to a 40-hex commit\n'
  fi
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    saw=1
    version="${line#*cosign-release:}"
    version="$(sed -E "s/^[[:space:]]*['\"]?([^'\"[:space:]]+)['\"]?.*$/\\1/" <<<"$version")"
    if ! version_ge "$version" "v3.1.3"; then
      printf 'cosign-release %s is missing, malformed, or below v3.1.3\n' "${version:-<missing>}"
    fi
  done < <(grep -E '^[[:space:]]*cosign-release:' <<<"$active" || true)
  if (( saw == 0 )); then
    printf 'cosign-release is not pinned explicitly\n'
  fi
  return 0
}

release_image_verify_gaps() {
  local workflow="$1" block order
  block="$(file_block "$workflow" verify-published-images | active_lines)"
  grep -Fq 'verify-release-images.sh' <<<"$block" ||
    printf 'verify-release-images.sh is not active\n'
  grep -Fq 'always()' <<<"$block" ||
    printf 'verify-published-images is missing always()\n'
  order="$(awk '
    /cosign-installer@/ { print "installer" }
    /verify-release-images\.sh/ { print "verify" }
  ' <<<"$block")"
  [[ "$order" == $'installer\nverify' ]] ||
    printf 'cosign installer is missing or does not precede the image verifier\n'
  grep -Fq -- '--tag "$TAG"' <<<"$block" ||
    printf 'image verifier is missing --tag "$TAG"\n'
  cosign_installer_gaps "$block"
  return 0
}

release_sbom_verify_gaps() {
  local workflow="$1" block order
  block="$(file_block "$workflow" verify-release-sbom | active_lines)"
  grep -Eq '^    needs: tagged-github-release' <<<"$block" ||
    printf 'verify-release-sbom does not need tagged-github-release\n'
  order="$(awk '
    /cosign-installer@/ { print "installer" }
    /verify-release-sbom\.sh/ { print "verify" }
  ' <<<"$block")"
  [[ "$order" == $'installer\nverify' ]] ||
    printf 'cosign installer is missing or does not precede the SBOM verifier\n'
  grep -Fq -- '--tag "$TAG"' <<<"$block" ||
    printf 'SBOM verifier is missing --tag "$TAG"\n'
  grep -Fq -- '--ref "$REF"' <<<"$block" ||
    printf 'SBOM verifier is missing --ref "$REF"\n'
  grep -Fq -- '--file "$asset_dir/sbom.spdx.json"' <<<"$block" ||
    printf 'SBOM verifier is missing --file input\n'
  grep -Fq -- '--bundle "$asset_dir/sbom.spdx.json.sigstore"' <<<"$block" ||
    printf 'SBOM verifier is missing --bundle input\n'
  cosign_installer_gaps "$block"
  return 0
}

release_sbom_signing_gaps() {
  local workflow="$1" block
  block="$(file_block "$workflow" tagged-github-release | active_lines)"
  grep -Fq 'cosign sign-blob' <<<"$block" ||
    printf 'cosign sign-blob is not active\n'
  grep -Fq -- '--bundle sbom.spdx.json.sigstore' <<<"$block" ||
    printf 'cosign sign-blob is missing the SBOM bundle output\n'
  cosign_installer_gaps "$block"
  return 0
}

release_exclusions_gaps() {
  local workflow="$1" block
  block="$(file_block "$workflow" append-release-exclusions | active_lines)"
  grep -Eq '^    needs: tagged-github-release' <<<"$block" ||
    printf 'append-release-exclusions does not need tagged-github-release\n'
  grep -Fq "if: \${{ always() && needs.tagged-github-release.result != 'cancelled' }}" <<<"$block" ||
    printf 'append-release-exclusions does not run on non-cancelled upstream failure\n'
  grep -Fq 'ref: ${{ github.event.repository.default_branch }}' <<<"$block" ||
    printf 'append-release-exclusions does not run from the default branch\n'
  grep -Fq 'append-release-exclusions.sh' <<<"$block" ||
    printf 'append-release-exclusions.sh is not active\n'
  grep -Fq -- '--tag "$TAG"' <<<"$block" ||
    printf 'append-release-exclusions is missing --tag "$TAG"\n'
  grep -Fq -- '--repo "$REPO"' <<<"$block" ||
    printf 'append-release-exclusions is missing --repo "$REPO"\n'
  grep -Fq 'TAG: ${{ needs.tagged-github-release.outputs.release_tag }}' <<<"$block" ||
    printf 'append-release-exclusions TAG env is not bound to the resolved release tag\n'
  grep -Fq 'REPO: ${{ github.repository }}' <<<"$block" ||
    printf 'append-release-exclusions REPO env is not bound to github.repository\n'
  grep -Fq 'GH_TOKEN: ${{ secrets.VERSION_RELEASE_TOKEN }}' <<<"$block" ||
    printf 'append-release-exclusions is missing the release token\n'
  return 0
}

repo_guards_release_test_gaps() {
  local workflow="$1" block release_test
  block="$(file_block "$workflow" repo-guards | active_lines)"
  for release_test in test_verify_release_images.sh test_verify_release_sbom.sh test_append_release_exclusions.sh; do
    grep -Fq "bash infra/scripts/${release_test}" <<<"$block" ||
      printf '%s\n' "$release_test"
  done
  return 0
}

# --- schedule ownership ----------------------------------------------------
if grep -Fq 'cron: "0 3 * * *"' "$CI"; then
  pass "ci.yml owns the daily 03:00 UTC schedule"
else
  bad "ci.yml is missing the daily 03:00 UTC schedule"
fi

if [[ -f "$ROOT/.github/workflows/nightly.yml" ]]; then
  bad "nightly.yml must not duplicate the ci.yml schedule"
else
  pass "nightly.yml is removed"
fi

force_full="$(grep -m1 'force-full:' "$CI")"
for token in "github.event_name == 'schedule'" "github.event_name == 'push'" "inputs.force_full == true"; do
  if grep -Fq "$token" <<<"$force_full"; then
    pass "detector force-full includes $token"
  else
    bad "detector force-full is missing $token"
  fi
done

# --- full-matrix jobs ------------------------------------------------------
full_jobs=(
  go-fuzz
  e2e-smoke-p3-memory
  e2e-smoke-p35
  verify-phase25
  memory-security-integration
  security-integration-p35
  worker-integration
  relay-integration
  mcp-operator-integration
  idempotency-conformance
)

for job in "${full_jobs[@]}"; do
  cond="$(job_if "$job")"
  if [[ -z "$cond" ]]; then
    bad "$job has no job-level if condition"
    continue
  fi
  for token in "github.event_name == 'push'" "github.event_name == 'schedule'" "inputs.force_full == true"; do
    if ! grep -Fq "$token" <<<"$cond"; then
      bad "$job does not run on $token"
    fi
  done
  if ! grep -Fq "run_go" <<<"$cond" && ! grep -Fq "run_python" <<<"$cond"; then
    bad "$job has no path-filter fallback for ordinary manual runs"
  fi
done
pass "$((${#full_jobs[@]})) full-matrix jobs keep push/schedule/manual-full conditions"

# --- scheduled OSV ---------------------------------------------------------
osv_cond="$(job_if osv-scan)"
if grep -Fq "github.event_name != 'schedule'" <<<"$osv_cond"; then
  bad "osv-scan still excludes schedule"
else
  pass "osv-scan runs on the scheduled full matrix"
fi
if ! grep -Fq "run_security" <<<"$osv_cond"; then
  bad "osv-scan is not tied to the security area"
fi

# --- nightly gate prerequisites -------------------------------------------
nightly="$(job_block ci-gate-nightly)"
for prerequisite in proto-contract db-migrate-smoke; do
  if grep -Fq -- "- $prerequisite" <<<"$nightly"; then
    pass "ci-gate-nightly includes $prerequisite"
  else
    bad "ci-gate-nightly is missing $prerequisite"
  fi
done

# --- Docker Publish validates copied image inputs -------------------------
for path in \
  "services/**/Dockerfile" \
  "services/**/app/**" \
  "services/**/scripts/**" \
  "services/auth/**" \
  "services/proxy/**" \
  "services/context/**" \
  "services/console/**" \
  "services/relay/**" \
  "infra/provider-capabilities/**" \
  "services/**/pyproject.toml" \
  "services/**/uv.lock" \
  "packages/**"; do
  if grep -Fq -- "'$path'" "$DOCKER"; then
    pass "Docker Publish PR filter includes $path"
  else
    bad "Docker Publish PR filter is missing $path"
  fi
done

if (( fail != 0 )); then
  echo "CI tiering policy tests failed" >&2
  exit 1
fi

# --- tag release path ------------------------------------------------------
# release-docker.yml calls docker-publish.yml on a tag push. A reusable
# workflow inherits the caller's event, so resolve-tag must accept `push`;
# otherwise every publish job is skipped and the manifest has no digests.
resolve_if="$(file_block "$DOCKER" resolve-tag)"
if grep -Fq "github.event_name == 'push' && github.ref_type == 'tag'" <<<"$resolve_if"; then
  pass "docker-publish resolve-tag accepts a tag push"
else
  bad "docker-publish resolve-tag does not accept a tag push"
fi
if grep -Fq 'push)' <<<"$resolve_if" && grep -Fq 'GITHUB_REF_NAME' <<<"$resolve_if"; then
  pass "docker-publish resolves the tag for push events"
else
  bad "docker-publish has no push branch in the tag resolver"
fi

release_docker="$ROOT/.github/workflows/release-docker.yml"
manifest_block="$(file_block "$release_docker" release-manifest)"
if grep -Eq '^    needs: .*tagged-docker-publish' <<<"$manifest_block"; then
  pass "release-manifest runs after tagged-docker-publish"
else
  bad "release-manifest does not depend on tagged-docker-publish"
fi
if grep -Eq '^    needs: .*verify-published-images' <<<"$manifest_block"; then
  pass "release-manifest runs after the published images are verified"
else
  bad "release-manifest does not depend on verify-published-images"
fi
if grep -Fq 'gh release upload "$TAG" release-manifest.json' <<<"$manifest_block"; then
  pass "tagged release uploads the manifest"
else
  bad "tagged release does not upload the manifest"
fi
if grep -Fq 'needs: validate-tag' "$release_docker"; then
  pass "image publication waits for tag validation"
else
  bad "image publication does not wait for tag validation"
fi

# A tag push must not report success when every publish job was skipped: the
# called workflow's status is not evidence, so release-docker.yml asserts the
# images, and docker-publish has a terminal gate for the same condition.
image_gaps="$(release_image_verify_gaps "$release_docker")"
if [[ -z "$image_gaps" ]]; then
  pass "tagged release asserts and verifies signed published images with pinned cosign"
else
  bad "tagged release image verification guard: ${image_gaps//$'\n'/; }"
fi
release_wf="$ROOT/.github/workflows/release.yml"
signing_gaps="$(release_sbom_signing_gaps "$release_wf")"
if [[ -z "$signing_gaps" ]]; then
  pass "tagged release SBOM signing installs explicit patched cosign"
else
  bad "tagged release SBOM signing cosign pin guard: ${signing_gaps//$'\n'/; }"
fi
sbom_gaps="$(release_sbom_verify_gaps "$release_wf")"
if [[ -z "$sbom_gaps" ]]; then
  pass "tagged release verifies the published SBOM bundle with pinned cosign and exact tag/ref inputs"
else
  bad "tagged release SBOM verification guard: ${sbom_gaps//$'\n'/; }"
fi
exclusions_gaps="$(release_exclusions_gaps "$release_wf")"
if [[ -z "$exclusions_gaps" ]]; then
  pass "tagged release appends the ADR-0097 1.0 exclusions to the published release body"
else
  bad "tagged release release-note exclusions guard: ${exclusions_gaps//$'\n'/; }"
fi
repo_guards_gaps="$(repo_guards_release_test_gaps "$CI")"
if [[ -z "$repo_guards_gaps" ]]; then
  pass "repo-guards runs the release regression suites offline"
else
  bad "repo-guards release test guard: ${repo_guards_gaps//$'\n'/; }"
fi
gate_block="$(file_block "$DOCKER" publish-gate)"
if grep -Fq 'always()' <<<"$gate_block" &&
  grep -Fq "github.event_name != 'pull_request'" <<<"$gate_block" &&
  grep -Fq 'exit 1' <<<"$gate_block"; then
  pass "docker-publish gate fails when a publish job did not succeed"
else
  bad "docker-publish has no terminal gate for skipped publish jobs"
fi

publish_services="$(grep -E '^  push-[a-z0-9-]+:$' "$DOCKER" | sed -E 's/^  push-(.+):$/\1/' | sort)"
mapfile -t services_lists < <(
  grep -oE -- '--services [a-z0-9,-]+' "$release_docker" | awk '{print $2}'
)
if (( ${#services_lists[@]} == 0 )); then
  bad "release-docker.yml names no services"
fi
# Every call site must list exactly the published services; the verification and
# the manifest are generated from the same set, so they cannot drift apart.
for services_list in "${services_lists[@]}"; do
  if [[ "$(tr ',' '\n' <<<"$services_list" | sort)" == "$publish_services" ]]; then
    pass "services match the docker-publish push jobs ($services_list)"
  else
    bad "services do not match the docker-publish push jobs ($services_list)"
  fi
done

# --- helpers for edge assertions -------------------------------------------
# `needs:` is inline (`needs: [a, b]`) in most jobs and a list in the aggregates.
# Both spellings are normalised to one job name per line, so an assertion reads
# the edge and not the fact that a name appears somewhere in the block.
needs_tokens() {
  local file="$1" job="$2"
  file_block "$file" "$job" |
    awk '
      /^    needs:/ { pull = 1; sub(/^    needs:[[:space:]]*/, ""); print; next }
      pull && /^      - / { sub(/^      -[[:space:]]*/, ""); print; next }
      pull { exit }
    ' |
    tr -d '[]' | tr ',' '\n' | tr -d ' \r' | sed '/^$/d'
}

# The push job's published digest must come from a step that exists in it,
# otherwise `outputs.digest` resolves to the empty string and every consumer
# (SBOM, attestation, cosign, manifest) silently binds to nothing.
digest_step_id() {
  grep -oE 'digest: *\$\{\{ *steps\.[A-Za-z0-9_-]+\.outputs\.digest *\}\}' <<<"$1" |
    sed -E 's/.*steps\.([A-Za-z0-9_-]+)\.outputs.*/\1/' | head -1
}

# Every repository-relative source a Dockerfile copies, at any depth. The
# destination is the last token of the instruction (the last element of the
# JSON form), so it is dropped: keeping it was why the first version of this
# matcher only looked at sourceless tokens and could never see a nested source.
#
# Four parsing hazards, all handled here rather than by the caller:
#   * A COPY continued with a trailing backslash is one instruction. Reading only
#     the first line (`COPY package.json \`) missed the second line of sources,
#     so a file copied next to it — the real .npmrc case — could lose its trigger
#     without this test noticing. Continuations are joined before extraction, the
#     way the Dockerfile parser does it.
#   * `COPY --from=<stage>` reads from an earlier stage (or another image), not
#     from the repository, so its sources are not build inputs here and the whole
#     instruction is skipped.
#   * `--chown=` and `--chmod=` are flag tokens, skipped by the same `--` rule
#     without hiding the sources that follow them.
#   * `COPY ["package.json", "./"]` is the JSON form of the same instruction. Its
#     tokens carry brackets, quotes and commas, so no token ever matched a
#     repository file and the whole instruction was skipped.
#   * A bracket expression is Docker pattern syntax, not punctuation. The tokenizer
#     rewrote `[`, `]`, `"` and `,` to spaces, so `COPY services/console/Dockerfil[e]
#     /out/` became two tokens — `services/console/Dockerfil` and `e` — and neither is
#     the file: the wildcard sweep resolved nothing and reported no gap. Words are now
#     split the way the Dockerfile parser splits them (whitespace separates, quotes
#     group, a backslash escapes) and a bracket expression reaches filepath.Match
#     verbatim, where it is a character class.
copy_source_tokens() {
  awk '
    { if (pending != "") { $0 = pending " " $0; pending = "" } }
    /\\[[:space:]]*$/ { sub(/\\[[:space:]]*$/, ""); pending = $0; next }
    { print }
    END { if (pending != "") print pending }
  ' "$1" | awk '
    # Split one instruction body into words the way the Dockerfile parser does:
    # whitespace separates, a quote groups, a backslash escapes the next character,
    # and every other character — `[`, `]` and `,` included — is part of the word.
    # Docker hands the resulting word to filepath.Match, where `[e]` is a class.
    function words_of(s, out,   i, n, c, w, have, quote, k) {
      n = length(s); w = ""; have = 0; quote = ""; k = 0
      for (i = 1; i <= n; i++) {
        c = substr(s, i, 1)
        if (quote != "") {
          if (c == quote) quote = ""
          else w = w c
          have = 1
          continue
        }
        if (c == "\"" || c == "\047") { quote = c; have = 1; continue }
        if (c == "\\" && i < n) { i = i + 1; w = w substr(s, i, 1); have = 1; continue }
        if (c ~ /[[:space:]]/) {
          if (have) { k = k + 1; out[k] = w; w = ""; have = 0 }
          continue
        }
        w = w c; have = 1
      }
      if (have) { k = k + 1; out[k] = w }
      return k
    }
    # The JSON form: only the quoted strings are elements, so the brackets and commas
    # that are syntax never join a source and a class inside a string survives. An
    # element that is not a string is invalid JSON, which Docker rejects; it adds no
    # source here instead of shifting the destination.
    function json_words(s, out,   i, n, c, w, in_string, k) {
      n = length(s); w = ""; in_string = 0; k = 0
      for (i = 1; i <= n; i++) {
        c = substr(s, i, 1)
        if (!in_string) { if (c == "\"") in_string = 1; continue }
        if (c == "\\" && i < n) { i = i + 1; w = w substr(s, i, 1); continue }
        if (c == "\"") { k = k + 1; out[k] = w; w = ""; in_string = 0; continue }
        w = w c
      }
      return k
    }
    # Flags precede the sources, so they are stripped before the remainder is read as
    # the JSON form when it starts with `[`. A `--from` source is another stage or
    # image, not a repository input.
    function strip_flags(s,   f) {
      f = ""
      while (match(s, /^--[^[:space:]]+[[:space:]]+/)) {
        f = f " " substr(s, 1, RLENGTH)
        s = substr(s, RLENGTH + 1)
      }
      FLAGS = f
      return s
    }
    /^COPY([[:space:]]|$)/ {
      rest = $0
      sub(/^COPY[[:space:]]*/, "", rest)
      rest = strip_flags(rest)
      if (FLAGS ~ /--from=/) next
      if (substr(rest, 1, 1) == "[") count = json_words(rest, word)
      else count = words_of(rest, word)
      if (count < 2) next
      for (i = 1; i < count; i++) print word[i]
    }
  '
}

# One COPY token, normalised: relative to the build context, or nothing when it names
# something outside it (an absolute path or a URL).
normalise_copy_source() {
  local source="$1"
  case "$source" in
    /*|*://*) return 0 ;; # outside the build context: no repository file to name
    *) ;;                 # a relative source: normalised below
  esac
  source="${source#./}"
  case "$source" in
    ''|.) return 0 ;;                # the build context root itself: nothing nameable
    *) printf '%s\n' "$source" ;;    # the remaining token is the repository path
  esac
}

# Every match of one COPY pattern inside one directory, one per line. Docker applies
# filepath.Match to the directory listing, so a leading dot is not special:
# `COPY config/*.json` copies config/.defaults.json as well as config/settings.json.
# `dotglob` is what makes filename expansion include dotfiles, but `compgen -G` only
# honours it on some Bash versions: measured on 5.3.9 it does, measured on 5.2.15 (the
# CI runner) it emitted only the second file, so a dotfile-only change built a
# different image with no trigger. Pathname expansion is used directly instead:
# `dotglob` is documented to apply to filename expansion on every version. `nullglob`
# makes a pattern that matches nothing emit nothing rather than the literal pattern,
# and an empty IFS keeps a source containing a space in one word. Both options are set
# inside the subshell, so no caller inherits them. `*` and `?` still stop at a `/`, and
# `**` is read as two stars, which is what filepath.Match does with them.
expand_copy_glob() {
  local base="$1" pattern="$2" match
  (
    cd "$base" 2>/dev/null || exit 0
    shopt -s dotglob nullglob
    IFS=
    # shellcheck disable=SC2086 # the pattern is unquoted on purpose: this is the expansion
    for match in $pattern; do
      printf '%s\n' "$match"
    done
  )
}

# The repository files one COPY source stands for, resolved against the build context
# (`context` is repository-relative; `.` is the root every image here builds from).
# A literal source is emitted when it exists. A wildcard source — `COPY *.json /app/`,
# `COPY config/*.yml /etc/` — is a glob in Docker, so the literal path never exists
# and a plain `-e` test emitted nothing: the guard either reported a false gap or
# checked nothing at all, and "no gap" was indistinguishable from "cannot see a gap".
# Every match is emitted instead, and each one is asserted against the v1 filter like
# any other build input.
copy_source_paths() {
  local context="$1" source="$2" prefix='' match
  if [[ "$context" != '.' ]]; then
    prefix="${context%/}/"
  fi
  case "$source" in
    *'*'*|*'?'*|*'['*)
      while IFS= read -r match; do
        [[ -n "$match" ]] || continue
        printf '%s\n' "${prefix}${match#./}"
      done < <(expand_copy_glob "$ROOT/${context}" "$source")
      ;;
    *)
      if [[ -e "$ROOT/${context%/}/${source}" ]]; then
        printf '%s\n' "${prefix}${source}"
      fi
      ;;
  esac
  return 0
}

# Every repository input a Dockerfile's COPY instructions read, one per line.
copy_sources() {
  local dockerfile="$1" context="${2:-.}" token source
  while read -r token; do
    source="$(normalise_copy_source "$token")"
    [[ -n "$source" ]] || continue
    copy_source_paths "$context" "$source"
  done < <(copy_source_tokens "$dockerfile")
}

# Wildcard COPY sources that match nothing. A pattern the tree cannot satisfy is an
# input this guard cannot enumerate, so it is reported by name with the Dockerfile
# that carries it and the build context it was resolved against: an unresolved
# pattern is a hole in the assertion, not a pass, and a diagnostic that names only
# the Dockerfile cannot tell a real gap from a pattern resolved against the wrong
# directory.
copy_pattern_gaps() {
  local dockerfile="$1" context="${2:-.}" token source matches
  while read -r token; do
    source="$(normalise_copy_source "$token")"
    [[ -n "$source" ]] || continue
    case "$source" in
      *'*'*|*'?'*|*'['*) ;;
      *) continue ;;
    esac
    matches="$(copy_source_paths "$context" "$source")"
    [[ -n "$matches" ]] || printf "COPY source '%s' in %s (build context %s) matches no file\n" \
      "$source" "${dockerfile#"$ROOT"/}" "$context"
  done < <(copy_source_tokens "$dockerfile")
  return 0
}

# Root-level files copied into an image (go.mod, .npmrc, …), the subset a filter
# list can name literally: no directory component and a regular file at the
# repository root. Directories are expanded by the profile assertion below.
root_copy_sources() {
  local context="$1" source
  while read -r source; do
    [[ -n "$source" ]] || continue
    [[ "$source" == */* ]] && continue
    [[ -f "$ROOT/${source}" ]] || continue
    printf '%s\n' "$source"
  done < <(copy_sources "$context")
}

# --- build contexts --------------------------------------------------------
# A COPY source is relative to the image's build context, not to the repository
# root, and one image in this tree does not build from the root: the profile's
# Postgres image builds from infra/compose/v1-single-node/postgres. Resolving every
# Dockerfile against the root made a pattern there match an unrelated root file (a
# false input, silently gated by the wrong trigger) or match nothing at all (a false
# gap, or a wildcard the sweep claims to have checked and did not). The context comes
# from the file that builds the image:
#   1. the profile compose file's `build.context`, which is what `make v1-*` builds;
#   2. docker-publish.yml's `context:`, which is what publishes the image;
#   3. the Dockerfile's own directory, Compose's default for a `build:` directory
#      that names no dockerfile.
# Compose is loaded last so it wins for a Dockerfile both files name. An undeclared
# Dockerfile resolves with (3), and every diagnostic names the context it used, so a
# wrong guess is visible instead of silent.
V1_COMPOSE="$ROOT/infra/compose/v1-single-node/compose.yml"
declare -A dockerfile_contexts=()

# Repository-relative form of the directory `path`, written relative to `base`. Both
# live under ROOT; a path that resolves outside it is not a build context for this
# guard. `cd` is the check that the directory exists and where it really points.
repo_relative() {
  local base="$1" path="$2" resolved
  resolved="$(cd "$base" 2>/dev/null && cd "$path" 2>/dev/null && pwd)" || return 1
  [[ "$resolved" == "$ROOT" || "$resolved" == "$ROOT"/* ]] || return 1
  resolved="${resolved#"$ROOT"}"
  printf '%s\n' "${resolved#/}"
}

# Fold `.` and `..` out of a repository-relative path. A Dockerfile path is a file,
# so it cannot be resolved with `cd`; its context has already been resolved, and the
# rest is string folding.
normalise_relative() {
  local path="$1" segment joined=''
  local -a parts out=()
  IFS='/' read -r -a parts <<<"$path"
  for segment in "${parts[@]}"; do
    case "$segment" in
      ''|.) continue ;; # a leading, trailing or doubled slash
      ..) (( ${#out[@]} > 0 )) && unset 'out[${#out[@]}-1]'; continue ;;
      *) out+=("$segment") ;; # an ordinary component: kept
    esac
  done
  for segment in "${out[@]}"; do joined+="${segment}/"; done
  printf '%s\n' "${joined%/}"
}

# One `image<TAB>context<TAB>dockerfile` line per `build:` block, with an empty
# dockerfile when the block declares none. All three keys live in the same block, so a
# `dockerfile:` can never be attributed to the service above it, and the service name
# travels with its block because a diagnostic that names only a path cannot say which
# image left the inventory.
compose_build_blocks() {
  local compose="$1"
  awk '
    function value(line) {
      sub(/^[^:]*:[[:space:]]*/, "", line)
      sub(/[[:space:]]+#.*$/, "", line)
      sub(/[[:space:]]+$/, "", line)
      gsub(/^"|"$/, "", line)
      return line
    }
    function emit() {
      if (context != "") print service "\t" context "\t" dockerfile
      context = ""
      dockerfile = ""
      inbuild = 0
    }
    # A `  name:` line opens a service, so the name is read before anything else in its
    # block and the block that follows keeps it until the next one.
    function named(line) {
      emit()
      sub(/:.*$/, "", line)
      sub(/^[[:space:]]+/, "", line)
      service = line
    }
    /^[[:space:]]*#/ { next }
    /^[^[:space:]]/ { emit(); service = ""; next }
    /^  [A-Za-z0-9_.-]+:[[:space:]]*$/ { named($0); next }
    /^[[:space:]]+build:[[:space:]]*[^[:space:]]/ { context = value($0); emit(); next }
    /^[[:space:]]+build:[[:space:]]*$/ { emit(); inbuild = 1; next }
    inbuild && /^[[:space:]]+context:/ { context = value($0); next }
    inbuild && /^[[:space:]]+dockerfile:/ { dockerfile = value($0); next }
    inbuild && /^[[:space:]]+[A-Za-z0-9_.-]+:/ { emit() }
    END { emit() }
  ' "$compose"
}

# The contexts docker-publish.yml builds from. `context:` and `file:` belong to the
# same step, and `file:` is a path inside the context (BuildKit's meaning), so the
# pair is read as a pair.
load_publish_contexts() {
  local context dockerfile context_rel dockerfile_rel
  while IFS=$'\t' read -r context dockerfile; do
    [[ -n "$context" && -n "$dockerfile" ]] || continue
    if ! context_rel="$(repo_relative "$ROOT" "$context")"; then
      printf 'cannot resolve the build context %s declared in %s\n' \
        "$context" "${DOCKER#"$ROOT"/}" >&2
      continue
    fi
    dockerfile_rel="$(normalise_relative "${context_rel}/${dockerfile}")"
    dockerfile_contexts["$dockerfile_rel"]="${context_rel:-.}"
  done < <(awk '
    /^[[:space:]]+context:[[:space:]]*/ {
      sub(/^[[:space:]]+context:[[:space:]]*/, ""); ctx = $0; next
    }
    /^[[:space:]]+file:[[:space:]]*.*Dockerfile[[:space:]]*$/ {
      sub(/^[[:space:]]+file:[[:space:]]*/, ""); sub(/[[:space:]]+$/, ""); print ctx "\t" $0
    }
  ' "$DOCKER")
}

# The contexts the v1 profile builds from. Compose writes `context:` relative to the
# compose file and `dockerfile:` relative to that context, so both are resolved the
# way Compose resolves them; a service with no `dockerfile:` builds
# `<context>/Dockerfile`, which is how the Postgres image is built.
load_profile_contexts() {
  local compose_dir context dockerfile context_rel dockerfile_rel
  compose_dir="$(dirname "$V1_COMPOSE")"
  while IFS=$'\t' read -r _ context dockerfile; do
    [[ -n "$context" ]] || continue
    if ! context_rel="$(repo_relative "$compose_dir" "$context")"; then
      printf 'cannot resolve the build context %s declared in %s\n' \
        "$context" "${V1_COMPOSE#"$ROOT"/}" >&2
      continue
    fi
    dockerfile_rel="$(normalise_relative "${context_rel}/${dockerfile:-Dockerfile}")"
    dockerfile_contexts["$dockerfile_rel"]="${context_rel:-.}"
  done < <(compose_build_blocks "$V1_COMPOSE")
}

load_publish_contexts
load_profile_contexts

# The key the context map is registered under: a repository-relative Dockerfile path.
# `all_dockerfiles` is relative, while the fixtures below register and call with an
# absolute path, so this is the one place a Dockerfile path is folded to the map's
# spelling. A path outside the repository is left as it is: the map cannot hold a
# meaningful key for it.
dockerfile_key() {
  local dockerfile="$1"
  case "$dockerfile" in
    "$ROOT"/*) printf '%s\n' "${dockerfile#"$ROOT"/}" ;;
    /*) printf '%s\n' "$dockerfile" ;;
    *) normalise_relative "$dockerfile" ;;
  esac
}

# The context one Dockerfile builds from, repository-relative. The lookup and the
# registration both go through dockerfile_key, so the relative and the absolute
# spelling of one Dockerfile cannot resolve differently. Before that, the sweep made
# every path absolute, missed every registered key, fell back to the absolute
# directory, and copy_source_paths prefixed ROOT to it again — so it swept
# $ROOT/$ROOT/... and reported no gap because it examined no directory. An undeclared
# Dockerfile still falls back to its own directory, and the assertion below names it.
dockerfile_context() {
  local key context
  key="$(dockerfile_key "$1")"
  context="${dockerfile_contexts[$key]-}"
  if [[ -n "$context" ]]; then
    printf '%s\n' "$context"
    return 0
  fi
  dirname "$key"
}

# Every Dockerfile the sweep and the coverage assertion reason about.
mapfile -t all_dockerfiles < <(
  find "$ROOT/services" "$ROOT/infra" -name Dockerfile -type f 2>/dev/null |
    sed "s|^$ROOT/||" | sort
)
if (( ${#all_dockerfiles[@]} == 0 )); then
  bad "no Dockerfiles were found under services/ and infra/: the wildcard COPY sweep is broken"
fi

# --- published images are gated and evidenced ------------------------------
# P1-50: a push-* job is the only way an image reaches the registry, so every
# push job needs the amd64 build whose tar the scan gate reads and the scan job
# itself. Existence of the two jobs is not the gate; the ordering edge is. A push
# job that does not `needs` its scan job still publishes — removing one name from
# one `needs:` list used to pass this test — so the assertions read the edges.
broken_edges=()
for service in $publish_services; do
  tokens="$(needs_tokens "$DOCKER" "push-${service}")"
  grep -Fxq "scan-image-${service}" <<<"$tokens" ||
    broken_edges+=("push-${service} does not need scan-image-${service}")
  grep -Fxq "resolve-tag" <<<"$tokens" ||
    broken_edges+=("push-${service} does not need resolve-tag")
  for prefix in build scan-image; do
    grep -Fxq "  ${prefix}-${service}:" "$DOCKER" ||
      broken_edges+=("push-${service} has no ${prefix}-${service} job")
  done
done
if (( ${#broken_edges[@]} == 0 )); then
  pass "every push-* job needs its own scan gate and has a build gate ($(wc -w <<<"$publish_services") images)"
else
  bad "publish ordering is broken: ${broken_edges[*]}"
fi

missing_digest=()
unproduced_digest=()
for service in $publish_services; do
  push_block="$(file_block "$DOCKER" "push-${service}")"
  step_id="$(digest_step_id "$push_block" || true)"
  if [[ -z "$step_id" ]]; then
    missing_digest+=("push-${service}")
  elif ! grep -Eq "^[[:space:]]+id: ${step_id}$" <<<"$push_block"; then
    unproduced_digest+=("push-${service} (no step id ${step_id})")
  fi
done
if (( ${#missing_digest[@]} == 0 )); then
  pass "every push-* job exposes a digest output"
else
  bad "push jobs with no digest output: ${missing_digest[*]}"
fi
if (( ${#unproduced_digest[@]} == 0 )); then
  pass "every push-* digest output names a step that exists in that job"
else
  bad "digest outputs naming a step the job does not have: ${unproduced_digest[*]}"
fi

# P1-09: one SPDX SBOM per published image, generated from the digest the push
# job published, and attached to the tagged release. An SBOM for an image that
# is not fed into the generator is an image with no evidence asset, and a loop
# entry that names the wrong job's digest binds the document to the wrong image,
# so the loop is compared against the push jobs in both directions.
sbom_block="$(file_block "$DOCKER" sbom-images)"
if grep -Fq -- '--output spdx-json' <<<"$sbom_block" &&
  grep -Fq '.sbom.spdx.json' <<<"$sbom_block"; then
  pass "docker-publish generates one SPDX SBOM per published image"
else
  bad "docker-publish has no per-image SPDX SBOM step"
fi

sbom_loop="$(awk '
  /<<EOF/ { inloop = 1; next }
  inloop && /^[[:space:]]*EOF$/ { exit }
  inloop { sub(/^[[:space:]]+/, ""); if ($0 != "") print }
' <<<"$sbom_block")"
if [[ -z "$sbom_loop" ]]; then
  bad "docker-publish has no SBOM digest loop"
fi
loop_services="$(awk '{print $1}' <<<"$sbom_loop" | sed '/^$/d' | sort)"

missing_sbom=()
for service in $publish_services; do
  grep -Fxq "$service" <<<"$loop_services" ||
    missing_sbom+=("${service} is missing from the SBOM loop")
done
if (( ${#missing_sbom[@]} == 0 )); then
  pass "the SBOM loop contains every push job"
else
  bad "the SBOM loop is incomplete: ${missing_sbom[*]}"
fi

# Every loop entry must be a published image: a service in the loop with no
# push-* job asks for a digest nothing produces, which is the same defect from
# the other side.
sbom_needs="$(needs_tokens "$DOCKER" sbom-images | sort)"
orphan_sbom=()
extra_sbom=()
while read -r service; do
  [[ -n "$service" ]] || continue
  grep -Fxq "push-${service}" <<<"$sbom_needs" ||
    orphan_sbom+=("the SBOM loop generates ${service} but no push-${service} job produces it")
done <<<"$loop_services"
for service in $publish_services; do
  grep -Fxq "push-${service}" <<<"$sbom_needs" ||
    extra_sbom+=("push-${service}")
done
if (( ${#orphan_sbom[@]} == 0 && ${#extra_sbom[@]} == 0 )); then
  pass "the SBOM job depends on exactly the push jobs its loop generates for"
else
  bad "SBOM job/push-job mismatch: ${orphan_sbom[*]} ${extra_sbom[*]}"
fi

# The loop line, the env var it reads, and the output it binds must name the same
# service. Names alone are not enough: `console ${CONSOLE_DIGEST}` passing while
# CONSOLE_DIGEST reads needs.push-relay.outputs.digest binds the wrong document.
unbound_digest=()
while read -r line; do
  [[ -n "$line" ]] || continue
  service="${line%% *}"
  var="${line##* }"
  var="${var#\$\{}"
  var="${var%\}}"
  grep -Fq -- "${var}: \${{ needs.push-${service}.outputs.digest }}" <<<"$sbom_block" ||
    unbound_digest+=("${service}: ${var} is not needs.push-${service}.outputs.digest")
done <<<"$sbom_loop"
if (( ${#unbound_digest[@]} == 0 )); then
  pass "each SBOM loop entry binds its own push job's digest"
else
  bad "the SBOM job binds the wrong digest: ${unbound_digest[*]}"
fi

if grep -Fq 'SPDXRef-DocumentRoot' <<<"$sbom_block"; then
  pass "each SBOM is asserted to name the digest it describes"
else
  bad "the SBOM job does not bind a document to its image digest"
fi
if grep -Fq 'sboms/*.sbom.spdx.json' <<<"$manifest_block"; then
  pass "tagged release uploads the per-image SBOMs"
else
  bad "tagged release does not upload the per-image SBOMs"
fi

# --- copied image inputs are triggers --------------------------------------
# A file copied into an image build must trigger that build. Devin's finding: the
# console Dockerfile copies the root workspace config, but an .npmrc-only change
# matched no docker-publish path entry, and after merge the detector left
# run_docker false, so the publish skipped and :latest kept the previous install
# layout while the merged source used the new one. The lists below are derived
# from the Dockerfiles so a COPY line that grows a file fails here instead of
# being found after a release.
# The terminator accepts a digit in the key: the top-level keys are not all
# `^[a-z]+$` — `v1:` is followed by no such key, so a block read that stops on
# `^[a-z]+:$` ran past `v1:` and swallowed it into whichever block came before.
filter_block() {
  local file="$1" key="$2"
  awk -v k="${key}:" '$0 == k { f = 1 } f && /^[a-z0-9_-]+:$/ && $0 != k { exit } f { print }' "$file"
}
FILTERS="$ROOT/.github/path-filters.yml"
# One line per input the console build copies but no trigger names, across the
# three lists a copied file has to appear in. Split out of the caller so the
# fixture below can be run against filters that are missing a name on purpose:
# an assertion nobody has seen fail is not known to work.
console_trigger_gaps() {
  local dockerfile="$1" workflow="$2" filters="$3" input
  while read -r input; do
    [[ -n "$input" ]] || continue
    grep -Fq -- "'${input}'" "$workflow" ||
      printf '%s is not in the Docker Publish PR filter\n' "$input"
    grep -Fq -- "- '${input}'" <<<"$(filter_block "$filters" docker)" ||
      printf '%s does not set run_docker\n' "$input"
    grep -Fq -- "- '${input}'" <<<"$(filter_block "$filters" console)" ||
      printf '%s does not run the console-quality gate\n' "$input"
  done <<<"$(root_copy_sources "$dockerfile")"
}

mapfile -t missing_console_inputs < <(
  console_trigger_gaps "$ROOT/services/console/Dockerfile" "$DOCKER" "$FILTERS"
)
if (( ${#missing_console_inputs[@]} == 0 )); then
  pass "every root file the console Dockerfile copies is a trigger for its build"
else
  bad "console image inputs with no trigger: ${missing_console_inputs[*]}"
fi

# Fixture: one COPY continued onto a second line, one stage-sourced COPY, one COPY
# behind a --chown/--chmod prefix, and one JSON-form COPY. The expected set is
# asserted exactly, so a matcher that reads only the first line, treats a stage
# source as a repository input, or skips the JSON form fails here.
fixture_dir="$(mktemp -d)"
trap 'rm -rf "$fixture_dir"' EXIT
fixture_dockerfile="$fixture_dir/Dockerfile"
cat >"$fixture_dockerfile" <<'EOF'
FROM node AS build
COPY package.json \
     .npmrc ./
COPY --from=build go.mod ./
COPY --chown=10001:10001 --chmod=600 pnpm-workspace.yaml ./
COPY ["pnpm-lock.yaml", "./"]
EOF
if [[ "$(root_copy_sources "$fixture_dockerfile" | sort | tr '\n' ' ')" == \
  ".npmrc package.json pnpm-lock.yaml pnpm-workspace.yaml " ]]; then
  pass "the COPY matcher reads continuations, JSON form, and skips --from"
else
  bad "the COPY matcher read '$(root_copy_sources "$fixture_dockerfile" | tr '\n' ' ')': a continued, JSON-form, stage or prefixed source is misparsed"
fi

# The same fixture with every name present in every list: the assertion must
# report nothing. Then drop all but package.json and it must report the rest —
# the control is what proves the failure is the omission, not the fixture.
fixture_workflow="$fixture_dir/workflow.yml"
fixture_filters="$fixture_dir/filters.yml"
write_fixture_lists() {
  {
    printf "on:\n  pull_request:\n    paths:\n"
    printf "      - '%s'\n" "$@"
  } >"$fixture_workflow"
  {
    printf 'docker:\n'
    printf "  - '%s'\n" "$@"
    printf 'console:\n'
    printf "  - '%s'\n" "$@"
  } >"$fixture_filters"
}
write_fixture_lists package.json .npmrc pnpm-workspace.yaml pnpm-lock.yaml
if [[ -z "$(console_trigger_gaps "$fixture_dockerfile" "$fixture_workflow" "$fixture_filters")" ]]; then
  pass "a continued COPY source that every list names is not reported"
else
  bad "the trigger check reports a fully named continued COPY source"
fi
write_fixture_lists package.json
fixture_gaps="$(console_trigger_gaps "$fixture_dockerfile" "$fixture_workflow" "$fixture_filters")"
if grep -Fq '.npmrc does not set run_docker' <<<"$fixture_gaps" &&
  grep -Fq 'pnpm-workspace.yaml does not run the console-quality gate' <<<"$fixture_gaps"; then
  pass "a continued COPY source with no trigger fails the assertion"
else
  bad "the trigger check passed a continued COPY source with no trigger: ${fixture_gaps:-<no gap reported>}"
fi

# Release verifier scripts drive the repo-guards regression step and the tag
# release workflows. The python filter already matches infra/scripts/**; keep
# explicit entries so a later rewrite that narrows the wildcard cannot silently
# drop the scripts' trigger coverage.
release_verifier_paths=(
  infra/scripts/verify-release-images.sh
  infra/scripts/test_verify_release_images.sh
  infra/scripts/verify-release-sbom.sh
  infra/scripts/test_verify_release_sbom.sh
  infra/scripts/append-release-exclusions.sh
  infra/scripts/test_append_release_exclusions.sh
)
release_filter_gaps() {
  local filters="$1" path
  local python_block
  python_block="$(filter_block "$filters" python | active_lines)"
  for path in "${release_verifier_paths[@]}"; do
    grep -Fq -- "- '${path}'" <<<"$python_block" || printf '%s\n' "$path"
  done
  return 0
}
mapfile -t release_filter_missing < <(release_filter_gaps "$FILTERS")
if (( ${#release_filter_missing[@]} == 0 )); then
  pass "release verifier and exclusion tooling scripts are explicit python-filter triggers"
else
  bad "release verifier and exclusion tooling scripts missing from the python filter: ${release_filter_missing[*]}"
fi
grep -Fv "  - 'infra/scripts/test_verify_release_sbom.sh'" "$FILTERS" >"$fixture_dir/release-filters-missing.yml"
release_filter_dropped="$(release_filter_gaps "$fixture_dir/release-filters-missing.yml")"
if [[ "$release_filter_dropped" == "infra/scripts/test_verify_release_sbom.sh" ]]; then
  pass "dropping a release verifier path fails the filter trigger check"
else
  bad "dropping test_verify_release_sbom.sh from path filters was not reported: ${release_filter_dropped:-<nothing reported>}"
fi
sed "s|^  - 'infra/scripts/test_verify_release_sbom.sh'|  # - 'infra/scripts/test_verify_release_sbom.sh'|" \
  "$FILTERS" >"$fixture_dir/release-filters-commented.yml"
release_filter_commented="$(release_filter_gaps "$fixture_dir/release-filters-commented.yml")"
if [[ "$release_filter_commented" == "infra/scripts/test_verify_release_sbom.sh" ]]; then
  pass "commenting a release verifier path does not satisfy the filter trigger check"
else
  bad "commented-out test_verify_release_sbom.sh path was accepted: ${release_filter_commented:-<nothing reported>}"
fi

# Commented-out workflow configuration must not satisfy the release-verifier guards.
awk '
  /verify-release-images\.sh/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    in_cmd = 1
    next
  }
  in_cmd && /^[[:space:]]+--/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    next
  }
  { in_cmd = 0; print }
' "$release_docker" >"$fixture_dir/release-docker-commented.yml"
release_image_commented="$(release_image_verify_gaps "$fixture_dir/release-docker-commented.yml")"
if grep -Fq 'verify-release-images.sh is not active' <<<"$release_image_commented" &&
  grep -Fq 'cosign installer is missing or does not precede the image verifier' <<<"$release_image_commented" &&
  grep -Fq 'image verifier is missing --tag "$TAG"' <<<"$release_image_commented"; then
  pass "commented-out image verifier command and continuation lines fail the guard"
else
  bad "commented-out image verifier was accepted: ${release_image_commented:-<nothing reported>}"
fi

awk '
  /verify-release-sbom\.sh/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    in_cmd = 1
    next
  }
  in_cmd && /^[[:space:]]+--/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    next
  }
  { in_cmd = 0; print }
' "$release_wf" >"$fixture_dir/release-sbom-commented.yml"
release_sbom_commented="$(release_sbom_verify_gaps "$fixture_dir/release-sbom-commented.yml")"
if grep -Fq 'cosign installer is missing or does not precede the SBOM verifier' <<<"$release_sbom_commented" &&
  grep -Fq 'SBOM verifier is missing --tag "$TAG"' <<<"$release_sbom_commented" &&
  grep -Fq 'SBOM verifier is missing --ref "$REF"' <<<"$release_sbom_commented" &&
  grep -Fq 'SBOM verifier is missing --file input' <<<"$release_sbom_commented" &&
  grep -Fq 'SBOM verifier is missing --bundle input' <<<"$release_sbom_commented"; then
  pass "commented-out SBOM verifier command and continuation lines fail the guard"
else
  bad "commented-out SBOM verifier was accepted: ${release_sbom_commented:-<nothing reported>}"
fi

awk '
  /cosign sign-blob --yes sbom\.spdx\.json/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    in_cmd = 1
    next
  }
  in_cmd && /^[[:space:]]+--bundle sbom\.spdx\.json\.sigstore/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    next
  }
  { in_cmd = 0; print }
' "$release_wf" >"$fixture_dir/release-sbom-signing-commented.yml"
release_signing_commented="$(release_sbom_signing_gaps "$fixture_dir/release-sbom-signing-commented.yml")"
if grep -Fq 'cosign sign-blob is not active' <<<"$release_signing_commented" &&
  grep -Fq 'cosign sign-blob is missing the SBOM bundle output' <<<"$release_signing_commented"; then
  pass "commented-out SBOM signing command and bundle output fail the guard"
else
  bad "commented-out SBOM signing command was accepted: ${release_signing_commented:-<nothing reported>}"
fi

awk '
  /append-release-exclusions\.sh/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    in_cmd = 1
    next
  }
  in_cmd && /^[[:space:]]+--/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    next
  }
  { in_cmd = 0; print }
' "$release_wf" >"$fixture_dir/release-exclusions-commented.yml"
release_exclusions_commented="$(release_exclusions_gaps "$fixture_dir/release-exclusions-commented.yml")"
if grep -Fq 'append-release-exclusions.sh is not active' <<<"$release_exclusions_commented" &&
  grep -Fq 'append-release-exclusions is missing --tag "$TAG"' <<<"$release_exclusions_commented" &&
  grep -Fq 'append-release-exclusions is missing --repo "$REPO"' <<<"$release_exclusions_commented"; then
  pass "commented-out release-exclusion append command fails the guard"
else
  bad "commented-out release-exclusion append command was accepted: ${release_exclusions_commented:-<nothing reported>}"
fi

awk '
  /bash infra\/scripts\/test_verify_release_sbom\.sh/ {
    match($0, /^[[:space:]]*/)
    printf "%s# %s\n", substr($0, 1, RLENGTH), substr($0, RLENGTH + 1)
    next
  }
  { print }
' "$CI" >"$fixture_dir/ci-commented-release-test.yml"
repo_guards_commented="$(repo_guards_release_test_gaps "$fixture_dir/ci-commented-release-test.yml")"
if [[ "$repo_guards_commented" == "test_verify_release_sbom.sh" ]]; then
  pass "commenting out a release verifier regression step fails the repo-guards check"
else
  bad "commented-out release verifier regression step was accepted: ${repo_guards_commented:-<nothing reported>}"
fi

sed "s/cosign-release: 'v3.1.7'/cosign-release: 'v3.1.2'/" \
  "$release_docker" >"$fixture_dir/release-docker-old-cosign.yml"
release_old_cosign="$(release_image_verify_gaps "$fixture_dir/release-docker-old-cosign.yml")"
if grep -Fq 'below v3.1.3' <<<"$release_old_cosign"; then
  pass "a cosign-release below the GHSA-fx35-mq7g-6g98 patch floor fails the guard"
else
  bad "an unpatched cosign-release was accepted: ${release_old_cosign:-<nothing reported>}"
fi
sed "s/cosign-release: 'v3.1.7'/# cosign-release: 'v3.1.7'/" \
  "$release_docker" >"$fixture_dir/release-docker-commented-cosign.yml"
release_commented_cosign="$(release_image_verify_gaps "$fixture_dir/release-docker-commented-cosign.yml")"
if grep -Fq 'cosign-release is not pinned explicitly' <<<"$release_commented_cosign"; then
  pass "commenting out the explicit cosign-release pin fails the guard"
else
  bad "commented-out cosign-release pin was accepted: ${release_commented_cosign:-<nothing reported>}"
fi

# --- wildcard COPY sources resolve against the build context ----------------
# `COPY *.json /app/` names a set of files, not a path. The guard below resolves every
# COPY source, so a pattern is expanded here and each match becomes a build input the
# v1 assertion judges — but a pattern the tree cannot satisfy must be reported, because
# an input this guard cannot enumerate is a hole rather than a pass. The sweep is over
# every Dockerfile in services/ and infra/, not just the profile's, so a wildcard is
# visible wherever it appears, and each Dockerfile's patterns are resolved against the
# context that Dockerfile builds from (see the build-context section above) rather
# than against the repository root.

# A context that is not a directory would make the sweep check nothing, and a map
# that never produces a non-root context would leave the per-image resolution
# untested on the real tree.
context_failures=()
non_root_contexts=()
for dockerfile in "${all_dockerfiles[@]}"; do
  context="$(dockerfile_context "$dockerfile")"
  if [[ ! -d "$ROOT/${context}" ]]; then
    context_failures+=("$dockerfile resolves to ${context}, which is not a directory")
  elif [[ "$context" != '.' ]]; then
    non_root_contexts+=("$dockerfile builds from $context")
  fi
done
if (( ${#context_failures[@]} == 0 )); then
  pass "every one of ${#all_dockerfiles[@]} Dockerfiles resolves to an existing build context"
else
  bad "build contexts that do not exist: ${context_failures[*]}"
fi
if (( ${#non_root_contexts[@]} > 0 )); then
  pass "a non-root build context is resolved per image: ${non_root_contexts[*]}"
else
  bad "no Dockerfile resolved to a non-root context: the context map is not reading the compose file"
fi

# The map is keyed by repository-relative path and the sweep is handed both that form
# and an absolute one. A key that does not agree with the lookup is a silent miss:
# dockerfile_context falls back to dirname, copy_source_paths prefixes ROOT to it, and
# the sweep examines $ROOT/$ROOT/... — a directory that does not exist — reporting no
# gap because it checked nothing. Both spellings are asserted here, in both directions.
context_key_failures=()
for context_key in "${!dockerfile_contexts[@]}"; do
  # A fixture registers an absolute key outside the repository; only an in-repo key
  # has a second spelling to agree with.
  [[ "$context_key" == /* ]] && continue
  context_declared="${dockerfile_contexts[$context_key]}"
  for context_spelling in "$context_key" "$ROOT/$context_key"; do
    context_resolved="$(dockerfile_context "$context_spelling")"
    [[ "$context_resolved" == "$context_declared" ]] ||
      context_key_failures+=("$context_spelling resolves to ${context_resolved}, the map registers ${context_declared}")
  done
done
if (( ${#context_key_failures[@]} == 0 )); then
  pass "every registered Dockerfile resolves to its declared context from either spelling"
else
  bad "a registered Dockerfile resolves to a different context than the map declares: ${context_key_failures[*]}"
fi

# Every Dockerfile the sweep visits must resolve a context that is repository-relative,
# exists, and does not carry the repository root a second time. A registered Dockerfile
# must resolve to the declared context from either spelling; one with no declared build
# path falls back to its own directory and is named here, so the fallback is visible
# instead of silent. This is the assertion the absolute key could not survive: the
# sweep resolved the Postgres image to an absolute directory and every other image to
# $ROOT/<dirname> of a path that was already absolute.
resolved_context_failures=()
undeclared_contexts=()
for dockerfile in "${all_dockerfiles[@]}"; do
  context="$(dockerfile_context "$dockerfile")"
  context_key="$(dockerfile_key "$dockerfile")"
  context_by_absolute="$(dockerfile_context "$ROOT/$dockerfile")"
  if [[ "$context" == /* || "$context" == *"$ROOT"* ]]; then
    resolved_context_failures+=("$dockerfile resolves to ${context}: absolute, or carrying the repository root")
  elif [[ ! -d "$ROOT/${context}" ]]; then
    resolved_context_failures+=("$dockerfile resolves to ${context}, which is not a directory under the repository root")
  elif [[ "$context_by_absolute" != "$context" ]]; then
    resolved_context_failures+=("$dockerfile resolves to ${context} by name and ${context_by_absolute} by absolute path")
  elif [[ -n "${dockerfile_contexts[$context_key]-}" && "$context" != "${dockerfile_contexts[$context_key]}" ]]; then
    resolved_context_failures+=("$dockerfile resolves to ${context}, the map registers ${dockerfile_contexts[$context_key]}")
  elif [[ -z "${dockerfile_contexts[$context_key]-}" ]]; then
    undeclared_contexts+=("$dockerfile (${context})")
  fi
done
if (( ${#resolved_context_failures[@]} == 0 )); then
  pass "the sweep resolves a repository-relative, existing build context for all ${#all_dockerfiles[@]} Dockerfiles"
else
  bad "the sweep does not resolve a usable build context: ${resolved_context_failures[*]}"
fi
if (( ${#undeclared_contexts[@]} > 0 )); then
  pass "Dockerfiles with no declared build path fall back to their own directory: ${undeclared_contexts[*]}"
fi

# Wildcard gaps for a list of Dockerfiles, each resolved against its own build
# context. This is the only place the sweep is wired, so the fixture below drives the
# same call site rather than a copy of it: a sweep that dropped the context would
# resolve every pattern against the root and the fixture would see it. The context is
# resolved from the path as given — dockerfile_context folds it to the map key — and
# only the read path is made absolute, so a caller's spelling cannot change the answer.
sweep_pattern_gaps() {
  local dockerfile context
  for dockerfile in "$@"; do
    context="$(dockerfile_context "$dockerfile")"
    case "$dockerfile" in
      /*) ;;
      *) dockerfile="$ROOT/$dockerfile" ;;
    esac
    copy_pattern_gaps "$dockerfile" "$context"
  done
}
mapfile -t pattern_gap_list < <(sweep_pattern_gaps "${all_dockerfiles[@]}")
if (( ${#pattern_gap_list[@]} == 0 )); then
  pass "every wildcard COPY source across ${#all_dockerfiles[@]} Dockerfiles resolves to at least one file in its own build context"
else
  bad "unresolvable COPY sources: ${pattern_gap_list[*]}"
fi

# The fixture proves both halves the real sweep cannot: a matching pattern contributes
# every match instead of the literal path, and a pattern that matches nothing is named
# with its Dockerfile instead of silently contributing no input.
glob_dockerfile="$fixture_dir/glob.Dockerfile"
cat >"$glob_dockerfile" <<'EOF'
FROM alpine
COPY services/*/Dockerfile /out/
COPY site/package.json ./
EOF
glob_sources="$(copy_sources "$glob_dockerfile")"
if grep -Fxq 'services/console/Dockerfile' <<<"$glob_sources" &&
  grep -Fxq 'services/proxy/Dockerfile' <<<"$glob_sources" &&
  grep -Fxq 'site/package.json' <<<"$glob_sources" &&
  ! grep -Fq '*' <<<"$glob_sources"; then
  pass "a wildcard COPY source expands to every match and a literal source is unchanged"
else
  bad "the COPY resolver read '$(tr '\n' ' ' <<<"$glob_sources")': a wildcard source did not expand to its matches"
fi
if [[ -z "$(copy_pattern_gaps "$glob_dockerfile")" ]]; then
  pass "a wildcard COPY source with matches is not reported as unresolved"
else
  bad "a wildcard COPY source with matches was reported as unresolved: $(copy_pattern_gaps "$glob_dockerfile")"
fi

unmatched_dockerfile="$fixture_dir/unmatched.Dockerfile"
cat >"$unmatched_dockerfile" <<'EOF'
FROM alpine
COPY nowhere/*.json /out/
EOF
unmatched_gaps="$(copy_pattern_gaps "$unmatched_dockerfile")"
if [[ "$unmatched_gaps" == \
  "COPY source 'nowhere/*.json' in ${unmatched_dockerfile#"$ROOT"/} (build context .) matches no file" ]]; then
  pass "a wildcard COPY source that matches nothing is named with its pattern, Dockerfile and context"
else
  bad "an unmatched wildcard COPY source was not reported cleanly: ${unmatched_gaps:-<nothing reported>}"
fi

# A bracket expression is Docker pattern syntax, not punctuation: `COPY
# services/console/Dockerfil[e] /out/` copies services/console/Dockerfile. The
# tokenizer used to rewrite `[`, `]`, `"` and `,` to spaces, so the source became two
# tokens — `services/console/Dockerfil` and `e` — and neither is a file: the sweep
# resolved nothing and reported no gap. Both the shell and the JSON form are checked,
# because each reaches the tokenizer by a different path.
bracket_dockerfile="$fixture_dir/bracket.Dockerfile"
cat >"$bracket_dockerfile" <<'EOF'
FROM alpine
COPY services/console/Dockerfil[e] /out/
COPY ["services/proxy/Dockerfil[e]", "/out/"]
EOF
bracket_sources="$(copy_sources "$bracket_dockerfile")"
if [[ "$(sort <<<"$bracket_sources" | tr '\n' ' ')" == \
  "services/console/Dockerfile services/proxy/Dockerfile " ]]; then
  pass "a bracket expression in a COPY source survives tokenisation and resolves to its file"
else
  bad "a bracket expression in a COPY source was mangled into '$(tr '\n' ' ' <<<"$bracket_sources")'"
fi
if [[ -z "$(copy_pattern_gaps "$bracket_dockerfile")" ]]; then
  pass "a bracket-expression COPY source with a match is not reported as unresolved"
else
  bad "a bracket-expression COPY source was reported as unresolved: $(copy_pattern_gaps "$bracket_dockerfile")"
fi

# Docker applies the pattern to the directory listing, so a leading dot is not
# special: `COPY config/*.json` copies config/.defaults.json as well as
# config/settings.json. `compgen -G` without `dotglob` emitted only the second, which
# is a build input with no trigger. The control below runs the pre-fix expansion on
# the same fixture, so the assertion is known to be about the dotglob and not about
# the fixture. `expand_copy_glob` is the only place the expansion happens;
# `copy_source_paths` delegates to it.
dotfile_dir="$fixture_dir/dotfiles"
mkdir -p "$dotfile_dir/config"
printf '{}\n' >"$dotfile_dir/config/settings.json"
printf '{}\n' >"$dotfile_dir/config/.defaults.json"
dotfile_matches="$(expand_copy_glob "$dotfile_dir" 'config/*.json')"
if [[ "$(sort <<<"$dotfile_matches" | tr '\n' ' ')" == \
  "config/.defaults.json config/settings.json " ]]; then
  pass "a wildcard COPY source expands to a dotfile, as Docker does"
else
  bad "a wildcard COPY source did not expand to a dotfile: '$(tr '\n' ' ' <<<"$dotfile_matches")'"
fi
plain_matches="$( cd "$dotfile_dir" && compgen -G 'config/*.json' || true )"
if [[ "$(grep -c . <<<"$plain_matches")" == 1 ]]; then
  pass "the control shows the pre-fix expansion on that fixture omits the dotfile"
else
  bad "the dotfile control did not reproduce the old behaviour: '$(tr '\n' ' ' <<<"$plain_matches")'"
fi
# Filename expansion replaced `compgen -G`, so the rewrite must not inherit the other
# half of the old behaviour: an unmatched pattern must contribute nothing rather than
# the literal pattern, which would become a false build input. `nullglob` is what
# makes that true, and the control below runs the same expansion without it so the
# assertion is known to be about the option and not about the fixture.
no_match="$(expand_copy_glob "$dotfile_dir" 'absent/*.json')"
plain_no_match="$( cd "$dotfile_dir" && shopt -s dotglob && IFS= && printf '%s\n' absent/*.json )"
if [[ -z "$no_match" && "$plain_no_match" == 'absent/*.json' ]]; then
  pass "a wildcard COPY source that matches nothing expands to nothing, not to the literal pattern"
else
  bad "an unmatched wildcard COPY source expanded to '${no_match:-<nothing>}' (control: '${plain_no_match}')"
fi

# A pattern resolves against the Dockerfile's own build context. The profile's
# Postgres image is the one image in the tree that does not build from the root, so it
# is the case that separates the two readings: against its context, `Dockerfil*`
# matches the Dockerfile and `*.yml` matches nothing; against the root, `Dockerfil*`
# matches nothing (a false gap that would have failed the suite) and `*.yml` matches
# codecov.yml (a false input, silently judged by the wrong trigger).
context_dockerfile="$fixture_dir/context.Dockerfile"
cat >"$context_dockerfile" <<'EOF'
FROM alpine
COPY Dockerfil* /out/
COPY *.yml /etc/
EOF
postgres_context="infra/compose/v1-single-node/postgres"
context_sources="$(copy_sources "$context_dockerfile" "$postgres_context")"
if [[ "$context_sources" == "${postgres_context}/Dockerfile" ]]; then
  pass "a COPY pattern resolves against the image's own build context"
else
  bad "a COPY pattern did not resolve against ${postgres_context}: '$(tr '\n' ' ' <<<"$context_sources")'"
fi
# The fixture Dockerfile is registered with the Postgres context and then run through
# the sweep the real tree uses. A sweep that passed only the Dockerfile would resolve
# both patterns against the root: `Dockerfil*` would be reported as an unmatched
# pattern and `*.yml` would match unrelated root files, so this assertion fails.
dockerfile_contexts["$(dockerfile_key "$context_dockerfile")"]="$postgres_context"
context_gaps="$(sweep_pattern_gaps "$context_dockerfile")"
if [[ "$context_gaps" == \
  "COPY source '*.yml' in ${context_dockerfile#"$ROOT"/} (build context ${postgres_context}) matches no file" ]]; then
  pass "the sweep reports an unmatched pattern with its Dockerfile and the context it used"
else
  bad "the sweep did not report an unmatched pattern with its context: ${context_gaps:-<nothing reported>}"
fi
root_sources="$(copy_sources "$context_dockerfile")"
root_gaps="$(copy_pattern_gaps "$context_dockerfile")"
if grep -Fxq 'codecov.yml' <<<"$root_sources" &&
  ! grep -Fxq "${postgres_context}/Dockerfile" <<<"$root_sources" &&
  grep -Fq "COPY source 'Dockerfil*' in ${context_dockerfile#"$ROOT"/} (build context .) matches no file" <<<"$root_gaps"; then
  pass "the control shows the root context matches unrelated root files and misses the image's own"
else
  bad "the root-context control did not reproduce the old reading: sources '$(tr '\n' ' ' <<<"$root_sources")' gaps '${root_gaps:-<none>}'"
fi

missing_publish_inputs=()
for service in $publish_services; do
  while read -r input; do
    [[ -n "$input" ]] || continue
    grep -Fq -- "'${input}'" "$DOCKER" ||
      missing_publish_inputs+=("${service}/${input} is not in the Docker Publish PR filter")
  done <<<"$(root_copy_sources "$ROOT/services/${service}/Dockerfile")"
done
if (( ${#missing_publish_inputs[@]} == 0 )); then
  pass "every root file a published image copies is a Docker Publish trigger"
else
  bad "published image inputs with no trigger: ${missing_publish_inputs[*]}"
fi

# --- every v1 profile image input is a trigger -----------------------------
# Devin, Greptile and CodeRabbit, from three directions: the `v1` filter covered
# the service and package trees but no other file an image copies, so a PR
# changing only infra/provider-capabilities/**, .npmrc or a contract record built
# a different image while run_v1 stayed false. The smoke that proves the profile
# never ran and ci-gate-compose accepted the skip.
#
# The list below is derived from the profile's Dockerfiles instead of being
# written by hand: a hand-written list loses an entry exactly once and then stays
# wrong, which is how the three findings above happened. Every tracked file under
# every copied source is checked, so `COPY packages` covers the whole tree and a
# new nested COPY is caught without touching this file. Each Dockerfile's sources are
# resolved against its own build context, which the section above derived from this
# same compose file.

# Every Dockerfile the profile builds, one `image<TAB>dockerfile<TAB>context` line each,
# with both paths repository-relative and resolved the way Compose resolves them:
# `context:` is relative to the compose file, `dockerfile:` is relative to that context,
# and a block that declares no `dockerfile:` builds `<context>/Dockerfile` — which is how
# the postgres image is built.
#
# The `dockerfile:` value used to be emitted as written. Compose resolves it against the
# context, so a block written `context: ./postgres` and `dockerfile: fixture.Dockerfile`
# produced the bare name `fixture.Dockerfile`; the caller then opened that path at the
# repository root, found nothing and skipped the image, so the inventory built to prevent
# a silently missing build input was itself short by an image that no assertion examined.
#
# The `find` is the same default rule reached from the tree instead of from the file: a
# `Dockerfile` beside a context inside the profile directory that no `build:` block names.
# It can only ever list files that exist, so its label — the context directory's name —
# never appears in a missing-Dockerfile diagnostic.
profile_dockerfiles() {
  local compose="${1:-$V1_COMPOSE}" compose_dir context_rel dockerfile image status=0
  local -a lines=()
  compose_dir="$(dirname "$compose")"
  while IFS=$'\t' read -r image context dockerfile; do
    [[ -n "$context" ]] || continue
    if ! context_rel="$(repo_relative "$compose_dir" "$context")"; then
      printf 'profile image %s declares the build context %s in %s, which is not a directory inside the repository\n' \
        "$image" "$context" "${compose#"$ROOT"/}" >&2
      status=1
      continue
    fi
    lines+=("$(printf '%s\t%s\t%s' "$image" \
      "$(normalise_relative "${context_rel}/${dockerfile:-Dockerfile}")" "${context_rel:-.}")")
  done < <(compose_build_blocks "$compose")
  while read -r dockerfile; do
    [[ -n "$dockerfile" ]] || continue
    lines+=("$(printf '%s\t%s\t%s' "$(basename "$(dirname "$ROOT/$dockerfile")")" \
      "$dockerfile" "$(dockerfile_context "$dockerfile")")")
  done < <(find "$compose_dir" -mindepth 2 -maxdepth 3 -name Dockerfile -type f 2>/dev/null |
    sed "s|^$ROOT/||")
  (( ${#lines[@]} == 0 )) || printf '%s\n' "${lines[@]}" | sort -u
  return "$status"
}

# The repository files a COPY source stands for: the file itself, or every tracked
# file beneath the directory. Tracked only — an untracked scratch file is not a CI
# input — with a filesystem fallback for a checkout without git metadata.
repo_input_files() {
  local source="$1"
  if [[ -f "$ROOT/${source}" ]]; then
    printf '%s\n' "$source"
    return 0
  fi
  [[ -d "$ROOT/${source}" ]] || return 0
  if git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
    git -C "$ROOT" ls-files -z -- "$source" | tr '\0' '\n'
  else
    ( cd "$ROOT/${source}" && find . -type f | sed 's|^\./||' | sed "s|^|${source}/|" )
  fi
}

# Every build input of every profile image, deduplicated, one repository-relative path
# per line. A declared Dockerfile the tree does not have is reported on stderr naming the
# image and the path, and the function fails: an unresolvable input is a hole in this
# assertion, so it cannot be a warning that the caller's process substitution discards
# before skipping the image.
profile_build_inputs() {
  local compose="${1:-$V1_COMPOSE}" image dockerfile context source status=0 pairs=''
  if ! pairs="$(profile_dockerfiles "$compose")"; then
    status=1
  fi
  while IFS=$'\t' read -r image dockerfile context; do
    [[ -n "$dockerfile" ]] || continue
    if [[ ! -f "$ROOT/${dockerfile}" ]]; then
      printf 'profile image %s declares Dockerfile %s, which does not exist\n' \
        "$image" "$dockerfile" >&2
      status=1
      continue
    fi
    while read -r source; do
      [[ -n "$source" ]] || continue
      repo_input_files "$source"
    done < <(copy_sources "$ROOT/${dockerfile}" "$context")
  done <<<"$pairs"
  return "$status"
}

# dorny/paths-filter matches with picomatch, where `*` and `?` stop at a `/` and
# `**` crosses segments. A bash `case` pattern is not that matcher: in `case`, `*`
# already matches `/`, so collapsing `**` to `*` made the old version accept
# `services/worker/app/x.py` for the pattern `services/*`, which picomatch rejects.
# The guard was looser than the filter it checks, so a real `services/*` entry would
# have passed here while v1-smoke skipped. The translation below is the same one
# .github/scripts/test-evaluate-memory-benchmark-gate.sh uses to check the
# memory_bench filter, kept in step with it for the shapes this file's filters use:
# a literal, `dir/**`, `dir/*.ext`, `**/name.ext`, and a bare `**`.
#
# `**` is globstar only when it is a whole segment, as in picomatch; anywhere else
# it is an ordinary `*`. Path character classes (`[0-9]`) and brace expansion are
# not used in .github/path-filters.yml; adding one needs handling here too.
glob_segment_ere() {
  local seg="$1" out="" i
  for ((i = 0; i < ${#seg}; i++)); do
    case "${seg:i:1}" in
      '*') out+='[^/]*' ;;
      '?') out+='[^/]' ;;
      '.' | '+' | '(' | ')' | '[' | ']' | '{' | '}' | '^' | '$' | '|' | "\\") out+="\\${seg:i:1}" ;;
      *) out+="${seg:i:1}" ;;
    esac
  done
  printf '%s' "$out"
}

glob_to_ere() {
  local pattern="$1" seg i need_sep=0 out=""
  local -a segs
  IFS='/' read -r -a segs <<<"$pattern"
  for ((i = 0; i < ${#segs[@]}; i++)); do
    seg="${segs[i]}"
    if [[ "$seg" == '**' ]]; then
      if (( ${#segs[@]} == 1 )); then
        out+='.+'                        # bare `**`: any path
      elif (( i == 0 )); then
        out+='(.*/)?'                    # `**/x` also matches `x`
      elif (( i + 1 == ${#segs[@]} )); then
        out+='(/.*)?'                    # `dir/**` also matches `dir` itself
      else
        out+='/(.*/)?'                   # `a/**/b` also matches `a/b`
      fi
      need_sep=0
      continue
    fi
    (( need_sep )) && out+='/'
    out+="$(glob_segment_ere "$seg")"
    need_sep=1
  done
  printf '%s' "$out"
}

# The compiled form is cached per pattern: the gap checks below ask the same
# handful of patterns about every build input, and translating one per pair costs
# more than matching the whole list.
declare -A glob_ere_cache=()
glob_matches() {
  local pattern="$1" path="$2" re
  re="${glob_ere_cache["$pattern"]-}"
  if [[ -z "$re" ]]; then
    re="^$(glob_to_ere "$pattern")\$"
    glob_ere_cache["$pattern"]="$re"
  fi
  [[ "$path" =~ $re ]]
}

filter_globs() {
  local file="$1" key="$2"
  filter_block "$file" "$key" | sed -nE "s/^  - '(.*)'\$/\\1/p"
}

# The inventory's exit status is checked here and nowhere else: `mapfile ... < <(...)`
# discards it, which is how a skipped image used to pass as a complete inventory.
v1_inventory=''
if ! v1_inventory="$(profile_build_inputs)"; then
  bad "the v1 profile image inventory is incomplete: a declared Dockerfile could not be read (diagnostic above)"
fi
mapfile -t v1_profile_inputs < <(printf '%s\n' "$v1_inventory" | sed '/^$/d' | sort -u)
if (( ${#v1_profile_inputs[@]} == 0 )); then
  bad "no build inputs were derived from the v1 profile images: the derivation is broken"
fi
# The derived build inputs, materialised once: the coverage assertion below reads this
# file, and a mutation control names a fixed inventory through the same function so
# its verdict cannot follow the tree.
v1_inputs_file="$fixture_dir/v1-inputs.txt"
printf '%s\n' "${v1_profile_inputs[@]}" >"$v1_inputs_file"

# Fixture-friendly: the input list defaults to the real one, so a doctored copy of the
# filters file below proves the assertion reports exactly the entry it lost.
v1_input_gaps() {
  local filters="$1" inventory="${2:-$v1_inputs_file}" input pattern blocked
  local -a patterns inputs
  mapfile -t patterns < <(filter_globs "$filters" v1)
  if (( ${#patterns[@]} == 0 )); then
    printf 'the v1 filter declares no patterns\n'
    return 0
  fi
  mapfile -t inputs < <(sed '/^$/d' "$inventory")
  for input in "${inputs[@]}"; do
    [[ -n "$input" ]] || continue
    blocked=1
    for pattern in "${patterns[@]}"; do
      if glob_matches "$pattern" "$input"; then
        blocked=0
        break
      fi
    done
    (( blocked )) && printf '%s is not a v1 trigger\n' "$input"
  done
  return 0
}

# The matcher itself, before it is used to judge the filter: a pattern that cannot
# reach a nested path, or one that matches anything, would make the assertion pass
# for the wrong reason. `want` is the verdict picomatch gives for the pair:
# 0 = the pattern must match, 1 = it must not.
matcher_failures=()
expect_glob() {
  local want="$1" pattern="$2" path="$3" got=1 verdict
  glob_matches "$pattern" "$path" && got=0
  [[ "$got" == "$want" ]] && return 0
  if (( want == 0 )); then verdict='does not match'; else verdict='matches'; fi
  matcher_failures+=("$pattern $verdict $path")
}

expect_glob 0 'infra/compose/v1-single-node/**' 'infra/compose/v1-single-node/postgres/Dockerfile'
expect_glob 0 'services/**' 'services/console/Dockerfile'
expect_glob 0 'infra/scripts/api-*.sh' 'infra/scripts/api-breaking.sh'
expect_glob 1 'services/**' 'infra/provider-capabilities/manifest.v1.json'
expect_glob 1 'infra/scripts/api-*.sh' 'infra/scripts/db-migrate.sh'
# `*` stops at a segment boundary; `**` crosses it. The old matcher could not tell
# this pair apart — it rewrote `**` to `*` and matched with `case`, where `*` already
# matches `/` — so it accepted services/worker/app/x.py for the pattern `services/*`,
# and would have declared the v1 filter complete for an entry a real paths-filter
# run does not match.
expect_glob 1 'services/*' 'services/worker/app/x.py'
expect_glob 0 'services/**' 'services/worker/app/x.py'
# A star in the middle position is one directory, not any depth.
expect_glob 0 'services/*/Dockerfile' 'services/worker/Dockerfile'
expect_glob 1 'services/*/Dockerfile' 'services/a/b/Dockerfile'
# A leading `**/` also matches a path with no directory in front of it: that is how
# the docs filter reaches a root-level markdown file.
expect_glob 0 '**/*.json' 'package.json'
expect_glob 0 '**/*.json' 'engineering/architecture-v2/contracts/deprecations.json'
expect_glob 1 '**/*.json' 'engineering/architecture-v2/contracts/deprecations.yml'

if (( ${#matcher_failures[@]} == 0 )); then
  pass "the filter matcher follows picomatch: literals, one segment per *, any depth per **"
else
  bad "the filter matcher misjudged: ${matcher_failures[*]}"
fi

mapfile -t v1_gaps < <(v1_input_gaps "$FILTERS")
if (( ${#v1_gaps[@]} == 0 )); then
  pass "all ${#v1_profile_inputs[@]} build inputs of the v1 profile images are v1 triggers"
else
  bad "v1 profile image inputs with no trigger: ${v1_gaps[*]}"
fi

# --- the inventory cannot drop an image whose `dockerfile:` sits under its context ---
# Compose resolves `dockerfile:` relative to `context:`, so `context: ./image` plus
# `dockerfile: fixture.Dockerfile` names a file inside the context and never one at the
# repository root. The inventory used to emit the value as written, the caller opened
# `$ROOT/fixture.Dockerfile`, found nothing and moved on with its status discarded: the
# assertion built to catch a silently missing build input reported its 2024 inputs and
# said nothing about the image it never looked at. The fixture lives in the git-ignored
# `.cache` outside the profile directory, so it can never join the real sweep.
mkdir -p "$ROOT/infra/compose/.cache"
profile_fixture_dir="$(mktemp -d "$ROOT/infra/compose/.cache/profile-inventory.XXXXXX")"
trap 'rm -rf "$fixture_dir" "$profile_fixture_dir"; rmdir "$ROOT/infra/compose/.cache" 2>/dev/null || true' EXIT
mkdir -p "$profile_fixture_dir/image"
cat >"$profile_fixture_dir/compose.yml" <<'EOF'
services:
  fixture:
    build:
      context: ./image
      dockerfile: fixture.Dockerfile
EOF
cat >"$profile_fixture_dir/image/fixture.Dockerfile" <<'EOF'
FROM alpine:3.20
COPY fixture.txt /fixture.txt
EOF
: >"$profile_fixture_dir/image/fixture.txt"
fixture_compose="$profile_fixture_dir/compose.yml"
fixture_rel="${profile_fixture_dir#"$ROOT"/}"

# The pair, resolved: the declared Dockerfile is the one under the context, not a
# root-level file of the same name.
fixture_want="$(printf 'fixture\t%s/image/fixture.Dockerfile\t%s/image' "$fixture_rel" "$fixture_rel")"
if [[ "$(profile_dockerfiles "$fixture_compose")" == "$fixture_want" ]]; then
  pass "a context plus dockerfile pair resolves to the Dockerfile inside its own context"
else
  bad "the inventory read $fixture_rel/compose.yml as '$(profile_dockerfiles "$fixture_compose" | tr '\t\n' '|;')', want the Dockerfile under its context"
fi

# The input the skipped image carried: the old resolution enumerated none of it.
if [[ "$(profile_build_inputs "$fixture_compose")" == "$fixture_rel/image/fixture.txt" ]]; then
  pass "the image's own build input is enumerated from the resolved Dockerfile"
else
  bad "the fixture image's input was not enumerated: '$(profile_build_inputs "$fixture_compose")'"
fi

# A declared Dockerfile that cannot be read fails the inventory, naming the image and the
# path. The old code printed one line on stderr and exited 0, and nothing consumed that
# status, so the omission read as a pass.
rm -f "$profile_fixture_dir/image/fixture.Dockerfile"
if fixture_failure="$(profile_build_inputs "$fixture_compose" 2>&1 >/dev/null)"; then
  bad "a declared Dockerfile that does not exist did not fail the inventory"
elif [[ "$fixture_failure" == \
  "profile image fixture declares Dockerfile ${fixture_rel}/image/fixture.Dockerfile, which does not exist" ]]; then
  pass "a declared Dockerfile that does not exist fails the inventory, naming the image and the path"
else
  bad "the missing-Dockerfile failure named the wrong thing: '$fixture_failure'"
fi

# Removing one copied directory from the filter must fail the assertion and name its
# inputs. The exact-equality comparison is the control: a doctored filter that was
# still reported clean would mean the assertion never ran.
#
# This control's inventory is fixed, not derived: the verdict of a mutation must not
# follow whichever files happen to be tracked under that directory, or a file added
# there would rewrite what "naming only its input" means and the control would measure
# the tree instead of the filter. The coverage assertion above still runs the real
# derived inventory, so a new tracked file under a copied directory is still caught.
capability_inventory="$fixture_dir/fixed-provider-capabilities.txt"
printf '%s\n' \
  'infra/provider-capabilities/manifest.v1.json' \
  'infra/provider-capabilities/extra/provider.v2.json' >"$capability_inventory"
v1_fixture_filters="$fixture_dir/v1-filters.yml"
grep -Fv "  - 'infra/provider-capabilities/**'" "$FILTERS" >"$v1_fixture_filters"
expected_capability_gaps="$(printf '%s\n' \
  'infra/provider-capabilities/manifest.v1.json is not a v1 trigger' \
  'infra/provider-capabilities/extra/provider.v2.json is not a v1 trigger')"
if [[ "$(v1_input_gaps "$v1_fixture_filters" "$capability_inventory")" == \
  "$expected_capability_gaps" ]]; then
  pass "dropping a copied directory from the v1 filter fails the assertion, naming only its inputs"
else
  bad "dropping infra/provider-capabilities/** from the v1 filter did not fail the assertion cleanly: $(v1_input_gaps "$v1_fixture_filters" "$capability_inventory")"
fi
grep -Fv "  - 'site/package.json'" "$FILTERS" >"$v1_fixture_filters"
if [[ "$(v1_input_gaps "$v1_fixture_filters")" == 'site/package.json is not a v1 trigger' ]]; then
  pass "dropping a single copied file from the v1 filter fails the assertion, naming only that file"
else
  bad "dropping site/package.json from the v1 filter did not fail the assertion cleanly: $(v1_input_gaps "$v1_fixture_filters")"
fi

# A file reached through a wildcard COPY source is judged by the filter like any other
# input: the input that glob produced must be reported when the pattern covering it is
# dropped, so a pattern that expands to an uncovered file cannot pass as "no gap".
glob_inventory="$fixture_dir/glob-inputs.txt"
glob_fixture_filters="$fixture_dir/glob-filters.yml"
copy_sources "$glob_dockerfile" | grep -Fx 'services/console/Dockerfile' >"$glob_inventory" || true
grep -Fv "  - 'services/**'" "$FILTERS" >"$glob_fixture_filters"
if [[ "$(v1_input_gaps "$glob_fixture_filters" "$glob_inventory")" == \
  'services/console/Dockerfile is not a v1 trigger' ]]; then
  pass "an input reached through a wildcard COPY source is asserted against the v1 filter"
else
  bad "a wildcard-derived input was not checked against the v1 filter: $(v1_input_gaps "$glob_fixture_filters" "$glob_inventory")"
fi

# --- .dockerignore is a build input of every image -------------------------
# Every image in this repository builds from the repository root: `context: .` in
# docker-publish.yml, `../../..` in infra/compose/v1-single-node/compose.yml and in
# infra/compose/bundles/memory-context.yml. Docker reads the .dockerignore at the
# root of that context, so editing it changes what every one of those builds may
# copy. It matched no filter, so a PR editing only this file built a different
# image while run_docker, run_v1 and run_compose all stayed false: the publish
# skipped, and v1-smoke and bundle-smoke reported a skip that the aggregates accept.
# A filter that deliberately keeps it out would have to keep it out of every build
# context as well, which the shared root context does not allow.
image_filters=(docker v1 compose)
dockerignore_gaps() {
  local filters="$1" key pattern covered
  for key in "${image_filters[@]}"; do
    covered=0
    while IFS= read -r pattern; do
      [[ -n "$pattern" ]] || continue
      if glob_matches "$pattern" '.dockerignore'; then
        covered=1
        break
      fi
    done < <(filter_globs "$filters" "$key")
    (( covered )) || printf '.dockerignore is not a %s trigger\n' "$key"
  done
  return 0
}

mapfile -t dockerignore_missing < <(dockerignore_gaps "$FILTERS")
if (( ${#dockerignore_missing[@]} == 0 )); then
  pass ".dockerignore is a trigger for every image build (${image_filters[*]})"
else
  bad "a .dockerignore-only change does not run an image build: ${dockerignore_missing[*]}"
fi

# The control: the same check against a filter with the entry removed must name every
# filter it lost. Without it the assertion above could be passing because the matcher
# matches everything, which is the defect the matcher fixtures guard against.
#
# The control filter is synthetic and carries known patterns, so its verdict cannot
# depend on which patterns the repository's own docker, v1 and compose lists happen to
# hold: a change to the real lists could otherwise make this deletion pass or fail for
# a reason that has nothing to do with the deletion. The check above still runs against
# the real filter; this one proves only that the deletion is visible.
synthetic_image_filters="$fixture_dir/synthetic-image-filters.yml"
cat >"$synthetic_image_filters" <<'EOF'
docker:
  - 'services/**'
  - '.npmrc'
  - '.dockerignore'
v1:
  - 'packages/**'
  - 'go.mod'
  - '.dockerignore'
compose:
  - 'infra/compose/**'
  - '.dockerignore'
EOF
if [[ -z "$(dockerignore_gaps "$synthetic_image_filters")" ]]; then
  pass "the synthetic image filters cover .dockerignore for every image build"
else
  bad "the synthetic image filter control does not cover .dockerignore: $(dockerignore_gaps "$synthetic_image_filters")"
fi
grep -Fv "  - '.dockerignore'" "$synthetic_image_filters" >"$v1_fixture_filters"
dockerignore_dropped="$(dockerignore_gaps "$v1_fixture_filters")"
drop_reported=1
for key in "${image_filters[@]}"; do
  grep -Fxq ".dockerignore is not a ${key} trigger" <<<"$dockerignore_dropped" || drop_reported=0
done
if (( drop_reported )); then
  pass "dropping .dockerignore fails the trigger check for each of the ${#image_filters[@]} image builds"
else
  bad "dropping .dockerignore did not fail the trigger check cleanly: ${dockerignore_dropped:-<nothing reported>}"
fi

# --- declared vs live required contexts ------------------------------------
# P1-25: check-required-ci-gates.sh compares .github/branch-protection-main.json to
# the rule GitHub actually enforces. That rule is not readable without repository
# admin, so the comparison is driven through IBEX_LIVE_REQUIRED_CONTEXTS here: an
# assertion nobody has seen fail is not known to work.
REQUIRED_GATES="$ROOT/.github/scripts/check-required-ci-gates.sh"
# The exact prefix the live-gate guard prints, once per declared context the branch
# rule does not enforce. Six assertions below read that line and one compares it
# verbatim, so the wording is defined once: a guard that renames the prefix then
# breaks one line instead of leaving stale copies grepping for text nobody prints.
DECLARED_NOT_ENFORCED_PREFIX='Declared but NOT enforced by the live main branch rule:'
mapfile -t declared_contexts < <(
  jq -r '.required_status_checks.checks[].context' "$ROOT/.github/branch-protection-main.json"
)
declared_list="$(IFS=,; printf '%s' "${declared_contexts[*]}")"
if IBEX_LIVE_REQUIRED_CONTEXTS="$declared_list" bash "$REQUIRED_GATES" >/dev/null 2>&1; then
  pass "the live-context comparison passes when every declared context is enforced"
else
  bad "the live-context comparison fails when every declared context is enforced"
fi

# The five contexts the live rule enforced when this row was written. The four
# missing ones must be named, or the failure does not say what to apply.
enforced_subset="gitleaks,semantic-pr-title,ci-gate-repo,ci-gate-go,ci-gate-security"
gate_rc=0
gate_out="$(IBEX_LIVE_REQUIRED_CONTEXTS="$enforced_subset" bash "$REQUIRED_GATES" 2>&1)" || gate_rc=$?
# Read the failure line itself: the structural output prints every declared context,
# so a bare grep for a name would match a passing run too.
unenforced_line="$(grep -F "$DECLARED_NOT_ENFORCED_PREFIX" <<<"$gate_out" || true)"
if (( gate_rc == 0 )); then
  bad "the live-context comparison passed a declared context the live rule does not enforce"
elif [[ -z "$unenforced_line" ]]; then
  bad "the live-context comparison failed without naming the unenforced contexts: $gate_out"
else
  missing_names=0
  for context in ci-gate-site ci-gate-python ci-gate-memory-benchmark ci-gate-semgrep; do
    grep -Fq "$context" <<<"$unenforced_line" || missing_names=1
  done
  if (( missing_names == 0 )); then
    pass "the live-context comparison fails and names every declared-but-unenforced context"
  else
    bad "the live-context comparison did not name every missing context: $unenforced_line"
  fi
fi

# A readable live rule that reports zero checks is a successful read of an empty
# list, not an unreadable rule. The old `&& [[ -n "$live" ]]` normalised it away,
# printed "could not read" and exited 0 while every declared context was
# unenforced; the two facts need different exits.
empty_rc=0
empty_out="$(IBEX_LIVE_REQUIRED_CONTEXTS="," bash "$REQUIRED_GATES" 2>&1)" || empty_rc=$?
empty_line="$(grep -F "$DECLARED_NOT_ENFORCED_PREFIX" <<<"$empty_out" || true)"
empty_unnamed=0
for context in "${declared_contexts[@]}"; do
  grep -Fq "$context" <<<"$empty_line" || empty_unnamed=1
done
if (( empty_rc != 0 )) && (( empty_unnamed == 0 )); then
  pass "a readable live rule with zero checks fails and names all ${#declared_contexts[@]} declared contexts"
else
  bad "a readable live rule with zero checks reported success (exit ${empty_rc}) or did not name every declared context: ${empty_out:-<no output>}"
fi

# The comparison is only as good as the read behind it, and IBEX_LIVE_REQUIRED_CONTEXTS
# bypasses the read. These cases drive `gh` itself. A response that carries no enforced
# context at all is a successful read of zero checks and must fail; a response that
# names a context the read can see must not turn it into a false "unenforced"; and a
# failed request is the one case that stays a warning, because it is genuinely "could
# not read".
gate_bin="$fixture_dir/gate-bin"
mkdir -p "$gate_bin"
cat >"$gate_bin/gh" <<'GATE_STUB'
#!/usr/bin/env bash
# Stand-in for `gh api <path> --jq <expr>`: applies expr to the protection JSON the
# case points at, and fails when jq cannot evaluate it, which is what gh does.
# GH_STUB_RC makes the request itself fail (a non-200, an absent token).
set -euo pipefail
[[ "${1:-}" == "api" ]] || exit 1
if [[ -n "${GH_STUB_RC:-}" ]]; then
  exit "${GH_STUB_RC}"
fi
expr=""
while (( $# )); do
  case "$1" in
    --jq) expr="$2"; shift 2 ;;
    *) shift ;;
  esac
done
jq -r "$expr" "${GH_STUB_PROTECTION:?}" || exit 1
GATE_STUB
chmod +x "$gate_bin/gh"

gate_rc=0
gate_out=""
run_live_gate() {
  local protection="$1" fail="${2:-}"
  local -a env_args=(
    -u IBEX_LIVE_REQUIRED_CONTEXTS -u GITHUB_STEP_SUMMARY
    PATH="$gate_bin:$PATH"
    GITHUB_REPOSITORY=owner/repo
    GH_STUB_PROTECTION="$protection"
  )
  [[ -n "$fail" ]] && env_args+=(GH_STUB_RC="$fail")
  gate_rc=0
  gate_out="$(env "${env_args[@]}" bash "$REQUIRED_GATES" 2>&1)" || gate_rc=$?
}

# Every declared context must be named by the failure, not just some of them.
names_every_declared_context() {
  local line context
  line="$(grep -F "$DECLARED_NOT_ENFORCED_PREFIX" <<<"$1" || true)"
  [[ -n "$line" ]] || return 1
  for context in "${declared_contexts[@]}"; do
    grep -Fq "$context" <<<"$line" || return 1
  done
}

# The live main rule publishes the same contexts twice, under `contexts` and under
# `checks` (verified against the API), so the read must de-duplicate: applied to a
# response that carries both keys with the same list, the guard's own expression must
# name every context exactly once. The expression is taken from the script rather than
# copied here, so this assertion follows the read that actually ships. De-duplication is
# all this fixture can prove — both keys hold the same list, so an expression that read
# either key alone would pass it too. The next fixture is the one that proves the union.
live_jq_expression="$(sed -n "s/^[[:space:]]*--jq '\(.*\)'.*$/\1/p" "$REQUIRED_GATES" | head -1)"
protection_both_keys="$fixture_dir/protection-both-keys.json"
declared_json="$(printf '%s\n' "${declared_contexts[@]}" | jq -R . | jq -s .)"
jq -n --argjson c "$declared_json" \
  '{required_status_checks: {strict: true, contexts: $c, checks: ($c | map({context: .}))}}' \
  >"$protection_both_keys"
read_contexts="$(jq -r "$live_jq_expression" "$protection_both_keys" 2>&1)"
if [[ -n "$live_jq_expression" ]] &&
  [[ "$(sort <<<"$read_contexts")" == "$(printf '%s\n' "${declared_contexts[@]}" | sort)" ]]; then
  pass "the live read de-duplicates a rule that carries the same contexts under both keys"
else
  bad "the live read did not de-duplicate the same contexts under both keys: [${read_contexts}]"
fi

# A union needs a fixture whose two shapes hold different contexts. Each declared
# context is placed in exactly one of them, so an expression that reads only `contexts`
# or only `checks` cannot produce the full set and only a read of both can.
contexts_only=()
checks_only=()
for i in "${!declared_contexts[@]}"; do
  if (( i % 2 == 0 )); then
    contexts_only+=("${declared_contexts[i]}")
  else
    checks_only+=("${declared_contexts[i]}")
  fi
done
protection_split="$fixture_dir/protection-split-keys.json"
jq -n \
  --argjson c "$(printf '%s\n' "${contexts_only[@]}" | jq -R . | jq -s .)" \
  --argjson k "$(printf '%s\n' "${checks_only[@]}" | jq -R . | jq -s 'map({context: .})')" \
  '{required_status_checks: {strict: true, contexts: $c, checks: $k}}' \
  >"$protection_split"
split_contexts="$(jq -r "$live_jq_expression" "$protection_split" 2>&1)"
if (( ${#contexts_only[@]} > 0 && ${#checks_only[@]} > 0 )) &&
  [[ -n "$live_jq_expression" ]] &&
  [[ "$(sort <<<"$split_contexts")" == "$(printf '%s\n' "${declared_contexts[@]}" | sort)" ]]; then
  pass "the live read takes the union of contexts and checks when the two shapes differ"
else
  bad "the live read did not take the union of two shapes that differ: [${split_contexts}]"
fi

# The two single-field expressions the union replaces. On this fixture each loses the
# contexts that live only in the shape it does not read, which is what makes the union
# assertion above bite: with the old same-list fixture both of these produced the full
# set and passed.
contexts_field_read="$(jq -r \
  '[(.required_status_checks.contexts // [])[]] | map(select(. != null and . != "")) | unique | .[]' \
  "$protection_split")"
checks_field_read="$(jq -r \
  '[(.required_status_checks.checks // [])[].context] | map(select(. != null and . != "")) | unique | .[]' \
  "$protection_split")"
if [[ "$(sort <<<"$contexts_field_read")" == "$(printf '%s\n' "${contexts_only[@]}" | sort)" ]] &&
  [[ "$(sort <<<"$checks_field_read")" == "$(printf '%s\n' "${checks_only[@]}" | sort)" ]] &&
  [[ "$(sort <<<"$contexts_field_read")" != "$(sort <<<"$split_contexts")" ]] &&
  [[ "$(sort <<<"$checks_field_read")" != "$(sort <<<"$split_contexts")" ]]; then
  pass "a read of one context shape alone misses the other's contexts, so only the union passes"
else
  bad "a one-field expression produced the union read on a fixture whose keys hold different contexts"
fi

# The gate itself reports both: every declared context is enforced by the split rule,
# including the one that exists only under `contexts` and the one that exists only
# under `checks`.
run_live_gate "$protection_split"
if (( gate_rc == 0 )) && grep -Fq 'are enforced by the live main rule' <<<"$gate_out"; then
  pass "contexts that appear in only one of the two shapes are both reported enforced"
else
  bad "a live rule that splits the contexts across both shapes did not pass (exit ${gate_rc}): ${gate_out:-<no output>}"
fi

# The control: remove the context that lives only under `contexts` and the one that
# lives only under `checks`. The gate must name both, which is what "reported enforced"
# means for a context that has no duplicate in the other shape.
split_control_context="${contexts_only[0]:-}"
split_control_check="${checks_only[0]:-}"
if [[ -n "$split_control_context" && -n "$split_control_check" ]]; then
  protection_split_missing="$fixture_dir/protection-split-missing.json"
  jq --arg drop_contexts "$split_control_context" --arg drop_checks "$split_control_check" \
    '.required_status_checks.contexts -= [$drop_contexts]
     | .required_status_checks.checks -= [{"context": $drop_checks}]' \
    "$protection_split" >"$protection_split_missing"
  run_live_gate "$protection_split_missing"
  split_missing_line="$(grep -F "$DECLARED_NOT_ENFORCED_PREFIX" <<<"$gate_out" || true)"
  if (( gate_rc != 0 )) &&
    grep -Fq "$split_control_context" <<<"$split_missing_line" &&
    grep -Fq "$split_control_check" <<<"$split_missing_line"; then
    pass "a context removed from the only shape that carried it is reported unenforced"
  else
    bad "a context removed from its only shape was not reported unenforced (exit ${gate_rc}): ${gate_out:-<no output>}"
  fi
else
  bad "the declared inventory has fewer than two contexts, so the union of the two shapes cannot be proven"
fi

# 0. The same read on a rule that enforces everything must pass: the control for the
#    cases below, and the only one of them that runs the happy path.
protection_full="$fixture_dir/protection-full.json"
printf '%s\n' "${declared_contexts[@]}" |
  jq -R . | jq -s '{required_status_checks: {strict: true, contexts: .}}' >"$protection_full"
run_live_gate "$protection_full"
if (( gate_rc == 0 )) && grep -Fq 'are enforced by the live main rule' <<<"$gate_out"; then
  pass "a readable live rule that enforces every declared context passes"
else
  bad "a readable live rule that enforces every declared context did not pass (exit ${gate_rc}): ${gate_out:-<no output>}"
fi

# 1. `checks` and no `contexts`: the newer shape, which the checked-in rule file itself
#    uses. Reading `contexts` alone read zero from this response and reported every
#    declared context as unenforced — a false alarm. The context the response names is
#    enforced, and every other one is still named.
protection_checks="$fixture_dir/protection-checks-only.json"
printf '%s\n' '{"required_status_checks": {"strict": true, "checks": [{"context": "gitleaks"}]}}' \
  >"$protection_checks"
run_live_gate "$protection_checks"
checks_line="$(grep -F "$DECLARED_NOT_ENFORCED_PREFIX" <<<"$gate_out" || true)"
checks_unnamed=0
for context in "${declared_contexts[@]}"; do
  [[ "$context" == gitleaks ]] && continue
  grep -Fq "$context" <<<"$checks_line" || checks_unnamed=1
done
if (( gate_rc != 0 )) && [[ -n "$checks_line" ]] &&
  ! grep -Fq 'gitleaks' <<<"$checks_line" && (( checks_unnamed == 0 )); then
  pass "a live rule that carries only checks reads the context it names as enforced"
else
  bad "a checks-only live rule reported success (exit ${gate_rc}), treated its context as unenforced, or lost one: ${gate_out:-<no output>}"
fi

# 2. Both keys present and empty: a readable rule that enforces nothing. A successful
#    read of zero checks must fail and name every declared context, not print the
#    "could not read" warning and exit 0.
protection_zero="$fixture_dir/protection-zero-checks.json"
printf '%s\n' '{"required_status_checks": {"strict": true, "contexts": [], "checks": []}}' \
  >"$protection_zero"
run_live_gate "$protection_zero"
if (( gate_rc != 0 )) && names_every_declared_context "$gate_out"; then
  pass "a live response with both context shapes empty fails and names all ${#declared_contexts[@]} declared contexts"
else
  bad "a live response with both context shapes empty reported success (exit ${gate_rc}) or did not name every declared context: ${gate_out:-<no output>}"
fi

# 3. The whole block is null: a rule configured with no required checks at all.
protection_null="$fixture_dir/protection-null.json"
printf '%s\n' '{"required_status_checks": null}' >"$protection_null"
run_live_gate "$protection_null"
if (( gate_rc != 0 )) && names_every_declared_context "$gate_out"; then
  pass "a live rule with a null required_status_checks fails and names every declared context"
else
  bad "a live rule with a null required_status_checks reported success (exit ${gate_rc}) or did not name every declared context: ${gate_out:-<no output>}"
fi

# 4. The request itself fails, which is "could not read" and stays a warning: the
#    script has no evidence either way, and failing would make the job unpassable
#    without a repository-admin token.
run_live_gate "$protection_full" 22
if (( gate_rc == 0 )) &&
  grep -Fq 'not readable with this credential' <<<"$gate_out" &&
  ! grep -Fq 'Declared but NOT enforced' <<<"$gate_out"; then
  pass "a failed protection read warns and exits 0 instead of reporting an unenforced context"
else
  bad "a failed protection read did not take the warning path (exit ${gate_rc}): ${gate_out:-<no output>}"
fi

# A different context that embeds a declared name is not that context. The old
# comparison asked whether the joined list contained " $context ", so
# "legacy ci-gate-site" read as enforcing "ci-gate-site". The exact failure line is
# asserted, because naming the wrong context is the same defect reversed.
embedded_list=""
for context in "${declared_contexts[@]}"; do
  if [[ "$context" == "ci-gate-site" ]]; then
    embedded_list+="legacy ci-gate-site,"
  else
    embedded_list+="${context},"
  fi
done
embedded_rc=0
embedded_out="$(IBEX_LIVE_REQUIRED_CONTEXTS="$embedded_list" bash "$REQUIRED_GATES" 2>&1)" || embedded_rc=$?
embedded_line="$(grep -F "$DECLARED_NOT_ENFORCED_PREFIX" <<<"$embedded_out" || true)"
if (( embedded_rc != 0 )) &&
  [[ "$embedded_line" == "$DECLARED_NOT_ENFORCED_PREFIX ci-gate-site" ]]; then
  pass "a live context that only embeds a declared name does not count as enforcing it"
else
  bad "a live context that embeds a declared name counted as enforcing it (exit ${embedded_rc}): ${embedded_out:-<no output>}"
fi

# --- the release manifest waits for the smoke evidence it needs ------------
# `gh run list` reports a run only once it is registered, and release-docker.yml and
# ci.yml both start from the release merge with no dependency edge. A lookup that
# gives up too early records `unverified` for a bundle whose artifact already exists,
# which is a release publishing a weaker statement than the truth. The step body is
# executed here against a `gh` stub: evidence that already exists must promote on the
# first lookup, a run that is still in progress must be waited for and then promote, a
# lookup that fails must never be read as an absent run, and an absent, stalled,
# failed or artifact-less run must stay `unverified` without pretending otherwise.
# The bound itself is asserted too, against the 381 s v0.1.10 turned out to need.
#
# The step reports three different verdicts and the cases keep them apart: a run that
# was seen but never completed, absence proven by a streak of empty answers, and "could
# not be established" when the budget ran out with neither. Only the second is a claim
# about the world, so a mixed pattern of empties and failures must never produce it.
# Retry delays are recorded by a `sleep` stub instead of waited out, so the error path's
# backoff and the healthy poll's fixed interval are asserted on the numbers themselves.
step_run_body() {
  local workflow="$1" step="$2"
  awk -v want="      - name: $step" '
    $0 == want { found = 1; next }
    found && /^      - name:/ { exit }
    found && /^        run: \|$/ { body = 1; next }
    body && /^          / { sub(/^          /, ""); print; next }
    body && /^[[:space:]]*$/ { print ""; next }
    body { exit }
  ' "$workflow"
}

smoke_fetch="$fixture_dir/fetch-bundle-smoke.sh"
step_run_body "$release_docker" "Fetch the bundle smoke result for this commit" >"$smoke_fetch"
if [[ -s "$smoke_fetch" ]] && bash -n "$smoke_fetch"; then
  pass "the release smoke-fetch step body is extractable and parses"
else
  bad "the release smoke-fetch step body could not be extracted from release-docker.yml"
fi

stub_dir="$fixture_dir/bin"
mkdir -p "$stub_dir"
# Minimal gh stand-in. `run list` replays run-list.N.json when the case provides a
# sequence (the race case) and run-list.json otherwise; `run download` writes the
# artifact the real step would download.
cat >"$stub_dir/gh" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
state="${GH_STUB_DIR:?GH_STUB_DIR is required}"
printf '%s\n' "$*" >>"$state/calls.log"
case "$1 $2" in
  "run list")
    n="$(grep -c '^run list' "$state/calls.log" || true)"
    # Transport failure (rate limit, 5xx): the step must retry it and must never read
    # it as evidence that no run exists, unless the message makes it permanent. A case
    # that needs a particular failure writes it to fail-message; the default is the
    # rate-limit 403, which is transient even though it arrives as a 403.
    if [[ -f "$state/fail-run-list.all" || -f "$state/fail-run-list.${n}" ]]; then
      if [[ -f "$state/fail-message" ]]; then
        cat "$state/fail-message" >&2
      else
        echo "gh: API rate limit exceeded for 1.2.3.4 (HTTP 403)" >&2
      fi
      exit 1
    fi
    if [[ -f "$state/run-list.${n}.json" ]]; then
      cat "$state/run-list.${n}.json"
    else
      cat "$state/run-list.json"
    fi
    ;;
  "run download")
    if [[ -f "$state/no-artifact" ]]; then
      exit 1
    fi
    shift 2
    dir=""
    while (( $# )); do
      case "$1" in
        --dir) dir="$2"; shift 2 ;;
        --name|--repo) shift 2 ;;
        *) shift ;;
      esac
    done
    mkdir -p "$dir"
    printf '{"status":"passed","commit":"%s","finished_at":"2026-11-18T00:00:00Z"}\n' \
      "${GH_STUB_COMMIT:-}" >"$dir/bundle-smoke-result.json"
    ;;
  *) exit 1 ;;
esac
STUB
chmod +x "$stub_dir/gh"
# `sleep` stub: the retry policy is asserted on the recorded delays, and the suite must
# not spend the release budget waiting. Only the run_smoke_case subshells see this.
cat >"$stub_dir/sleep" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "${1:-0}" >>"${GH_SLEEP_LOG:-/dev/null}"
STUB
chmod +x "$stub_dir/sleep"

smoke_sha="0123456789abcdef0123456789abcdef01234567"
# run_smoke_case <name> [attempts|default] [K=V]... — extra K=V pairs are exported into
# the step's environment, which is how a case sets a non-zero interval or a backoff knob.
run_smoke_case() {
  local name="$1" attempts="${2:-3}"
  local case_dir="$fixture_dir/smoke-${name}"
  mkdir -p "$case_dir"
  : >"$case_dir/calls.log"
  : >"$case_dir/github-output"
  : >"$case_dir/sleeps.log"
  shift
  shift || true
  local override rc=0
  (
    cd "$case_dir" || exit 1
    export PATH="$stub_dir:$PATH" GH_STUB_DIR="$case_dir" GH_STUB_COMMIT="$smoke_sha"
    export GH_SLEEP_LOG="$case_dir/sleeps.log"
    export COMMIT="$smoke_sha" REPOSITORY=owner/repo GH_TOKEN=stub
    export GITHUB_OUTPUT="$case_dir/github-output"
    export IBEX_SMOKE_RUN_INTERVAL=0
    # `default` leaves the workflow's own bound and absence grace in place, which is
    # what the case for the measured budget needs.
    if [[ "$attempts" != default ]]; then
      export IBEX_SMOKE_RUN_ATTEMPTS="$attempts"
    fi
    for override in "$@"; do export "$override"; done
    bash "$smoke_fetch"
  ) >"$case_dir/stdout" 2>"$case_dir/stderr" || rc=$?
  printf '%s' "$rc"
}

lookups() { grep -c '^run list' "$fixture_dir/smoke-$1/calls.log" || true; }
promoted() { grep -Fq 'smoke_results=smoke-results/bundle-smoke-result.json' "$fixture_dir/smoke-$1/github-output"; }

# backoff_sequence_ok <budget> <base> <cap> <delay>... — true when every recorded sleep
# is inside the range the release step allows for *that* attempt. The intended delay is
# the base doubled once per consecutive failure and held at the cap; the jittered value
# is uniform in [intended/2, intended] (equal jitter); and the value is clipped to what
# is left of the wall-clock budget. This is the invariant the step actually guarantees,
# and it is what the case below asserts instead of a decreasing tail.
backoff_sequence_ok() {
  local budget="$1" base="$2" cap="$3"
  shift 3
  local -a delays=("$@")
  local i d intended half remaining lo hi slept=0
  for (( i = 0; i < ${#delays[@]}; i++ )); do
    d="${delays[i]}"
    intended=$(( base << i ))
    if (( intended > cap )); then intended="$cap"; fi
    half=$(( intended / 2 ))
    remaining=$(( budget - slept ))
    lo="$half"
    if (( remaining < lo )); then lo="$remaining"; fi
    hi="$intended"
    if (( remaining < hi )); then hi="$remaining"; fi
    (( d >= lo && d <= hi )) || return 1
    slept=$(( slept + d ))
  done
  (( slept <= budget )) || return 1
  return 0
}

completed_run="[{\"databaseId\":4242,\"headSha\":\"${smoke_sha}\",\"status\":\"completed\",\"conclusion\":\"success\"}]"
in_progress_run="[{\"databaseId\":4243,\"headSha\":\"${smoke_sha}\",\"status\":\"in_progress\",\"conclusion\":null}]"
failed_run="[{\"databaseId\":4244,\"headSha\":\"${smoke_sha}\",\"status\":\"completed\",\"conclusion\":\"failure\"}]"

# Answer N lookups with "still running", then a completed run.
late_success() {
  local case_dir="$1" polls="$2" i
  for (( i = 1; i <= polls; i++ )); do
    printf '%s\n' "$in_progress_run" >"$case_dir/run-list.${i}.json"
  done
  printf '%s\n' "$completed_run" >"$case_dir/run-list.json"
}

# Case 1: the artifact is already there. The wait must cost nothing.
mkdir -p "$fixture_dir/smoke-completed"
printf '%s\n' "$completed_run" >"$fixture_dir/smoke-completed/run-list.json"
smoke_rc="$(run_smoke_case completed)"
if [[ "$smoke_rc" == 0 ]] && promoted completed &&
  [[ -f "$fixture_dir/smoke-completed/smoke-results/bundle-smoke-result.json" ]] &&
  [[ "$(lookups completed)" == 1 ]]; then
  pass "evidence that already exists promotes on the first lookup, with no waiting"
else
  bad "a completed CI run did not promote its bundle smoke evidence (exit ${smoke_rc}, $(lookups completed) lookups)"
fi

# Case 2: present after three polls. The old single-shot lookup recorded unverified.
mkdir -p "$fixture_dir/smoke-race"
late_success "$fixture_dir/smoke-race" 3
smoke_rc="$(run_smoke_case race 24)"
if [[ "$smoke_rc" == 0 ]] && promoted race && [[ "$(lookups race)" == 4 ]]; then
  pass "a run that is still in progress is waited for and promotes on the fourth lookup"
else
  bad "a run that was in progress when the release looked did not promote after completing (exit ${smoke_rc}, $(lookups race) lookups)"
fi

# Case 3: a completed successful run that carries no smoke artifact. A green run is
# not the evidence; the artifact is.
mkdir -p "$fixture_dir/smoke-no-artifact"
printf '%s\n' "$completed_run" >"$fixture_dir/smoke-no-artifact/run-list.json"
: >"$fixture_dir/smoke-no-artifact/no-artifact"
smoke_rc="$(run_smoke_case no-artifact)"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-no-artifact/github-output" ]] &&
  grep -Fq 'carries no bundle-smoke-result artifact' "$fixture_dir/smoke-no-artifact/stdout"; then
  pass "a completed successful run without the smoke artifact stays unverified and names the reason"
else
  bad "a completed successful run without the artifact did not report the missing artifact: $(cat "$fixture_dir/smoke-no-artifact/stdout")"
fi

# Case 4: a completed but red run: the artifact may exist, but a failed run is not evidence.
mkdir -p "$fixture_dir/smoke-failed"
printf '%s\n' "$failed_run" >"$fixture_dir/smoke-failed/run-list.json"
smoke_rc="$(run_smoke_case failed)"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-failed/github-output" ]] &&
  grep -Fq 'is not evidence' "$fixture_dir/smoke-failed/stdout" &&
  ! grep -Fq 'run download' "$fixture_dir/smoke-failed/calls.log"; then
  pass "a failed CI run leaves the bundle unverified instead of promoting its artifact"
else
  bad "a failed CI run was treated as smoke evidence: $(cat "$fixture_dir/smoke-failed/stdout")"
fi

# Case 5: the regression for the number itself. v0.1.10's CI run completed 381 s after
# release-manifest started, which the old 24-check bound (360 s) could not reach; the
# same evidence arriving at check 25 must promote under the default bound.
mkdir -p "$fixture_dir/smoke-late"
late_success "$fixture_dir/smoke-late" 24
smoke_rc="$(run_smoke_case late default)"
if [[ "$smoke_rc" == 0 ]] && promoted late && [[ "$(lookups late)" == 25 ]]; then
  pass "evidence that completes at check 25 still promotes under the default bound"
else
  bad "evidence that arrives after the old 24-check bound was dropped (exit ${smoke_rc}, $(lookups late) lookups): $(tail -n 2 "$fixture_dir/smoke-late/stdout")"
fi

# Case 6: a lookup that fails is not evidence of absence. Two transport failures, then
# the run appears; the step must retry and promote, not claim the run never existed.
mkdir -p "$fixture_dir/smoke-api-blip"
printf '%s\n' "$completed_run" >"$fixture_dir/smoke-api-blip/run-list.json"
: >"$fixture_dir/smoke-api-blip/fail-run-list.1"
: >"$fixture_dir/smoke-api-blip/fail-run-list.2"
smoke_rc="$(run_smoke_case api-blip 24)"
if [[ "$smoke_rc" == 0 ]] && promoted api-blip && [[ "$(lookups api-blip)" == 3 ]] &&
  ! grep -Fq 'no CI push run' "$fixture_dir/smoke-api-blip/stdout"; then
  pass "a failed gh lookup is retried and never read as an absent run"
else
  bad "a failed gh lookup was read as an absent run: $(cat "$fixture_dir/smoke-api-blip/stdout")"
fi

# Case 7: every lookup fails for the whole budget. The step must report the outage,
# never assert that the run does not exist.
mkdir -p "$fixture_dir/smoke-api-down"
printf '%s\n' '[]' >"$fixture_dir/smoke-api-down/run-list.json"
: >"$fixture_dir/smoke-api-down/fail-run-list.all"
smoke_rc="$(run_smoke_case api-down 6)"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-api-down/github-output" ]] &&
  grep -Fq 'could not be queried' "$fixture_dir/smoke-api-down/stdout" &&
  grep -Fq 'could not be established' "$fixture_dir/smoke-api-down/stdout" &&
  ! grep -Fq 'no CI push run' "$fixture_dir/smoke-api-down/stdout"; then
  pass "an unreachable run list reports the outage instead of claiming the run is absent"
else
  bad "an unreachable run list claimed a fact it could not observe: $(cat "$fixture_dir/smoke-api-down/stdout")"
fi

# Case 8: confirmed absence. The step gives up after the eight-lookup grace, not after
# three checks and not after the whole budget.
mkdir -p "$fixture_dir/smoke-absent"
printf '%s\n' '[]' >"$fixture_dir/smoke-absent/run-list.json"
smoke_rc="$(run_smoke_case absent 24)"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-absent/github-output" ]] &&
  grep -Fq 'no CI push run on main for' "$fixture_dir/smoke-absent/stdout" &&
  grep -Fq 'in 8 consecutive lookups' "$fixture_dir/smoke-absent/stdout" &&
  ! grep -Fq 'could not be established' "$fixture_dir/smoke-absent/stdout" &&
  [[ "$(lookups absent)" == 8 ]] &&
  ! grep -Fq 'run download' "$fixture_dir/smoke-absent/calls.log"; then
  pass "an absent CI run is declared absent at the grace of 8 lookups, not at 3 and not at the bound"
else
  bad "an absent CI run did not stop at the grace of 8 lookups ($(lookups absent) lookups): $(cat "$fixture_dir/smoke-absent/stdout")"
fi

# Case 9: one empty answer, then transport failures to the end of the budget. A single
# empty lookup is a sample of one and says nothing about the world; the verdict has to
# say the result could not be established, name how many lookups failed, and keep the
# last error for the operator.
mkdir -p "$fixture_dir/smoke-empty-then-down"
printf '%s\n' '[]' >"$fixture_dir/smoke-empty-then-down/run-list.json"
printf '%s\n' '[]' >"$fixture_dir/smoke-empty-then-down/run-list.1.json"
for (( i = 2; i <= 8; i++ )); do
  : >"$fixture_dir/smoke-empty-then-down/fail-run-list.${i}"
done
smoke_rc="$(run_smoke_case empty-then-down 8)"
empty_down_out="$(cat "$fixture_dir/smoke-empty-then-down/stdout")"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-empty-then-down/github-output" ]] &&
  grep -Fq 'could not be established' <<<"$empty_down_out" &&
  grep -Fq 'could not be queried for 7 of 8 lookups' <<<"$empty_down_out" &&
  grep -Fq 'last error: gh: API rate limit exceeded' <<<"$empty_down_out" &&
  ! grep -Fq 'no CI push run' <<<"$empty_down_out" &&
  [[ "$(lookups empty-then-down)" == 8 ]]; then
  pass "one empty lookup followed by transport failures reports the result as unestablished, not as an absent run"
else
  bad "one empty lookup plus failures claimed a fact about the world (exit ${smoke_rc}, $(lookups empty-then-down) lookups): ${empty_down_out}"
fi

# Case 10: a scattered empty-error-empty pattern. Eight empties prove absence; four
# empties interleaved with four failures prove nothing, because each failure is an
# unobserved interval and the streak is not consecutive. Summing them was the same
# "invented absence" defect in a slower form.
mkdir -p "$fixture_dir/smoke-scattered"
printf '%s\n' '[]' >"$fixture_dir/smoke-scattered/run-list.json"
for (( i = 1; i <= 8; i++ )); do
  if (( i % 2 )); then
    printf '%s\n' '[]' >"$fixture_dir/smoke-scattered/run-list.${i}.json"
  else
    : >"$fixture_dir/smoke-scattered/fail-run-list.${i}"
  fi
done
smoke_rc="$(run_smoke_case scattered 8)"
scattered_out="$(cat "$fixture_dir/smoke-scattered/stdout")"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-scattered/github-output" ]] &&
  grep -Fq 'could not be established' <<<"$scattered_out" &&
  ! grep -Fq 'no CI push run' <<<"$scattered_out" &&
  [[ "$(lookups scattered)" == 8 ]]; then
  pass "a scattered empty-error pattern does not accumulate into an absence claim"
else
  bad "four empties interleaved with four failures were reported as absence (exit ${smoke_rc}, $(lookups scattered) lookups): ${scattered_out}"
fi

# Case 11: a run that is seen and never completes. The API-outage case exhausts its
# retries without ever observing a run and the late-success cases exit before the
# timeout, so this is the only path to the "did not complete within" verdict: dropping
# it once already left `saw_run` untested.
mkdir -p "$fixture_dir/smoke-stalled"
printf '%s\n' "$in_progress_run" >"$fixture_dir/smoke-stalled/run-list.json"
smoke_rc="$(run_smoke_case stalled 6 IBEX_SMOKE_RUN_INTERVAL=15)"
stalled_out="$(cat "$fixture_dir/smoke-stalled/stdout")"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-stalled/github-output" ]] &&
  grep -Fq 'did not complete within' <<<"$stalled_out" &&
  ! grep -Fq 'no CI push run' <<<"$stalled_out" &&
  [[ "$(lookups stalled)" == 6 ]] &&
  ! grep -Fq 'run download' "$fixture_dir/smoke-stalled/calls.log"; then
  pass "a run that is seen but never completes reports the timeout and stays unverified"
else
  bad "a stalled run was not reported as a timeout (exit ${smoke_rc}, $(lookups stalled) lookups): ${stalled_out}"
fi

# Case 12: the error path backs off. Every lookup fails, so every delay is a retry
# delay: the delay must grow up to the cap, carry jitter (not a fixed drumbeat), and
# the run must still finish inside attempts x interval instead of multiplying it.
#
# What is asserted is the rule the step actually implements, per attempt: the intended
# delay is the base doubled per consecutive failure and held at the cap, the jittered
# value is uniform in [intended/2, intended], and the value is clipped to what is left
# of the budget. The earlier version of this case instead required every delay after
# the growth prefix to be <= its predecessor, which is false for that rule: once the
# delay reaches the cap each attempt draws independently from [cap/2, cap], so a rise
# after a fall is normal. A faithful simulation of the loop rejected about 8% of legal
# sequences (162 and 165 of 2000 across two runs), and the committed suite had failed
# on one such run (… 48 46 54). A test that fails correct code at random teaches people
# to re-run instead of to read, which is worse than not testing the property at all.
backoff_base=10
backoff_max=80
backoff_budget=200
mkdir -p "$fixture_dir/smoke-backoff"
printf '%s\n' '[]' >"$fixture_dir/smoke-backoff/run-list.json"
: >"$fixture_dir/smoke-backoff/fail-run-list.all"
smoke_rc="$(run_smoke_case backoff 200 IBEX_SMOKE_RUN_INTERVAL=1 \
  IBEX_SMOKE_BACKOFF_BASE="$backoff_base" IBEX_SMOKE_BACKOFF_MAX="$backoff_max")"
backoff_out="$(cat "$fixture_dir/smoke-backoff/stdout")"
mapfile -t backoff_delays <"$fixture_dir/smoke-backoff/sleeps.log"
backoff_n=${#backoff_delays[@]}
backoff_total=0
for (( i = 0; i < backoff_n; i++ )); do
  backoff_total=$(( backoff_total + backoff_delays[i] ))
done
# The intended delay grows to the cap and then stops growing. Asserted on the intended
# value, not on the recorded one, because the recorded value is jittered and clipping
# legitimately makes it shrink near the end of the budget.
backoff_growth_ok=1
backoff_intended_prev=0
for (( i = 0; i < backoff_n; i++ )); do
  backoff_intended=$(( backoff_base << i ))
  if (( backoff_intended > backoff_max )); then backoff_intended="$backoff_max"; fi
  (( backoff_intended >= backoff_intended_prev )) || backoff_growth_ok=0
  backoff_intended_prev="$backoff_intended"
done
# The unclipped prefix increases. While the whole intended delay still fits the budget
# no clipping can occur, and each draw is at least the previous attempt's intended
# delay, so the first four values are non-decreasing on correct code — and are not if
# the doubling stops.
backoff_prefix_ok=1
for (( i = 1; i < backoff_n && i < 4; i++ )); do
  (( backoff_delays[i] >= backoff_delays[i - 1] )) || backoff_prefix_ok=0
done
backoff_distinct="$(printf '%s\n' "${backoff_delays[@]}" | sort -n -u | wc -l)"
if [[ "$smoke_rc" == 0 ]] && (( backoff_n >= 4 )) &&
  backoff_sequence_ok "$backoff_budget" "$backoff_base" "$backoff_max" "${backoff_delays[@]}" &&
  (( backoff_growth_ok && backoff_prefix_ok )) &&
  (( backoff_delays[3] >= 4 * backoff_delays[0] )) &&
  (( backoff_total <= backoff_budget && backoff_total > 0 )) &&
  (( backoff_distinct >= 3 )) &&
  (( $(lookups backoff) < 200 )) &&
  grep -Fq 'could not be established' <<<"$backoff_out" &&
  ! grep -Fq 'no CI push run' <<<"$backoff_out"; then
  pass "a failed lookup retries on a growing, jittered delay (${backoff_delays[*]}), each inside its own range and within the ${backoff_budget}s budget"
else
  bad "the error path did not back off inside the budget (delays: ${backoff_delays[*]:-none}, total ${backoff_total}, growth ${backoff_growth_ok}, prefix ${backoff_prefix_ok}, distinct ${backoff_distinct:-0}, $(lookups backoff) lookups): ${backoff_out}"
fi

# Case 12b: the witness for the assertion that was replaced. This sequence is legal by
# the production rule — each value is inside its own [intended/2, intended] range, the
# intended delays reach the 80s cap and hold, and the 255s total fits a 300s budget —
# but the retired decreasing-tail rule rejected it, because 60 follows 45 after the cap.
# Constructed by hand so the proof does not depend on the generator: if the current
# check ever rejects it, the check has re-encoded the false invariant.
legal_jitter=(10 20 40 80 45 60)
legal_budget=300
retired_prefix=0
retired_prev=0
for (( i = 0; i < ${#legal_jitter[@]} && legal_jitter[i] >= retired_prev; i++ )); do
  retired_prev="${legal_jitter[i]}"
  retired_prefix=$(( i + 1 ))
done
retired_tail_ok=1
for (( i = retired_prefix; i < ${#legal_jitter[@]}; i++ )); do
  (( i > 0 && legal_jitter[i] <= legal_jitter[i - 1] )) || retired_tail_ok=0
done
if (( retired_tail_ok )); then
  bad "the witness sequence ${legal_jitter[*]} no longer reproduces the retired decreasing-tail rule, so it proves nothing"
elif ! backoff_sequence_ok "$legal_budget" "$backoff_base" "$backoff_max" "${legal_jitter[@]}"; then
  bad "the backoff check rejects a legal jittered sequence (${legal_jitter[*]}, ${legal_budget}s budget)"
else
  pass "a legal jittered sequence the retired decreasing-tail rule rejected (${legal_jitter[*]}) is accepted"
fi

# Case 12c: isolated failures do not compound. Exponential backoff answers a *sustained*
# failure, so the exponent must track consecutive failures, not the cumulative count the
# final diagnostic reports. Four failures each separated by a successful empty poll are
# four first failures, and every retry delay must stay at the base even though the last
# is the run's fourth failure. Driving the exponent from the cumulative count spent the
# cap on a run whose API answered normally between every blip.
#
# The two schedules cannot be confused at these numbers: a failure delay is drawn from
# [base/2, base] = [5, 10], the healthy poll sleeps the 40 s interval, and the budget of
# 9 x 40 = 360 s clips neither. Sleeps alternate with the lookups that caused them, so
# the odd-indexed entries are the four failure delays and the even-indexed ones the four
# healthy polls; both are asserted where they stand rather than inferred from ranges.
isolated_base=10
isolated_interval=40
isolated_attempts=9
isolated_budget=$(( isolated_attempts * isolated_interval ))
mkdir -p "$fixture_dir/smoke-isolated"
printf '%s\n' '[]' >"$fixture_dir/smoke-isolated/run-list.json"
for (( i = 1; i <= isolated_attempts; i++ )); do
  if (( i % 2 )); then
    printf '%s\n' '[]' >"$fixture_dir/smoke-isolated/run-list.${i}.json"
  else
    : >"$fixture_dir/smoke-isolated/fail-run-list.${i}"
  fi
done
smoke_rc="$(run_smoke_case isolated "$isolated_attempts" \
  IBEX_SMOKE_RUN_INTERVAL="$isolated_interval" \
  IBEX_SMOKE_BACKOFF_BASE="$isolated_base" IBEX_SMOKE_BACKOFF_MAX=80)"
isolated_out="$(cat "$fixture_dir/smoke-isolated/stdout")"
mapfile -t isolated_delays <"$fixture_dir/smoke-isolated/sleeps.log"
isolated_n=${#isolated_delays[@]}
isolated_failure_ok=1
isolated_empty_ok=1
isolated_total=0
for (( i = 0; i < isolated_n; i++ )); do
  isolated_total=$(( isolated_total + isolated_delays[i] ))
  if (( i % 2 )); then
    (( isolated_delays[i] <= isolated_base )) || isolated_failure_ok=0
  else
    (( isolated_delays[i] == isolated_interval )) || isolated_empty_ok=0
  fi
done
if [[ "$smoke_rc" == 0 ]] && (( isolated_n == 8 )) &&
  (( isolated_failure_ok && isolated_empty_ok )) &&
  (( isolated_total <= isolated_budget )) &&
  grep -Fq 'could not be established' <<<"$isolated_out" &&
  ! grep -Fq 'no CI push run' <<<"$isolated_out"; then
  pass "isolated failures each back off from the ${isolated_base}s base (${isolated_delays[*]}), not from the cumulative failure count"
else
  bad "isolated failures compounded into a growing delay (delays ${isolated_delays[*]:-none}, failure delays at or below ${isolated_base}s ${isolated_failure_ok}, healthy polls at ${isolated_interval}s ${isolated_empty_ok}, total ${isolated_total}/${isolated_budget}): ${isolated_out}"
fi

# Case 13: a successful but empty lookup is not a failure, so it keeps the fixed
# interval, and five of them are not the eight a claim of absence needs.
mkdir -p "$fixture_dir/smoke-poll-interval"
printf '%s\n' '[]' >"$fixture_dir/smoke-poll-interval/run-list.json"
smoke_rc="$(run_smoke_case poll-interval 5 IBEX_SMOKE_RUN_INTERVAL=7)"
poll_out="$(cat "$fixture_dir/smoke-poll-interval/stdout")"
mapfile -t poll_delays <"$fixture_dir/smoke-poll-interval/sleeps.log"
poll_fixed=1
for delay_value in "${poll_delays[@]}"; do
  (( delay_value == 7 )) || poll_fixed=0
done
if [[ "$smoke_rc" == 0 ]] && (( ${#poll_delays[@]} == 4 )) && (( poll_fixed )) &&
  grep -Fq 'could not be established' <<<"$poll_out" &&
  ! grep -Fq 'no CI push run' <<<"$poll_out"; then
  pass "a healthy empty poll keeps the fixed interval, and five of them do not claim absence"
else
  bad "the healthy poll path changed its interval or claimed absence below the threshold (delays: ${poll_delays[*]:-none}): ${poll_out}"
fi

# Case 14: the bound and the absence grace themselves. The number is the fix, so a
# future edit that shortens it has to fail here instead of in a release.
budget_attempts="$(sed -n 's/.*IBEX_SMOKE_RUN_ATTEMPTS:-\([0-9][0-9]*\)}.*/\1/p' "$release_docker" | head -n 1)"
budget_interval="$(sed -n 's/.*IBEX_SMOKE_RUN_INTERVAL:-\([0-9][0-9]*\)}.*/\1/p' "$release_docker" | head -n 1)"
budget_absent="$(sed -n 's/.*IBEX_SMOKE_ABSENT_CHECKS:-\([0-9][0-9]*\)}.*/\1/p' "$release_docker" | head -n 1)"
if [[ -n "$budget_attempts" && -n "$budget_interval" && -n "$budget_absent" ]] &&
  (( budget_attempts * budget_interval >= 1200 )) &&
  (( budget_absent * budget_interval >= 120 )) &&
  (( budget_absent < budget_attempts )); then
  pass "the release wait budget is ${budget_attempts} x ${budget_interval}s = $(( budget_attempts * budget_interval ))s with an absence grace of ${budget_absent}, above the 381 s v0.1.10 needed"
else
  bad "the release wait budget is below the measured requirement (attempts=${budget_attempts:-?} interval=${budget_interval:-?} absent=${budget_absent:-?})"
fi

# Case 15: a permanent failure is not retried. A revoked token cannot recover by
# waiting, so the loop must stop after one lookup instead of spending the whole budget
# (AGENTS.md §8.3), name the failure it saw, and still leave the bundle unverified —
# the same verdict as an outage, reached immediately instead of after 1200 s.
mkdir -p "$fixture_dir/smoke-permanent"
printf '%s\n' '[]' >"$fixture_dir/smoke-permanent/run-list.json"
: >"$fixture_dir/smoke-permanent/fail-run-list.all"
printf 'gh: Bad credentials (HTTP 401)\n' >"$fixture_dir/smoke-permanent/fail-message"
smoke_rc="$(run_smoke_case permanent 40 IBEX_SMOKE_RUN_INTERVAL=1)"
permanent_out="$(cat "$fixture_dir/smoke-permanent/stdout")"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-permanent/github-output" ]] &&
  [[ "$(lookups permanent)" == 1 ]] &&
  [[ ! -s "$fixture_dir/smoke-permanent/sleeps.log" ]] &&
  grep -Fq 'failed permanently and is not retried' <<<"$permanent_out" &&
  grep -Fq 'gh: Bad credentials (HTTP 401)' <<<"$permanent_out" &&
  grep -Fq 'bundle status stays unverified' <<<"$permanent_out" &&
  ! grep -Fq 'could not be established' <<<"$permanent_out" &&
  ! grep -Fq 'no CI push run' <<<"$permanent_out"; then
  pass "a permanent gh failure is not retried: one lookup, the failure named, no sleep, bundle unverified"
else
  bad "a permanent gh failure spent retries or lost its name (exit ${smoke_rc}, $(lookups permanent) lookups): ${permanent_out}"
fi

# Case 15b: the same status code as case 17 and the opposite verdict. A permission 403
# is permanent; only the message separates it from a rate-limit 403.
mkdir -p "$fixture_dir/smoke-permanent-403"
printf '%s\n' '[]' >"$fixture_dir/smoke-permanent-403/run-list.json"
: >"$fixture_dir/smoke-permanent-403/fail-run-list.all"
printf 'gh: Resource not accessible by personal access token (HTTP 403)\n' \
  >"$fixture_dir/smoke-permanent-403/fail-message"
smoke_rc="$(run_smoke_case permanent-403 40 IBEX_SMOKE_RUN_INTERVAL=1)"
permanent_403_out="$(cat "$fixture_dir/smoke-permanent-403/stdout")"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-permanent-403/github-output" ]] &&
  [[ "$(lookups permanent-403)" == 1 ]] &&
  grep -Fq 'failed permanently and is not retried' <<<"$permanent_403_out" &&
  grep -Fq 'Resource not accessible by personal access token' <<<"$permanent_403_out"; then
  pass "a permission 403 is permanent even though a rate-limit 403 is not"
else
  bad "a permission 403 was retried or lost its name ($(lookups permanent-403) lookups): ${permanent_403_out}"
fi

# Case 16: the other side of the classification. A 5xx is transient, so it keeps the
# existing backoff and the run still promotes once it answers.
mkdir -p "$fixture_dir/smoke-transient-then-ok"
printf '%s\n' "$completed_run" >"$fixture_dir/smoke-transient-then-ok/run-list.json"
: >"$fixture_dir/smoke-transient-then-ok/fail-run-list.1"
printf 'gh: Server Error (HTTP 502)\n' >"$fixture_dir/smoke-transient-then-ok/fail-message"
smoke_rc="$(run_smoke_case transient-then-ok 24 IBEX_SMOKE_RUN_INTERVAL=1 \
  IBEX_SMOKE_BACKOFF_BASE=10 IBEX_SMOKE_BACKOFF_MAX=80)"
transient_out="$(cat "$fixture_dir/smoke-transient-then-ok/stdout")"
mapfile -t transient_delays <"$fixture_dir/smoke-transient-then-ok/sleeps.log"
if [[ "$smoke_rc" == 0 ]] && promoted transient-then-ok &&
  [[ "$(lookups transient-then-ok)" == 2 ]] &&
  (( ${#transient_delays[@]} == 1 )) &&
  (( transient_delays[0] >= 5 && transient_delays[0] <= 10 )) &&
  ! grep -Fq 'failed permanently' <<<"$transient_out"; then
  pass "a transient 5xx is retried with backoff and still promotes when the run appears"
else
  bad "a transient 5xx was not retried into a promotion (exit ${smoke_rc}, $(lookups transient-then-ok) lookups, delays ${transient_delays[*]:-none}): ${transient_out}"
fi

# Case 17: the case most likely to be got wrong. GitHub returns 403 for rate limiting
# *and* for permission denial, and they belong on opposite sides. This is the rate-limit
# 403, so it must be retried for the whole budget — never the immediate stop of case 15b
# — even though the status code is identical.
mkdir -p "$fixture_dir/smoke-rate-limit-403"
printf '%s\n' '[]' >"$fixture_dir/smoke-rate-limit-403/run-list.json"
: >"$fixture_dir/smoke-rate-limit-403/fail-run-list.all"
printf 'gh: API rate limit exceeded for 1.2.3.4 (HTTP 403)\n' \
  >"$fixture_dir/smoke-rate-limit-403/fail-message"
smoke_rc="$(run_smoke_case rate-limit-403 6 IBEX_SMOKE_RUN_INTERVAL=2 \
  IBEX_SMOKE_BACKOFF_BASE=10 IBEX_SMOKE_BACKOFF_MAX=80)"
ratelimit_out="$(cat "$fixture_dir/smoke-rate-limit-403/stdout")"
ratelimit_lookups="$(lookups rate-limit-403)"
if [[ "$smoke_rc" == 0 ]] &&
  [[ ! -s "$fixture_dir/smoke-rate-limit-403/github-output" ]] &&
  (( ratelimit_lookups >= 2 && ratelimit_lookups <= 6 )) &&
  grep -Fq 'could not be established' <<<"$ratelimit_out" &&
  ! grep -Fq 'failed permanently' <<<"$ratelimit_out"; then
  pass "a rate-limit 403 is retried for the whole budget, not classified permanent like a permission 403"
else
  bad "a rate-limit 403 was classified permanent or stopped being retried (${ratelimit_lookups} lookups): ${ratelimit_out}"
fi

# --- security-integration-p35 refreshes memory dependencies ----------------
# The memory dependency sync must be executable and unconditional, and must run
# before the memory server starts. Guarding it behind any enclosing conditional
# (if/for/while/case) or a same-line/continued &&, || or pipe lets a stale
# services/memory/.venv skip the refresh and keep the previous apierror-py
# wheel. The analyzer ignores comments, heredoc bodies and quoted strings, then
# reports: missing (no executable sync), guarded (a conditional/control operator
# encloses the call), unordered (no uvicorn app.main:app start follows the
# call), or unguarded (executable, unconditional, and before memory starts).
memory_sync_script_state() {
  local script="$1"
  awk '
    function strip_comment(line,   i, n, c, quote, out) {
      n = length(line); quote = ""; out = ""
      for (i = 1; i <= n; i++) {
        c = substr(line, i, 1)
        if (quote != "") {
          out = out c
          if (c == "\\" && quote == "\"" && i < n) {
            i++; out = out substr(line, i, 1); continue
          }
          if (c == quote) quote = ""
          continue
        }
        if (c == "\"" || c == "\047") { quote = c; out = out c; continue }
        if (c == "\\") {
          out = out c
          if (i < n) { i++; out = out substr(line, i, 1) }
          continue
        }
        if (c == "#" && (i == 1 || substr(line, i - 1, 1) ~ /[[:space:];&|()]/)) break
        out = out c
      }
      return out
    }
    function lex(line,   i, n, c, two, cur, inword, quote) {
      split("", TOK); NTOK = 0
      cur = ""; inword = 0; quote = ""
      n = length(line)
      for (i = 1; i <= n; i++) {
        c = substr(line, i, 1)
        if (quote != "") {
          cur = cur c
          if (c == "\\" && quote == "\"" && i < n) {
            i++; cur = cur substr(line, i, 1); continue
          }
          if (c == quote) quote = ""
          continue
        }
        if (c == "\"" || c == "\047") { quote = c; cur = cur c; inword = 1; continue }
        if (c == "\\") {
          if (i < n) { i++; cur = cur substr(line, i, 1); inword = 1 }
          else { cur = cur c; inword = 1 }
          continue
        }
        if (c ~ /[[:space:]]/) {
          if (inword) { TOK[++NTOK] = cur; cur = ""; inword = 0 }
          continue
        }
        if (c == "&" && (substr(line, i + 1, 1) ~ /[0-9-]/ ||
            (i > 1 && substr(line, i - 1, 1) ~ /[<>]/))) {
          cur = cur c; inword = 1; continue
        }
        if (c == ";" || c == "&" || c == "|" || c == "(" || c == ")") {
          if (inword) { TOK[++NTOK] = cur; cur = ""; inword = 0 }
          two = substr(line, i, 2)
          if (two == "&&" || two == "||" || two == ";;") { TOK[++NTOK] = two; i++ }
          else { TOK[++NTOK] = c }
          continue
        }
        cur = cur c; inword = 1
      }
      if (inword) TOK[++NTOK] = cur
    }
    function unquote(token,   s) {
      s = token
      gsub(/^["\047]|["\047]$/, "", s)
      return s
    }
    function heredoc_delimiter(code,   s) {
      if (match(code, /<<-?[[:space:]]*["\047]?[A-Za-z_][A-Za-z0-9_]*["\047]?/)) {
        s = substr(code, RSTART, RLENGTH)
        sub(/^<<-?[[:space:]]*/, "", s)
        gsub(/["\047]/, "", s)
        return s
      }
      return ""
    }
    BEGIN {
      depth = 0; at_cmd_start = 1; cmd_pre_guarded = 0; current_cmd = ""
      group_sp = 0
      carry = 0; sync_count = 0; sync_first_line = 0; sync_guarded = 0
      uv_count = 0; in_heredoc = 0; heredoc_end = ""
    }
    {
      if (in_heredoc) {
        if ($0 == heredoc_end) in_heredoc = 0
        next
      }
      code = strip_comment($0)
      backslash_cont = (code ~ /\\[[:space:]]*$/)
      if (backslash_cont) sub(/\\[[:space:]]*$/, "", code)
      if (code ~ /^[[:space:]]*$/) {
        if (!carry) { at_cmd_start = 1; cmd_pre_guarded = 0; current_cmd = "" }
        next
      }
      if (!carry) { at_cmd_start = 1; cmd_pre_guarded = 0; current_cmd = "" }
      if (code ~ /(^|[[:space:]\/])uvicorn[[:space:]]+app\.main:app([[:space:]]|$)/)
        uvicorn_lines[++uv_count] = NR
      lex(code)
      for (i = 1; i <= NTOK; i++) {
        tok = TOK[i]
        if (tok == "if" || tok == "for" || tok == "while" ||
            tok == "until" || tok == "case") {
          depth++; at_cmd_start = 1; current_cmd = ""; continue
        }
        if (tok == "fi" || tok == "done" || tok == "esac") {
          if (depth > 0) depth--
          at_cmd_start = 1; cmd_pre_guarded = 0; current_cmd = ""; continue
        }
        if (tok == "then" || tok == "do" || tok == "else" || tok == "elif") {
          at_cmd_start = 1; cmd_pre_guarded = 0; current_cmd = ""; continue
        }
        if (tok == ";" || tok == ";;") {
          at_cmd_start = 1; cmd_pre_guarded = 0; current_cmd = ""; continue
        }
        if (tok == "&&" || tok == "||" || tok == "|") {
          at_cmd_start = 1; cmd_pre_guarded = 1; current_cmd = ""; continue
        }
        if (tok == "&") {
          at_cmd_start = 1; cmd_pre_guarded = 0; current_cmd = ""; continue
        }
        if (tok == "(" || tok == "{") {
          inherited_guard = (cmd_pre_guarded ||
            (group_sp > 0 && group_stack[group_sp])) ? 1 : 0
          group_sp++
          group_type[group_sp] = tok
          group_stack[group_sp] = inherited_guard
          at_cmd_start = 1; current_cmd = ""; continue
        }
        if (tok == ")" || tok == "}") {
          if (group_sp > 0 && group_type[group_sp] == tok) group_sp--
          at_cmd_start = 1; cmd_pre_guarded = 0; current_cmd = ""; continue
        }
        if (at_cmd_start) {
          if (tok ~ /^[A-Za-z_][A-Za-z0-9_]*=/) continue
          current_cmd = tok; at_cmd_start = 0
        }
        path = unquote(tok)
        if (path ~ /(^|\/)memory-uv-sync\.sh$/) {
          cmd_base = unquote(current_cmd)
          is_shell = (cmd_base ~ /(^|\/)(bash|sh|zsh)$/ ||
            cmd_base == "source" || cmd_base == ".")
          if (is_shell || tok == current_cmd) {
            sync_count++
            if (sync_first_line == 0) sync_first_line = NR
            if (depth > 0 || cmd_pre_guarded) sync_guarded = 1
            else if (group_sp > 0 && group_stack[group_sp]) sync_guarded = 1
          }
        }
      }
      last = (NTOK > 0) ? TOK[NTOK] : ""
      ended_op = (last == "&&" || last == "||" || last == "|")
      carry = backslash_cont || ended_op
      delim = heredoc_delimiter(code)
      if (delim != "") { heredoc_end = delim; in_heredoc = 1 }
    }
    END {
      if (sync_count == 0) { print "missing"; exit }
      if (sync_guarded) { print "guarded"; exit }
      memory_line = 0
      for (j = 1; j <= uv_count; j++) {
        if (uvicorn_lines[j] > sync_first_line) { memory_line = uvicorn_lines[j]; break }
      }
      if (memory_line == 0) { print "unordered"; exit }
      print "unguarded"
    }
  ' "$script"
}
security_p35="$ROOT/infra/scripts/security-integration-p35.sh"
memory_sync_state="$(memory_sync_script_state "$security_p35")"
if [[ "$memory_sync_state" == "unguarded" ]]; then
  pass "security-integration-p35 runs memory-uv-sync.sh unconditionally before memory starts"
else
  bad "security-integration-p35 memory-uv-sync.sh is ${memory_sync_state} instead of unconditional before memory starts"
fi

# Fixtures proved against the guard: shapes a regression could hide behind.
expect_memory_sync_state() {
  local name="$1" expected="$2" state
  local fixture="$fixture_dir/memory-sync-$name.sh"
  cat >"$fixture"
  state="$(memory_sync_script_state "$fixture")"
  if [[ "$state" == "$expected" ]]; then
    pass "memory-uv-sync guard reports $expected for $name"
  else
    bad "memory-uv-sync guard reported $state for $name instead of $expected"
  fi
}
expect_memory_sync_state if_single_bracket_variable_e guarded <<'EOF'
if [ -e "$MEMORY_DIR/.venv" ]
then
  bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
fi
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state for_loop guarded <<'EOF'
for _ in 1; do
  bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
done
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state while_loop guarded <<'EOF'
while false; do
  bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
done
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state case_branch guarded <<'EOF'
case "$mode" in
  sync)
    bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
    ;;
esac
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state same_line_and guarded <<'EOF'
[[ ! -d .venv ]] && bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state same_line_or guarded <<'EOF'
[[ -d .venv ]] || bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state pipe guarded <<'EOF'
printf x | bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state continued_and guarded <<'EOF'
[[ ! -d .venv ]] &&
  bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state backslash_continued_and guarded <<'EOF'
[[ ! -d .venv ]] \
  && bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state multiline_and_subshell guarded <<'EOF'
[[ ! -d .venv ]] && (
  bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
)
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state multiline_and_brace guarded <<'EOF'
[[ ! -d .venv ]] && {
  bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
}
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state nested_groups_inherit_guard guarded <<'EOF'
[[ ! -d .venv ]] && {
  (
    bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
  )
}
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state unconditional_subshell unguarded <<'EOF'
(
  bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
)
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state commented_out_sync missing <<'EOF'
# bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
uvicorn app.main:app --port "$MEMORY_PORT"
EOF
expect_memory_sync_state sync_after_memory_start unordered <<'EOF'
uvicorn app.main:app --port "$MEMORY_PORT"
bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
EOF
expect_memory_sync_state comment_guard_ignored unguarded <<'EOF'
# if [[ ! -d .venv ]]; then
bash "$ROOT/infra/scripts/memory-uv-sync.sh" >/dev/null
uvicorn app.main:app --port "$MEMORY_PORT"
EOF

if (( fail != 0 )); then
  echo "CI tiering policy tests failed" >&2
  exit 1
fi

echo "CI tiering policy tests passed"
