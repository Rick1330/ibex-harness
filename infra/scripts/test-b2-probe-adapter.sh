#!/usr/bin/env bash
# Prove the probe's memory adapter can only reach the fixed, read-only dev-tool
# path with a stub container CLI on PATH. A static AST scan cannot prove which
# verbs the shell adapter invokes; this test intercepts every CLI call, allows
# only `compose version` (runtime detection) and the single fixed
# `compose ... exec -T memory python -c <client>` call, and rejects anything else.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/b2-adapter.XXXXXX")"
TMP="$(realpath "$TMP")"
ENV_FILE="$ROOT/infra/compose/v1-single-node/.env"
CREATED_ENV=0

cleanup() {
  rm -rf "$TMP"
  if [[ "$CREATED_ENV" == "1" ]]; then
    rm -f "$ENV_FILE"
  fi
}
trap cleanup EXIT

if [[ ! -f "$ENV_FILE" ]]; then
  : >"$ENV_FILE"
  CREATED_ENV=1
fi

mkdir -p "$TMP/bin" "$TMP/bootstrap"
chmod 700 "$TMP/bootstrap"
BOOTSTRAP="$(realpath "$TMP/bootstrap")"
LOG="$TMP/verbs.log"
FULL_LOG="$TMP/argv.log"
: >"$LOG"
: >"$FULL_LOG"

cat >"$TMP/bin/docker" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"${FULL_LOG:?}"
if [[ "${1:-}" == "compose" && "${2:-}" == "version" ]]; then
  printf 'compose version\n' >>"${STUB_LOG:?}"
  exit 0
fi
if [[ "${1:-}" == "compose" ]] && printf '%s\n' "$*" | grep -q ' exec -T memory python -c '; then
  printf 'compose exec -T memory python -c\n' >>"${STUB_LOG:?}"
  printf '{"status":200,"headers":{},"json":{"data":{"ok":true}}}\n'
  exit 0
fi
printf 'REJECTED %s\n' "$*" >>"${STUB_LOG:?}"
exit 64
STUB
chmod +x "$TMP/bin/docker"

STUB_LOG="$LOG" FULL_LOG="$FULL_LOG" PATH="$TMP/bin:$PATH" TMPDIR="$TMP" \
  IBEX_RUNTIME=docker IBEX_V1_BOOTSTRAP_DIR="$BOOTSTRAP" \
  PYTHONPATH="$ROOT/infra/scripts/probes" \
  python3 - <<'PY'
import b2_probe

transport = b2_probe.MemoryTransport(timeout_seconds=5.0)
response = transport.call(
    "POST",
    "/v1/memories",
    headers={"Authorization": "Bearer test-token", "Content-Type": "application/json"},
    body={"agent_id": "00000000-0000-4000-8000-000000000000", "content": "x"},
)
assert response.status == 200, response.status
print("ADAPTER_OK")
PY

if grep -q '^REJECTED ' "$LOG"; then
  echo "the adapter reached a forbidden container-cli verb:" >&2
  grep '^REJECTED ' "$LOG" >&2
  exit 1
fi

if ! grep -qx 'compose version' "$LOG"; then
  echo "expected exactly one read-only 'compose version' setup call" >&2
  cat "$LOG" >&2
  exit 1
fi

exec_count="$(grep -c '^compose exec -T memory python -c$' "$LOG" || true)"
if [[ "$exec_count" != "1" ]]; then
  echo "expected exactly one fixed exec call, saw $exec_count" >&2
  cat "$LOG" >&2
  exit 1
fi

allowed="compose version|compose exec -T memory python -c"
while IFS= read -r line; do
  if [[ ! "$line" =~ ^($allowed)$ ]]; then
    echo "unexpected container-cli invocation: $line" >&2
    exit 1
  fi
done <"$LOG"

echo "b2 probe adapter guard: PASS"
