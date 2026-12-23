#!/usr/bin/env bash
# Fail closed if mcp-memory locked deps cannot be synced with uv.
set -euo pipefail

MCP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../services/mcp-memory" && pwd)"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required for mcp-memory CI (install: https://docs.astral.sh/uv/)" >&2
  exit 1
fi
if [[ ! -f "$MCP_DIR/uv.lock" ]]; then
  echo "missing $MCP_DIR/uv.lock — commit the lockfile" >&2
  exit 1
fi

WHEEL_DIR="$MCP_DIR/.wheels"
bash "$(dirname "${BASH_SOURCE[0]}")/build-apierror-py-wheel.sh" "$WHEEL_DIR"
bash "$(dirname "${BASH_SOURCE[0]}")/build-authclient-wheel.sh" "$WHEEL_DIR"
bash "$(dirname "${BASH_SOURCE[0]}")/build-mcp-runtime-wheel.sh" "$WHEEL_DIR"
bash "$(dirname "${BASH_SOURCE[0]}")/build-mcp-tool-descriptors-wheel.sh" "$WHEEL_DIR"

cd "$MCP_DIR"
uv sync --frozen --no-build --extra dev --no-install-project \
  --find-links "$WHEEL_DIR" --no-install-package apierror-py --no-install-package authclient \
  --no-install-package mcp-runtime \
  --no-install-package mcp-tool-descriptors
uv pip install --no-cache --force-reinstall --no-index --no-deps --find-links "$WHEEL_DIR" \
  "$WHEEL_DIR"/apierror_py-*.whl "authclient==0.1.5" \
  "$WHEEL_DIR"/mcp_runtime-*.whl "$WHEEL_DIR"/mcp_tool_descriptors-*.whl
