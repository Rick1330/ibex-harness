#!/usr/bin/env bash
# Run packages/ibex_jcs unit tests (shared RFC 8785 canonicalization).
#
# Invoked from infra/scripts/mcp-operator-test-ci.sh only: that is the single
# place ci.yml runs it, so the shared package suite runs once per CI run rather
# than once per service that imports it.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PKG_DIR="$ROOT/packages/ibex_jcs"

if [[ ! -f "$PKG_DIR/pyproject.toml" ]]; then
  echo "packages/ibex_jcs not present — failing ibex_jcs tests" >&2
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required for ibex_jcs CI (install: https://docs.astral.sh/uv/)" >&2
  exit 1
fi

cd "$PKG_DIR"
uv sync --frozen --extra dev  # NOSONAR shell:S8541
.venv/bin/ruff check src tests
.venv/bin/pytest -q
