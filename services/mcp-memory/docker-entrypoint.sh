#!/bin/sh
# Bind from the validated IBEX_MCP_HOST so the listening socket cannot diverge
# from the settings check; an unset value must fail here, not bind a wildcard.
set -eu
exec uvicorn app.main:app \
  --host "${IBEX_MCP_HOST:?IBEX_MCP_HOST must be set}" \
  --port "${IBEX_MCP_PORT}"
