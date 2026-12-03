#!/usr/bin/env bash
# Generate or verify the Go NOTICE inventory in engineering/THIRD-PARTY-NOTICES.md.
#
#   infra/scripts/generate-third-party-notices.sh --check   # default; exit 1 on drift
#   infra/scripts/generate-third-party-notices.sh --write   # rewrite the generated block
#
# Why only Go: Apache-2.0 section 4(d) requires a NOTICE file to travel with a distributed
# work, and the Go binaries link modules whose NOTICE text is nowhere in the image. Node and
# Python license texts do ship inside the packages themselves (dist-info licenses/, npm
# tarballs), so they are bundled by the build rather than summarised here. This script exists
# for the material no artifact carries on its own.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TARGET="$ROOT/engineering/THIRD-PARTY-NOTICES.md"
MARKER_BEGIN='<!-- BEGIN GENERATED -->'
MARKER_END='<!-- END GENERATED -->'

mode="check"
case "${1:---check}" in
  --check) mode="check" ;;
  --write) mode="write" ;;
  -h | --help)
    sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 0
    ;;
  *)
    printf 'usage: %s [--check|--write]\n' "$0" >&2
    exit 2
    ;;
esac

if [[ ! -f "$TARGET" ]]; then
  printf 'missing %s\n' "$TARGET" >&2
  exit 1
fi

if ! command -v go >/dev/null 2>&1; then
  # No toolchain: the guard cannot prove drift, so it reports that instead of passing.
  printf 'go not found; cannot verify the Go NOTICE inventory\n' >&2
  exit 1
fi

render() {
  printf 'Generated from `go list -m -deps all`. Do not edit by hand.\n\n'
  printf 'This block covers the material that ships **without its own license text**: Go modules\n'
  printf 'carrying a `NOTICE` file, which Apache-2.0 section 4(d) requires to travel with the\n'
  printf 'binary. Node and Python texts ship inside their packages and are bundled by the build.\n\n'

  local rows=0
  while IFS=$'\t' read -r path version dir; do
    [[ -n "$dir" && -f "$dir/NOTICE" ]] || continue
    if [[ "$rows" -eq 0 ]]; then
      printf '| Module | Version | NOTICE present |\n|---|---|---|\n'
    fi
    printf '| `%s` | %s | yes |\n' "$path" "${version:--}"
    rows=$((rows + 1))
  done < <(cd "$ROOT" && go list -m -f '{{.Path}}	{{.Version}}	{{.Dir}}' all 2>/dev/null || true)

  if [[ "$rows" -eq 0 ]]; then
    printf 'No module in the graph carries a NOTICE file.\n'
  else
    printf '\nNOTICE text for each module follows.\n'
  fi

  while IFS=$'\t' read -r path version dir; do
    [[ -n "$dir" && -f "$dir/NOTICE" ]] || continue
    printf '\n### %s %s\n\n```text\n' "$path" "${version:--}"
    sed -e 's/[[:space:]]*$//' "$dir/NOTICE"
    printf '```\n'
  done < <(cd "$ROOT" && go list -m -f '{{.Path}}	{{.Version}}	{{.Dir}}' all 2>/dev/null || true)
}

generated="$(render)"

if [[ "$mode" == "write" ]]; then
  tmp="$(mktemp)"
  trap 'rm -f "$tmp"' EXIT
  awk -v begin="$MARKER_BEGIN" -v end="$MARKER_END" -v body="$generated" '
    $0 == begin { print; print body; skip = 1; next }
    $0 == end { skip = 0 }
    !skip { print }
  ' "$TARGET" >"$tmp"
  mv "$tmp" "$TARGET"
  printf 'rewrote the generated block in %s\n' "${TARGET#"$ROOT"/}"
  exit 0
fi

current="$(awk -v begin="$MARKER_BEGIN" -v end="$MARKER_END" '
  $0 == begin { inside = 1; next }
  $0 == end { inside = 0 }
  inside { print }
' "$TARGET")"

if [[ "$current" == "$generated" ]]; then
  printf 'third-party notices: generated block is current\n'
  exit 0
fi

printf 'third-party notices: generated block is stale\n' >&2
printf 'run: infra/scripts/generate-third-party-notices.sh --write\n' >&2
diff -u <(printf '%s\n' "$current") <(printf '%s\n' "$generated") >&2 || true
exit 1
