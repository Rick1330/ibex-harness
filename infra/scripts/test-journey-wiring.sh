#!/usr/bin/env bash
# Proves the journey uses the extracted helpers rather than its own copies.
#
# Two kinds of evidence, both execution rather than source text:
#   1. the module CLI answers correctly (the journey calls this exact entry point);
#   2. the journey's own `parse_http_meta` function, extracted and run with
#      controlled input, produces the fields from the module's parser - including
#      the empty-content-type case that the inline tab parser could not express.
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
JOURNEY="$ROOT_DIR/infra/scripts/v1-b2-journey.sh"
RULES="$ROOT_DIR/infra/scripts/lib/journey_rules.py"
export JOURNEY_RULES="$RULES"
PASSED=0

pass() { echo "PASS  $*"; PASSED=$((PASSED + 1)); }
fail() { echo "FAIL  $*" >&2; exit 1; }

# --- the CLI the journey calls ------------------------------------------------
[[ "$(python3 "$RULES" classify-provenance built-missing 3 a b c)" == "built-this-run" ]] ||
  fail "classify-provenance did not bind a full build"
[[ "$(python3 "$RULES" classify-provenance built-missing 3 a)" == "unknown" ]] ||
  fail "classify-provenance bound a partial build"
pass "the CLI the journey calls classifies a partial build as unknown"

[[ "$(python3 "$RULES" parse-http-meta '204||42')" == "204||42" ]] ||
  fail "parse-http-meta lost the empty field"
pass "the CLI the journey calls preserves an empty content type"

echo '{"legs":{"chat":{"status":200}}}' | python3 "$RULES" scope-establishes | grep -q 'chat transport' ||
  fail "scope-establishes did not credit a completed chat leg"
echo '{"legs":{}}' | python3 "$RULES" scope-establishes | grep -q 'chat transport' &&
  fail "scope-establishes credited a leg that did not run"
pass "scope-establishes follows the legs that completed"

echo '{"url":"/m/MEM","data":{"url":"/x/MEM"}}' | python3 "$RULES" leak-scan MEM ORG AGENT | grep -q '"leak": true' ||
  fail "leak-scan accepted a nested data.url disclosure"
pass "the CLI the journey calls rejects a nested url disclosure"

# --- the journey's own function, executed ------------------------------------
meta_src="$(sed -n '/^parse_http_meta()/,/^}/p' "$JOURNEY")"
[[ -n "$meta_src" ]] || fail "the journey has no parse_http_meta"
out="$(bash -c "$meta_src"$'\n''parse_http_meta T "200|application/json|42"; printf "%s|%s|%s" "$T_STATUS" "$T_CT" "$T_BYTES"')"
[[ "$out" == "200|application/json|42" ]] || fail "the journey function returned '$out' for a normal reply"

out="$(bash -c "$meta_src"$'\n''parse_http_meta T "204||42"; printf "%s|%s|%s" "$T_STATUS" "$T_CT" "$T_BYTES"')"
[[ "$out" == "204||42" ]] || fail "the journey function collapsed an empty content type: '$out'"
pass "the journey's parse_http_meta runs the module and keeps the empty field"


# --- #30/#19/#31 call-site wiring -------------------------------------------
# The behaviour tests exercise the functions; these checks stop a call site
# from being reverted to the unguarded path between them.
for svc in 'run --rm migrate' 'run --rm --no-deps provision' 'run --rm --no-deps bootstrap'; do
  grep -qF "journey_one_shot $svc" "$JOURNEY" ||
    fail "a one-shot bypasses journey_one_shot: $svc"
done
pass "all three chunk-A one-shots go through journey_one_shot"

if grep -qE '^[[:space:]]*run_v1 +run +--rm' "$JOURNEY"; then
  fail "a one-shot calls run_v1 directly, bypassing the identity guard"
fi
pass "no chunk-A one-shot calls run_v1 directly"

parent_line="$(grep -n '^journey_bootstrap_parent$' "$JOURNEY" | head -n1 | cut -d: -f1)"
plan_line="$(grep -n '^journey_bootstrap_plan$' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$parent_line" && -n "$plan_line" && "$parent_line" -lt "$plan_line" ]] ||
  fail "the journey plans the bootstrap directory before creating its own parent"
pass "the journey creates its own bootstrap parent before the plan"

own_line="$(grep -n '^journey_bootstrap_own$' "$JOURNEY" | head -n1 | cut -d: -f1)"
probe_line="$(grep -n '^journey_probe_ownership$' "$JOURNEY" | head -n1 | cut -d: -f1)"
started_line="$(grep -n 'STARTED_BY_US=1' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$own_line" && -n "$probe_line" && -n "$started_line" && "$own_line" -lt "$started_line" && "$probe_line" -lt "$started_line" ]] ||
  fail "bootstrap ownership or the existing-project probe can run after startup"
pass "bootstrap ownership and the stopped-container probe run before startup"

guard_line="$(grep -nF 'journey_assert_network_identity "$NETWORK_NAME" "$JOURNEY_PROJECT"' "$JOURNEY" | tail -n1 | cut -d: -f1)"
orgb_line="$(grep -nF 'dev_tool v1 run --rm --no-deps' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$guard_line" && -n "$orgb_line" && "$guard_line" -lt "$orgb_line" ]] ||
  fail "the late second-org bootstrap has no network/identity guard before it"
pass "the late second-org bootstrap is guarded before it runs"

if grep -q 'env_val POSTGRES_USER' "$JOURNEY" || grep -q 'psql -U' "$JOURNEY"; then
  fail "the journey still reads PG settings from .env or invokes psql directly"
fi
pass "the journey has no direct .env PG settings or psql calls"

echo "journey wiring tests: PASS ($PASSED cases)"
