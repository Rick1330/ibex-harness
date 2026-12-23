#!/usr/bin/env bash
# Run packages/mcp_runtime unit tests and the shared packages/apierror_py tests
# (apierror-py is a mcp-runtime dependency).
#
# Invoked from infra/scripts/mcp-operator-test-ci.sh only: that is the single
# place ci.yml runs it, so both shared package suites run once per CI run rather
# than in both MCP service jobs (mcp-memory-test-ci.sh is invoked twice in
# ci.yml).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PKG_DIR="$ROOT/packages/mcp_runtime"

if [[ ! -f "$PKG_DIR/pyproject.toml" ]]; then
  echo "packages/mcp_runtime not present — failing mcp_runtime tests" >&2
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required for mcp_runtime CI (install: https://docs.astral.sh/uv/)" >&2
  exit 1
fi

cd "$PKG_DIR"
uv sync --frozen --extra dev  # NOSONAR shell:S8541
.venv/bin/ruff check src tests
.venv/bin/pytest -q
# Shared error-envelope/body-limit tests (apierror-py is a mcp-runtime dependency).
PYTHONPATH="$ROOT/packages/apierror_py/src" .venv/bin/pytest -q "$ROOT/packages/apierror_py/tests"
