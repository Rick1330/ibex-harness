#!/usr/bin/env bash
# test-gen-v1-memory-credential.sh — contract tests for the operator issuance
# helper. Runs the generator with a valid UUID pair and invalid inputs; never
# prints a generated token on success.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GEN="$SCRIPT_DIR/gen-v1-memory-credential.sh"

ORG_UPPER="AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"
AGENT_UPPER="BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB"
ORG="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
AGENT="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

run_ok() {
  local out="$1" err="$2"
  "$GEN" "$ORG_UPPER" "$AGENT_UPPER" >"$out" 2>"$err"
}

run_ok "$tmp/out1.json" "$tmp/err1"
if [[ -s "$tmp/err1" ]]; then
  echo "test-gen-v1-memory-credential.sh: success wrote to stderr" >&2
  exit 1
fi

python3 - "$tmp/out1.json" "$ORG" "$AGENT" <<'PY'
import json
import re
import sys

path, want_org, want_agent = sys.argv[1], sys.argv[2], sys.argv[3]
with open(path, encoding="utf-8") as handle:
    raw = handle.read()
assert raw.count("\n") == 1 and raw.endswith("\n"), "output must be one line"
value = json.loads(raw)
assert set(value.keys()) == {"org_id", "agent_id", "token"}, "exact key set"
assert value["org_id"] == want_org, "org_id must be canonical lowercase"
assert value["agent_id"] == want_agent, "agent_id must be canonical lowercase"
token = value["token"]
assert isinstance(token, str)
pattern = re.compile(
    r"^ibex_pat_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_"
    r"[A-Za-z0-9_-]{16,128}$"
)
assert pattern.fullmatch(token), "token must be PAT-shaped"
assert len(token.encode("utf-8")) <= 128, "token must fit the 128-byte bound"
PY

run_ok "$tmp/out2.json" "$tmp/err2"
if cmp -s "$tmp/out1.json" "$tmp/out2.json"; then
  echo "test-gen-v1-memory-credential.sh: two runs produced the same token" >&2
  exit 1
fi

expect_failure() {
  local label="$1"
  shift
  local out="$tmp/fail.out" err="$tmp/fail.err"
  rm -f "$out" "$err"
  if "$GEN" "$@" >"$out" 2>"$err"; then
    echo "test-gen-v1-memory-credential.sh: $label unexpectedly succeeded" >&2
    exit 1
  fi
  if [[ -s "$out" ]]; then
    echo "test-gen-v1-memory-credential.sh: $label wrote stdout" >&2
    exit 1
  fi
  if [[ ! -s "$err" ]]; then
    echo "test-gen-v1-memory-credential.sh: $label wrote no diagnostic" >&2
    exit 1
  fi
  if grep -Eq 'ibex_pat_[A-Za-z0-9_-]+' "$err"; then
    echo "test-gen-v1-memory-credential.sh: $label diagnostic contained a token" >&2
    exit 1
  fi
}

expect_failure "no arguments"
expect_failure "one argument" "$ORG"
expect_failure "invalid org" "not-a-uuid" "$AGENT"
expect_failure "invalid agent" "$ORG" "not-a-uuid"
expect_failure "three arguments" "$ORG" "$AGENT" "extra"

echo "test-gen-v1-memory-credential.sh: ok"
