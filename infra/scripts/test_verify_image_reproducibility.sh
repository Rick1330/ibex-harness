#!/usr/bin/env bash
# Fixture tests for verify-image-reproducibility.sh comparison logic.
#
# A stub podman in PATH returns controlled image IDs/layer diffIDs for the two
# build tags; no real builder or network is involved.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERIFY="$ROOT/infra/scripts/verify-image-reproducibility.sh"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ibex-repro-runner-tests.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
pass=0
ok() { pass=$((pass + 1)); }
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$WORK/podman" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
case "${1:-}" in
  build) exit 0 ;;
  image)
    # image inspect --format <fmt> <tag>
    fmt="${4:-}"; tag="${5:-}"
    side="A"; [[ "$tag" == *":b-"* ]] && side="B"
    if [[ "$fmt" == "{{.Id}}" ]]; then
      var="MOCK_ID_${side}"; printf '%s\n' "${!var}"
    else
      var="MOCK_LAYERS_${side}"; printf '%b' "${!var}"
    fi
    ;;
  rmi) exit 0 ;;
  *) exit 0 ;;
esac
STUB
chmod +x "$WORK/podman"

run_case() {
  local label="$1" want_rc="$2" id_a="$3" id_b="$4" layers_a="$5" layers_b="$6"
  local out rc
  set +e
  out="$(PATH="$WORK:$PATH" MOCK_ID_A="$id_a" MOCK_ID_B="$id_b" \
    MOCK_LAYERS_A="$layers_a" MOCK_LAYERS_B="$layers_b" \
    bash "$VERIFY" --runtime podman --epoch 1700000000 auth 2>&1)"
  rc=$?
  set -e
  if [[ "$rc" != "$want_rc" ]]; then
    fail "$label: rc=$rc want $want_rc: $out"
  fi
  printf '%s\n' "$out" > "$WORK/out.txt"
  ok
}

run_case "matching config and layers" 0 "sha256:aaa" "sha256:aaa" "sha256:l1\\nsha256:l2\\n" "sha256:l1\\nsha256:l2\\n"
grep -Fxq '  result: REPRODUCIBLE' "$WORK/out.txt" || fail "matching result line"

run_case "equal layers different config IDs" 1 "sha256:aaa" "sha256:bbb" "sha256:l1\\n" "sha256:l1\\n"
grep -Fxq '  result: NOT REPRODUCIBLE' "$WORK/out.txt" || fail "different-config result line"
if grep -Fxq '  result: REPRODUCIBLE' "$WORK/out.txt"; then fail "printed success for config mismatch"; fi
grep -Fxq '  image config ID: MISMATCH' "$WORK/out.txt" || fail "config mismatch not reported"

run_case "equal config different layers" 1 "sha256:aaa" "sha256:aaa" "sha256:l1\\n" "sha256:l2\\n"
grep -Fxq '  result: NOT REPRODUCIBLE' "$WORK/out.txt" || fail "different-layers result line"

echo "verify-image-reproducibility tests: PASS ($pass cases)"
