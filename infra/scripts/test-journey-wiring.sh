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
[[ "$(echo '{"legs":{}}' | python3 "$RULES" scope-establishes)" == "[]" ]] ||
  fail "scope-establishes claimed baseline capabilities with no recorded legs"
pass "scope-establishes follows the legs that completed and claims nothing without legs"

echo '{"url":"/m/MEM","data":{"url":"/x/MEM"}}' | python3 "$RULES" leak-scan MEM ORG AGENT | grep -q '"leak": true' ||
  fail "leak-scan accepted a nested data.url disclosure"
echo '{"url":"/api/operator/memories/MEM"}' |
  python3 "$RULES" leak-scan MEM ORG AGENT /api/operator/memories/MEM | grep -q '"leak": false' ||
  fail "leak-scan rejected the verified top-level request-url echo"
echo '{"url":"/api/operator/memories/MEM"}' |
  python3 "$RULES" leak-scan MEM ORG AGENT /api/operator/memories/OTHER | grep -q '"leak": true' ||
  fail "leak-scan exempted a top-level url that did not match the expected request path"
echo '{"url":"/api/operator/memories/MEM"}' |
  python3 "$RULES" leak-scan MEM ORG AGENT | grep -q '"leak": true' ||
  fail "leak-scan exempted a top-level url with no expected request path"
pass "the CLI the journey calls rejects nested url disclosures and unverified url echoes"

# --- the journey's own function, executed ------------------------------------
meta_src="$(sed -n '/^parse_http_meta()/,/^}/p' "$JOURNEY")"
[[ -n "$meta_src" ]] || fail "the journey has no parse_http_meta"
out="$(bash -c "$meta_src"$'\n''parse_http_meta T "200|application/json|42"; printf "%s|%s|%s" "$T_STATUS" "$T_CT" "$T_BYTES"')"
[[ "$out" == "200|application/json|42" ]] || fail "the journey function returned '$out' for a normal reply"

out="$(bash -c "$meta_src"$'\n''parse_http_meta T "204||42"; printf "%s|%s|%s" "$T_STATUS" "$T_CT" "$T_BYTES"')"
[[ "$out" == "204||42" ]] || fail "the journey function collapsed an empty content type: '$out'"
out="$(bash -c "$meta_src"$'\n''parse_http_meta T "200"; printf "%s|%s|%s" "$T_STATUS" "$T_CT" "$T_BYTES"')"
[[ "$out" == "000||" ]] || fail "the journey function accepted a short metadata line: '$out'"
pass "the journey's parse_http_meta runs the module and keeps the empty field"

# Every curl producer that emits the three-field metadata must use the pipe
# separator the parser expects. A tab producer mixed with the parser is exactly
# the mismatch this catches.
producer_lines="$(grep -nE '%\{http_code\}.*%\{content_type\}' "$JOURNEY" || true)"
[[ -n "$producer_lines" ]] || fail "the journey has no HTTP metadata producers"
while IFS= read -r line; do
  [[ "$line" == *'%{http_code}|%{content_type}|%{size_download}'* ]] ||
    fail "an HTTP metadata producer does not use the pipe format: $line"
done <<<"$producer_lines"
producer_count="$(grep -cF '%{http_code}|%{content_type}|%{size_download}' "$JOURNEY" || true)"
(( producer_count >= 3 )) ||
  fail "expected at least three pipe-format HTTP metadata producers, found $producer_count"
if grep -qF '%{http_code}\t%{content_type}\t%{size_download}' "$JOURNEY"; then
  fail "a tab-format HTTP metadata producer remains in the journey"
fi
pass "all HTTP metadata producers use the pipe format the parser expects"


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
network_plan_line="$(grep -n '^v1_probe NETWORK_PLAN network-plan' "$JOURNEY" | head -n1 | cut -d: -f1)"
ca_preflight_line="$(grep -n 'block_precondition "preflight-ca"' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$parent_line" && -n "$plan_line" && "$parent_line" -lt "$plan_line" ]] ||
  fail "the journey plans the bootstrap directory before creating its own parent"
[[ -n "$network_plan_line" && "$parent_line" -lt "$network_plan_line" ]] ||
  fail "the journey renders the network plan before creating the bootstrap parent"
[[ -n "$ca_preflight_line" && "$ca_preflight_line" -lt "$parent_line" ]] ||
  fail "the journey creates the bootstrap parent before the environment/CA preconditions"
[[ "$(grep -c '^journey_bootstrap_parent$' "$JOURNEY")" -eq 1 ]] ||
  fail "the journey calls journey_bootstrap_parent more than once"
pass "the journey creates its own bootstrap parent once before the first config render and plan"

