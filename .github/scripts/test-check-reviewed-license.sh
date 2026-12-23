#!/usr/bin/env bash
# Regression tests for check-reviewed-license.sh.
#
# Each case builds a throwaway module tree and stubs `go`, so no Go toolchain, module
# download, or network is needed. A refusal must name its own reason.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$ROOT/check-reviewed-license.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

PACKAGE="example.com/mod/lib/pkg"
MODULE_DIR="$WORK/case/mod"
PACKAGE_DIR="$MODULE_DIR/lib/pkg"
NOTICE='Licensed under the Example License; see https://example.com/license.'
NOTICE_SHA256="$(printf '%s\n' "$NOTICE" | sha256sum | cut -d' ' -f1)"

mkdir -p "$WORK/bin"
cat > "$WORK/bin/go" <<'STUB'
#!/usr/bin/env bash
set -uo pipefail
if [[ "$*" == "list -deps ./a/... ./b/..." ]]; then
  cat "$GO_STUB_DIR/deps"
  exit "$(cat "$GO_STUB_DIR/deps_status")"
fi
if [[ "${1:-} ${2:-}" == "list -f" && "${*: -1}" == "example.com/mod/lib/pkg" ]]; then
  cat "$GO_STUB_DIR/dirs"
  exit "$(cat "$GO_STUB_DIR/dirs_status")"
fi
printf 'stub go: unhandled invocation: %s\n' "$*" >&2
exit 99
STUB
chmod +x "$WORK/bin/go"

failures=0

# A scanned module whose root LICENSE is the reviewed notice, with a README beside the package.
reset_case() {
  rm -rf "$WORK/case"
  mkdir -p "$PACKAGE_DIR"
  printf '%s\n' "$NOTICE" > "$MODULE_DIR/LICENSE"
  printf 'Readme\n' > "$PACKAGE_DIR/README.md"
  printf '%s|%s\n' "$PACKAGE_DIR" "$MODULE_DIR" > "$WORK/case/dirs"
  printf '0' > "$WORK/case/dirs_status"
  printf '%s\n' fmt example.com/other "$PACKAGE" > "$WORK/case/deps"
  printf '0' > "$WORK/case/deps_status"
  patterns=(./a/... ./b/...)
}

# The timeout turns a directory walk that never ends into a failure.
expect() {
  local name="$1" expected_status="$2" expected_text="$3"
  local status=0
  env PATH="$WORK/bin:$PATH" GO_STUB_DIR="$WORK/case" \
    timeout 30 bash "$SCRIPT" "$PACKAGE" "$NOTICE_SHA256" "${patterns[@]}" \
    > "$WORK/out" 2>&1 || status=$?
  if [[ "$status" -ne "$expected_status" ]] || ! grep -qF "$expected_text" "$WORK/out"; then
    printf 'FAIL %s: exit %s, expected %s with: %s\n' \
      "$name" "$status" "$expected_status" "$expected_text"
    sed 's/^/  | /' "$WORK/out"
    failures=$((failures + 1))
    return
  fi
  printf 'ok   %s\n' "$name"
}

reset_case
expect "accepted license" 0 "matches the reviewed text"

reset_case
rm "$MODULE_DIR/LICENSE"
expect "missing license" 1 "missing license file: $MODULE_DIR/LICENSE"

reset_case
printf 'Another license.\n' > "$MODULE_DIR/LICENSE"
expect "disallowed root license" 1 "license text changed: $MODULE_DIR/LICENSE"

reset_case
printf 'Commercial use is not permitted.\n' >> "$MODULE_DIR/LICENSE"
expect "mixed text" 1 "license text changed: $MODULE_DIR/LICENSE"

for file in LICENSE License.md licence.txt Unlicense Unlicence Copying.lesser Notice; do
  reset_case
  printf 'Other terms.\n' > "$PACKAGE_DIR/$file"
  expect "package-local disallowed license: $file" 1 "unreviewed license file: $PACKAGE_DIR/$file"
done

reset_case
printf 'Other terms.\n' > "$MODULE_DIR/lib/COPYING"
expect "disallowed license in a directory between" 1 \
  "unreviewed license file: $MODULE_DIR/lib/COPYING"

reset_case
printf 'Other terms.\n' > "$MODULE_DIR/COPYING"
expect "second license in the module root" 1 \
  "unreviewed license file: $MODULE_DIR/COPYING"

reset_case
mkdir -p "$MODULE_DIR/python"
printf 'Other terms.\n' > "$MODULE_DIR/python/LICENSE"
expect "license elsewhere in the module is accepted" 0 "matches the reviewed text"

# The directories are still printed, so only the exit status can stop the check.
reset_case
printf '1' > "$WORK/case/dirs_status"
expect "package lookup failure" 1 "go list failed for $PACKAGE"

reset_case
printf '%s|\n' "$PACKAGE_DIR" > "$WORK/case/dirs"
expect "empty module directory" 1 "go list printed no directory for $PACKAGE"

reset_case
printf '|%s\n' "$MODULE_DIR" > "$WORK/case/dirs"
expect "empty package directory" 1 "go list printed no directory for $PACKAGE"

reset_case
printf '%s|%s\n' "$WORK/case/mod-other/pkg" "$MODULE_DIR" > "$WORK/case/dirs"
expect "package outside the module" 1 \
  "$WORK/case/mod-other/pkg is not below the module root $MODULE_DIR"

# The ignore flag skips these two along with the reviewed package.
for sibling in "$PACKAGE/sub" "$PACKAGE-extra"; do
  reset_case
  printf '%s\n' "$sibling" >> "$WORK/case/deps"
  expect "sibling under the ignored path: $sibling" 1 \
    "unreviewed package under the ignored path: $sibling"
done

reset_case
printf '%s\n' "example.org/$PACKAGE/sub" >> "$WORK/case/deps"
expect "unrelated package that contains the path is accepted" 0 "matches the reviewed text"

# A regular expression would read the dot in the path as any character.
reset_case
printf '%s\n' "examplexcom/mod/lib/pkg/sub" >> "$WORK/case/deps"
expect "path is compared literally" 0 "matches the reviewed text"

# The listing is still printed, so only the exit status can stop the check.
reset_case
printf '1' > "$WORK/case/deps_status"
expect "dependency listing failure" 1 "go list -deps failed for ./a/... ./b/..."

reset_case
printf '%s\n' fmt example.com/other > "$WORK/case/deps"
expect "stale exception" 1 "stale license exception: $PACKAGE is not a dependency"

reset_case
patterns=()
expect "no scanned package pattern" 1 "usage: check-reviewed-license.sh"

if [[ "$failures" -ne 0 ]]; then
  printf '\n%s check-reviewed-license test(s) failed\n' "$failures"
  exit 1
fi
printf '\nAll check-reviewed-license tests passed\n'
