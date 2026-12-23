#!/usr/bin/env bash
# Pin the license text of one Go package that the license check ignores.
#
# Passes only when the module root's LICENSE has the reviewed SHA-256 and no other license
# file lies between the package and the module root. File names are the ones go-licenses
# reads, without README. `go-licenses --ignore` matches by prefix, so a dependency of the
# scanned packages that it would skip along with the reviewed one is refused too.
# Run from the module that depends on the package.
set -euo pipefail

if [[ "$#" -lt 3 ]]; then
  echo "usage: check-reviewed-license.sh <import path> <sha256> <scanned package pattern>..." >&2
  exit 1
fi

package="$1"
reviewed_sha256="$2"
shift 2
fail=0

if ! deps="$(go list -deps "$@")"; then
  echo "go list -deps failed for $*" >&2
  exit 1
fi
found=0
while IFS= read -r dep; do
  if [[ "$dep" == "$package" ]]; then
    found=1
  elif [[ "$dep" == "$package"* ]]; then
    echo "unreviewed package under the ignored path: $dep" >&2
    fail=1
  fi
done <<< "$deps"
if [[ "$found" -eq 0 ]]; then
  echo "stale license exception: $package is not a dependency of $*" >&2
  exit 1
fi

if ! dirs="$(go list -f '{{.Dir}}|{{with .Module}}{{.Dir}}{{end}}' "$package")"; then
  echo "go list failed for $package" >&2
  exit 1
fi
IFS='|' read -r package_dir module_dir <<< "$dirs"
if [[ -z "$package_dir" || -z "$module_dir" ]]; then
  echo "go list printed no directory for $package" >&2
  exit 1
fi
if [[ "$package_dir/" != "$module_dir"/* ]]; then
  echo "$package_dir is not below the module root $module_dir" >&2
  exit 1
fi

license="$module_dir/LICENSE"
dir="$package_dir"
while true; do
  files="$(find -L "$dir" -maxdepth 1 -type f \( -iname 'LICENSE*' -o -iname 'LICENCE*' \
    -o -iname 'UNLICENSE*' -o -iname 'UNLICENCE*' -o -iname 'COPYING*' -o -iname 'NOTICE*' \))"
  while IFS= read -r file; do
    [[ -z "$file" || "$file" == "$license" ]] && continue
    echo "unreviewed license file: $file" >&2
    fail=1
  done <<< "$files"
  [[ "$dir" == "$module_dir" ]] && break
  dir="$(dirname "$dir")"
done

if [[ ! -f "$license" ]]; then
  echo "missing license file: $license" >&2
  exit 1
fi
actual_sha256="$(sha256sum < "$license" | cut -d' ' -f1)"
if [[ "$actual_sha256" != "$reviewed_sha256" ]]; then
  echo "license text changed: $license has SHA-256 $actual_sha256, reviewed $reviewed_sha256" >&2
  fail=1
fi

if [[ "$fail" -ne 0 ]]; then
  echo "Review these before changing the license exception for $package." >&2
  exit 1
fi
echo "$license matches the reviewed text"