own_line="$(grep -n '^journey_bootstrap_own$' "$JOURNEY" | head -n1 | cut -d: -f1)"
probe_line="$(grep -n '^journey_probe_ownership$' "$JOURNEY" | head -n1 | cut -d: -f1)"
started_line="$(grep -n '^  journey_mark_started$' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$own_line" && -n "$probe_line" && -n "$started_line" && "$own_line" -lt "$started_line" && "$probe_line" -lt "$started_line" ]] ||
  fail "bootstrap ownership or the existing-project probe can run after startup"
pass "bootstrap ownership and the stopped-container probe run before startup"

lock_line="$(grep -n '^journey_lock_acquire ' "$JOURNEY" | head -n1 | cut -d: -f1)"
volume_ls_line="$(grep -n '^v1_probe VOLUME_LS volume-ls' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ "$(grep -c '^journey_lock_acquire ' "$JOURNEY")" -eq 1 ]] ||
  fail "the journey acquires the project lock more than once"
[[ -n "$lock_line" && "$lock_line" -gt "$parent_line" && "$lock_line" -lt "$volume_ls_line" && "$lock_line" -lt "$own_line" ]] ||
  fail "the journey lock is not acquired after the bootstrap parent and before the volume probe and owner marker"
pass "the single project lock is acquired before the volume probe and owner marker and held through teardown"

guard_line="$(grep -nF 'journey_assert_network_identity "$NETWORK_NAME" "$JOURNEY_PROJECT"' "$JOURNEY" | tail -n1 | cut -d: -f1)"
orgb_line="$(grep -nF 'dev_tool v1 run --rm --no-deps' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$guard_line" && -n "$orgb_line" && "$guard_line" -lt "$orgb_line" ]] ||
  fail "the late second-org bootstrap has no network/identity guard before it"
pass "the late second-org bootstrap is guarded before it runs"

if grep -q 'env_val POSTGRES_USER' "$JOURNEY" || grep -q 'psql -U' "$JOURNEY"; then
  fail "the journey still reads PG settings from .env or invokes psql directly"
fi
pass "the journey has no direct .env PG settings or psql calls"


# --- #24/#25/#27/#28/#29/#33 call-site wiring --------------------------------
for svc in postgres redis objectstore tei auth embedder memory api worker proxy console edge context; do
  grep -qF "${svc}) bounded_exec \"\$probe_deadline\"" "$JOURNEY" ||
    fail "#24: the ${svc} readiness probe is not bounded by the per-probe deadline"
done
grep -qF 'bounded_exec "$TEI_WARMUP_TIMEOUT"' "$JOURNEY" ||
  fail "#24: the TEI warm-up is not bounded"
grep -qF 'remaining=$(( timeout - (SECONDS - start) ))' "$JOURNEY" ||
  fail "#24: wait_healthy does not compute the remaining wait time"
grep -qF 'if (( remaining < probe_deadline )); then' "$JOURNEY" ||
  fail "#24: wait_healthy does not cap the probe deadline by remaining wait time"
if ! grep -qF 'requirepass' "$JOURNEY" || ! grep -qF '/run/secrets/redis.conf' "$JOURNEY"; then
  fail "#24: the redis probe does not read requirepass from the mounted config"
fi
if grep -qF 'redis-cli ping' "$JOURNEY"; then
  fail "#24: the redis probe still uses an unauthenticated redis-cli ping"
fi
pass "#24: the TEI, auth, proxy, edge, redis and console readiness probes are bounded"

grep -qF '"services_rss_complete"' "$JOURNEY" ||
  fail "#25: chunks do not carry the completeness marker"
grep -qF 'application_plane_bytes' "$JOURNEY" ||
  fail "#25: finalization does not use the completeness-gated plane total"
pass "#25: the plane total is gated on the recorded cgroup completeness"

grep -qF 'journey_reserve_evidence_dir "$EVIDENCE_ROOT"' "$JOURNEY" ||
  fail "#27: the evidence directory is not reserved uniquely"
if grep -qF 'mkdir -p "$OUT_DIR"' "$JOURNEY"; then
  fail "#27: the evidence directory is still created non-atomically"
fi
pass "#27: each invocation reserves its evidence directory atomically"

grep -qF 'journey_dirty_digest "$ROOT_DIR"' "$JOURNEY" ||
  fail "#28: the dirty digest does not use the symlink-safe helper"
if grep -qF 'cat "$ROOT_DIR/$file"' "$JOURNEY"; then
  fail "#28: the dirty digest still follows untracked symlinks"
fi
pass "#28: the dirty digest hashes symlinks as link text"

grep -qF '"$COMPOSE_FILE" "$V1_ENV" "$EDGE_PORT"' "$JOURNEY" ||
  fail "#29: the inputs artifact does not record the effective port"
