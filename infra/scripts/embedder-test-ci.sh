#!/usr/bin/env bash
# Run services/embedder unit tests when the Python service is present (G4.M1+).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
EMBEDDER_DIR="$ROOT/services/embedder"

if [[ ! -f "$EMBEDDER_DIR/pyproject.toml" ]]; then
  echo "services/embedder not present — skipping embedder tests"
  exit 0
fi

cd "$EMBEDDER_DIR"
bash "$ROOT/infra/scripts/embedder-uv-sync.sh"
.venv/bin/ruff check app tests
# REDIS_URL is provided by the CI pinned redis:7.4.2 service; local runs skip @pytest.mark.redis when unreachable.
export REDIS_URL="${REDIS_URL:-redis://127.0.0.1:6379/0}"
.venv/bin/pytest -q \
  --cov=app \
  --cov-report=xml:coverage-embedder.xml \
  --cov-report=term-missing \
  --cov-fail-under=95
