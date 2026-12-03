#!/usr/bin/env bash
# Generate or verify the Go NOTICE inventory in engineering/THIRD-PARTY-NOTICES.md.
#
#   infra/scripts/generate-third-party-notices.sh --check   # default; exit 1 on drift
#   infra/scripts/generate-third-party-notices.sh --write   # rewrite the generated block
#
# Why only Go: Apache-2.0 section 4(d) requires a NOTICE file to travel with a distributed
# work, and the Go binaries link modules whose NOTICE text is nowhere in the image. Node and
# Python licence texts do ship inside the packages themselves (dist-info licenses/, npm
# tarballs), so they are bundled by the build rather than summarised here.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TARGET="$ROOT/engineering/THIRD-PARTY-NOTICES.md"

mode="check"
case "${1:---check}" in
  --check) mode="check" ;;
  --write) mode="write" ;;
  -h | --help)
    sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 0
    ;;
  *)
    printf 'usage: %s [--check|--write]\n' "$0" >&2
    exit 2
    ;;
esac

[[ -f "$TARGET" ]] || { printf 'missing %s\n' "$TARGET" >&2; exit 1; }

if ! command -v go >/dev/null 2>&1; then
  # The guard cannot prove drift without the toolchain, so it reports that instead of passing.
  printf 'go not found; cannot verify the Go NOTICE inventory\n' >&2
  exit 1
fi

# Use the toolchain the module declares, not whatever is installed. The inventory is derived
# from the resolved module graph, and `go 1.26` and `go 1.27` do not resolve the same set: a
# local run on a newer toolchain generated a block that the pinned CI toolchain called drift.
go_version="$(sed -n 's/^go \([0-9][0-9.]*\)$/\1/p' "$ROOT/go.mod" | head -1)"
if [[ -n "$go_version" ]]; then
  export GOTOOLCHAIN="go${go_version}"
fi

# Load the module graph once and fail loudly. A previous version used `|| true`, so a broken
# module graph produced an empty list and --write replaced the committed notices with "no
# module carries a NOTICE file" while exiting successfully.
# `go list -m` reports Dir only for modules that are present in the module cache. On a cold
# runner every Dir is empty, so the inventory silently contained four modules instead of
# twelve and the check called a correct tree drift. Download when the graph is cold.
# Unconditional: `go list -m` reports Dir only for modules present in the cache, and a cold
# runner otherwise yields an inventory of four modules where the tree has twelve. The command
# is idempotent and near-instant when the cache is warm.
#
# `go mod download` writes go.sum entries for the whole graph, which `go mod tidy` then
# removes -- the check would leave the tree untidy and fail the job that verifies tidiness.
# Snapshot the module files and restore them on exit, whatever the outcome.
sum_backup="$(mktemp)"
cp "$ROOT/go.sum" "$sum_backup"
restore_module_files() {
  cp "$sum_backup" "$ROOT/go.sum"
  rm -f "$sum_backup"
}
trap restore_module_files EXIT

(cd "$ROOT" && go mod download all) || {
  printf 'go mod download failed; cannot read module notice files\n' >&2
  exit 1
}

# `.Main` is excluded explicitly: the project is not a third-party dependency, and the main
# module resolves to the checkout root, whose NOTICE is this very file.
modules="$(cd "$ROOT" && go list -m -f '{{if not .Main}}{{.Path}}	{{.Version}}	{{.Dir}}{{end}}' all)" || {
  printf 'go list failed; refusing to generate or verify the notice inventory\n' >&2
  exit 1
}

if [[ -z "$modules" ]]; then
  printf 'go list returned no modules; refusing to treat that as an empty inventory\n' >&2
  exit 1
fi

# notice_file <dir>: print the notice file that exists, preferring NOTICE.
notice_file() {
  local dir="$1"
  if [[ -n "$dir" && -f "$dir/NOTICE" ]]; then
    printf '%s' "$dir/NOTICE"
  elif [[ -n "$dir" && -f "$dir/NOTICE.txt" ]]; then
    printf '%s' "$dir/NOTICE.txt"
  fi
}

render() {
  local rows=0 path version dir notice
  printf 'Generated from `go list -m all`. Do not edit by hand.\n\n'
  printf 'This block covers the material that ships **without its own licence text**: Go modules\n'
  printf 'carrying a `NOTICE` or `NOTICE.txt`, which Apache-2.0 section 4(d) requires to travel\n'
  printf 'with the binary. Node and Python texts ship inside their packages and are bundled by the\n'
  printf 'build.\n\n'

  while IFS=$'\t' read -r path version dir; do
    notice="$(notice_file "$dir")"
    [[ -n "$notice" ]] || continue
    if [[ "$rows" -eq 0 ]]; then
      printf '| Module | Version | Notice file |\n|---|---|---|\n'
    fi
    printf '| `%s` | %s | %s |\n' "$path" "${version:--}" "${notice#"$dir"/}"
    rows=$((rows + 1))
  done <<<"$modules"

  if [[ "$rows" -eq 0 ]]; then
    printf 'No module in the graph carries a notice file.\n'
    return
  fi

  printf '\nNotice text for each module follows.\n'

  while IFS=$'\t' read -r path version dir; do
    notice="$(notice_file "$dir")"
    [[ -n "$notice" ]] || continue
    printf '\n### %s %s\n\n```text\n' "$path" "${version:--}"
    sed -e 's/[[:space:]]*$//' "$notice"
    printf '```\n'
  done <<<"$modules"
}

generated="$(render)"

# Marker handling is done in Python: passing multi-line notice text through `awk -v` made the
# shell interpret backslash escapes inside a dependency's notice, which silently corrupted it.
python3 - "$TARGET" "$mode" <<PYEOF
import pathlib, sys

target = pathlib.Path(sys.argv[1])
mode = sys.argv[2]
generated = $(printf '%s' "$generated" | python3 -c 'import sys,json;print(json.dumps(sys.stdin.read()))')

BEGIN = "<!-- BEGIN GENERATED -->"
END = "<!-- END GENERATED -->"

text = target.read_text()
start = text.find(BEGIN)
stop = text.find(END)
if start == -1 or stop == -1:
    sys.exit(f"{target}: generated markers not found")

current = text[start + len(BEGIN):stop].strip("\n")

if mode == "write":
    target.write_text(text[:start + len(BEGIN)] + "\n\n" + generated.rstrip("\n") + "\n\n" + text[stop:])
    print(f"rewrote the generated block in {target.name}")
    raise SystemExit(0)

if current == generated.strip("\n"):
    print("third-party notices: generated block is current")
    raise SystemExit(0)

print("third-party notices: generated block is stale", file=sys.stderr)
print("run: infra/scripts/generate-third-party-notices.sh --write", file=sys.stderr)
import difflib
for line in difflib.unified_diff(
    current.splitlines(), generated.strip("\n").splitlines(),
    fromfile="committed", tofile="regenerated", lineterm="",
):
    print(line, file=sys.stderr)
raise SystemExit(1)
PYEOF