inputs_block="$(sed -n '/artifact_set inputs/,/ALLOW_EXISTING_VOLUME")/p' "$JOURNEY")"
if printf '%s\n' "$inputs_block" | grep -q 'env_val IBEX_EDGE_PORT'; then
  fail "#29: the inputs artifact still reads the port from .env only"
fi
grep -qF 'BASE="https://localhost:${EDGE_PORT}"' "$JOURNEY" ||
  fail "#29: the request URL does not use the effective port"
grep -qF 'port_free "$EDGE_PORT"' "$JOURNEY" ||
  fail "#29: the port probe does not use the effective port"
[[ "$(grep -c 'env_val IBEX_EDGE_PORT' "$JOURNEY")" -eq 1 ]] ||
  fail "#29: the .env edge port is read at more than one site"
pass "#29: evidence, probe and URL share one effective port"

grep -qF '{"started_by_run": false' "$JOURNEY" ||
  fail "#33: the teardown artifact does not start with started_by_run=false"
capacity_call_line="$(grep -n '^  block_capacity "preflight-memory"' "$JOURNEY" | head -n1 | cut -d: -f1)"
env_preflight_line="$(grep -n 'block_precondition "preflight-env"' "$JOURNEY" | head -n1 | cut -d: -f1)"
lock_acquire_line="$(grep -n '^journey_lock_acquire ' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$capacity_call_line" && "$capacity_call_line" -lt "$env_preflight_line" && "$capacity_call_line" -lt "$lock_acquire_line" ]] ||
  fail "RQ2: the pre-start memory capacity gate is not before the env precondition and lock acquisition"
grep -qF 'if (( PREFLIGHT_AVAIL_KB < CAPACITY_REQUIRED_KB ))' "$JOURNEY" ||
  fail "RQ2: the pre-start memory gate does not compare measured MemAvailable against the requirement"
grep -qF 'journey_check_memory_probe "$PREFLIGHT_MEM_TOTAL_KB" "$PREFLIGHT_AVAIL_KB" "$PREFLIGHT_SWAP_USED_KB"' "$JOURNEY" ||
  fail "RQ2: the /proc/meminfo values are not validated before the host artifact parses them"
teardown_init_line="$(grep -nF "artifact_set teardown '{\"started_by_run\": false" "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$teardown_init_line" && "$teardown_init_line" -lt "$capacity_call_line" ]] ||
  fail "RQ2: the teardown ownership marker is not initialized before the pre-start capacity gate can exit"
pass "RQ2: the pre-start memory capacity gate runs before env, engine probes, lock and any start and keeps started_by_run=false"
started_zero_line="$(grep -n '^STARTED_BY_US=0$' "$JOURNEY" | head -n1 | cut -d: -f1)"
trap_line="$(grep -n '^trap finish EXIT$' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$started_zero_line" && -n "$trap_line" && "$started_zero_line" -lt "$trap_line" ]] ||
  fail "#33: STARTED_BY_US is not reset before the EXIT trap is installed"
mark_line="$(grep -n '^  journey_mark_started$' "$JOURNEY" | head -n1 | cut -d: -f1)"
port_line="$(grep -n 'block_precondition "preflight-port"' "$JOURNEY" | tail -n1 | cut -d: -f1)"
up_line="$(grep -n 'run_v1 up -d postgres redis objectstore' "$JOURNEY" | head -n1 | cut -d: -f1)"
[[ -n "$mark_line" && -n "$port_line" && -n "$up_line" && "$port_line" -lt "$mark_line" && "$mark_line" -lt "$up_line" ]] ||
  fail "#33: startup ownership is not marked between the port preflight and the first up"
pass "#33: startup ownership is marked only after the port preflight, before the first up"


# --- remaining findings #6/#34/#35/#36 call-site wiring ----------------------
if ! grep -qF 'from compose_image_plan import PROVIDER_ENV_KEYS, plan, provider_environ' "$ROOT_DIR/infra/scripts/dev-tool.sh" \
  || ! grep -qF 'plan(doc, project, native, effective)' "$ROOT_DIR/infra/scripts/dev-tool.sh"; then
  fail "#6: the image plan does not use the provider separator decision with its effective environment"
fi
pass "#6: the image plan uses the shared provider separator decision with the provider-effective environment"

grep -qF 'CHAT_FALLBACK_REASON="$(header_value "$TMP_DIR/chat.headers" X-IBEX-Context-Fallback-Reason)"' "$JOURNEY" ||
  fail "#34: the chat retry does not read a fallback reason from the response header"
