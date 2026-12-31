#!/usr/bin/env bash
# Fail closed if services/context locked deps cannot be synced with uv.
set -euo pipefail

CONTEXT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../services/context" && pwd)"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required for context CI (install: https://docs.astral.sh/uv/)" >&2
  exit 1
fi
if [[ ! -f "$CONTEXT_DIR/uv.lock" ]]; then
  echo "missing $CONTEXT_DIR/uv.lock — commit the lockfile" >&2
  exit 1
fi

WHEEL_DIR="$(mktemp -d)"
trap 'rm -rf "$WHEEL_DIR"' EXIT
bash "$(dirname "${BASH_SOURCE[0]}")/build-ibex-credentials-wheel.sh" "$WHEEL_DIR"
bash "$(dirname "${BASH_SOURCE[0]}")/build-ibex-jcs-wheel.sh" "$WHEEL_DIR"
bash "$(dirname "${BASH_SOURCE[0]}")/build-ibex-async-db-wheel.sh" "$WHEEL_DIR"

cd "$CONTEXT_DIR"
# Wheels only: --no-build blocks third-party sdist setup.py execution (Sonar S8541).
# --no-install-project: tests import via pyproject pythonpath=["."].
uv sync --frozen --no-build --extra dev --no-install-project \
  --find-links "$WHEEL_DIR" \
  --no-install-package ibex-credentials \
  --no-install-package ibex-jcs \
  --no-install-package ibex-async-db
uv pip install --python "$CONTEXT_DIR/.venv/bin/python" --no-cache \
  --no-deps --no-index --find-links "$WHEEL_DIR" \
  "ibex-credentials==0.1.0" "ibex-jcs==0.1.0" "ibex-async-db==0.1.0"
