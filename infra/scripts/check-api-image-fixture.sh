#!/usr/bin/env bash
# Prove the built management API image can read the model-pattern golden.
#
# app/schemas/model_pattern_normalize.py loads
# packages/modelpolicy/testdata/model_pattern_golden.json at runtime, resolved
# from Path(__file__).parents[4], i.e. /app/packages/... inside the image. The
# file is data, not an import, so only a run inside the image proves the copy
# exists and is readable by the account the server runs as; a source grep cannot.
#
# Usage:
#   infra/scripts/check-api-image-fixture.sh               # build, then check
#   infra/scripts/check-api-image-fixture.sh --no-build    # check IMAGE as-is
#   infra/scripts/check-api-image-fixture.sh --image REF   # check an existing ref
#
# The assertion runs as the image's own USER with no network, so it fails the
# same way the server would: unreadable file, unimportable module, or a golden
# that no longer rejects the patterns it must.
set -euo pipefail

IMAGE="ibex-api-fixture-check:local"
BUILD=1

while [ "$#" -gt 0 ]; do
  case "$1" in
    --image)
      [ "$#" -ge 2 ] || { echo "check-api-image-fixture: --image needs a value" >&2; exit 2; }
      IMAGE="$2"; BUILD=0; shift 2 ;;
    --no-build)
      BUILD=0; shift ;;
    -h|--help)
      sed -n '2,16p' "$0"; exit 0 ;;
    *)
      echo "check-api-image-fixture: unknown argument: $1" >&2; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# IBEX_CONTAINER_CLI may be several words (`sudo -n podman`), the same shape
# dev-tool.sh resolves and pgbackrest-backup.sh splits, so keep it as an argv.
read -r -a CLI <<<"${IBEX_CONTAINER_CLI:-podman}"

if [ "$BUILD" = 1 ]; then
  "${CLI[@]}" build -f "$ROOT/services/api/Dockerfile" -t "$IMAGE" "$ROOT" >&2
fi

"${CLI[@]}" run -i --rm --network=none \
  --entrypoint /app/services/api/.venv/bin/python "$IMAGE" - <<'PY'
import sys

from app.schemas.model_pattern_normalize import (
    _GOLDEN_PATH,
    _golden_reject,
    normalize_model_pattern,
)

# The module's own constant is the path the server reads; taking it from there
# keeps this check honest instead of re-deriving the path in a second place.
fixture = _GOLDEN_PATH

if not fixture.is_file():
    sys.exit(f"FAIL: {fixture} is missing from the image")

if not fixture.stat().st_size:
    sys.exit(f"FAIL: {fixture} is empty")

rejects = _golden_reject()
if not rejects:
    sys.exit("FAIL: the golden loaded but its reject list is empty")

try:
    normalize_model_pattern("bad[")
except ValueError:
    pass
else:
    sys.exit("FAIL: a golden reject pattern was accepted")

if normalize_model_pattern("exact-model") != "exact-model":
    sys.exit("FAIL: a golden accept pattern did not normalise")

print(f"OK: {fixture} readable, {len(rejects)} reject patterns loaded")
PY