grep -qF 'if journey_chat_should_retry "$attempt" "$CHAT_MAX_ATTEMPTS" "$CHAT_FALLBACK" "${CHAT_FALLBACK_REASON:-}"; then' "$JOURNEY" ||
  fail "#34: the chat retry call site does not gate on the retryable reason decision with its arguments"
grep -qF 'w.Header().Set(headerContextFallbackReason, meta.FallbackReason)' "$ROOT_DIR/services/proxy/internal/http/chat_context_assemble.go" ||
  fail "#34: the proxy call site does not emit the fallback reason header the journey reads"
pass "#34: the proxy emits the reason and the chat retry call site gates on it"

grep -qF 'journey_search_scores_ok "$SEM_SIM" "$EXACT_SIM"' "$JOURNEY" ||
  fail "#38: the search leg does not validate both similarities through the score helper"
pass "#38: the search leg call site validates paraphrase and exact scores through the helper"

grep -qF 'journey_memory_body_matches "$TMP_DIR/orgb-detail.body" "$ORG_B_MEM_ID" "$ORG_B_AGENT_ID"' "$JOURNEY" ||
  fail '#35: the org-B detail does not verify its own id and agent'
grep -qF 'journey_memory_body_matches "$TMP_DIR/orgb-control.body" "$MEM_ID" "$AGENT_ID"' "$JOURNEY" ||
  fail '#35: the org-A control does not verify its own id and agent'
grep -qF 'journey_memory_body_matches "$TMP_DIR/orgb-recheck.body" "$ORG_B_MEM_ID" "$ORG_B_AGENT_ID"' "$JOURNEY" ||
  fail '#35: the org-B re-read does not verify its own id and agent'
pass '#35: the org-B detail and both Console controls verify the intended id and agent'
if grep -qF '"own_read_id_matches": True' "$JOURNEY" || grep -qF '"own_read_agent_matches": True' "$JOURNEY"; then
  fail '#35: the second-org artifact still hardcodes the own-read match flags'
fi
grep -qF 'journey_memory_match_flags "$TMP_DIR/orgb-detail.body" "$ORG_B_MEM_ID" "$ORG_B_AGENT_ID"' "$JOURNEY" ||
  fail '#35: the second-org artifact does not compute its match flags from the own-read body'
grep -qF '"own_read_id_matches": sys.argv[25] == "true"' "$JOURNEY" ||
  fail '#35: the second-org artifact does not consume the computed id-match flag'
grep -qF '"own_read_agent_matches": sys.argv[26] == "true"' "$JOURNEY" ||
  fail '#35: the second-org artifact does not consume the computed agent-match flag'
pass '#35: the second-org artifact derives its own-read match flags from the response'


grep -qF 'chat_body_ok "$TMP_DIR/chat-orgcontrol.body"' "$JOURNEY" ||
  fail "#36: the own-agent chat control does not require an assistant completion"
pass "#36: the own-agent chat control requires an assistant completion"

grep -qF 'ORG_B_CROSS_REQUEST_PATH="/api/operator/memories/${ORG_B_MEM_ID}"' "$JOURNEY" ||
  fail "the second-org cross scan does not pass the expected request path"
grep -qF 'print(json.dumps(leak_scan(doc, identifiers, expected_url)))' "$JOURNEY" ||
  fail "the second-org cross scan does not thread the expected request path into leak_scan"
pass "the second-org cross scan verifies the request-url echo against the expected path"

if grep -qF 'org A stays on the legacy fallback' "$JOURNEY"; then
  fail "the second-org API credential map still relies on the removed legacy fallback for org A"
fi
grep -qF 'ORG_A_AUTH_LIFECYCLE_TOKEN="$(env_val IBEX_AUTH_LIFECYCLE_TOKEN)"' "$JOURNEY" ||
  fail "the second-org API credential map does not read org A's lifecycle token from the profile env"
grep -qF 'ORG_A_AUTH_ISSUE_TOKEN="$(env_val IBEX_AUTH_ISSUE_TOKEN)"' "$JOURNEY" ||
  fail "the second-org API credential map does not read org A's issue token from the profile env"
grep -qF '"$ORG_ID" "$ORG_A_AUTH_LIFECYCLE_TOKEN" "$ORG_A_AUTH_ISSUE_TOKEN"' "$JOURNEY" ||
  fail "the second-org API credential map does not include org A"
grep -qF '"$ORG_B_ORG_ID" "$ORG_B_AUTH_LIFECYCLE_TOKEN" "$ORG_B_AUTH_ISSUE_TOKEN"' "$JOURNEY" ||
  fail "the second-org API credential map does not include org B"
pass "the second-org API credential map includes both org A and org B for exact-only lookup"

echo "journey wiring tests: PASS ($PASSED cases)"
