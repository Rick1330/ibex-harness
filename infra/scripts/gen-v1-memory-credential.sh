#!/usr/bin/env bash
# gen-v1-memory-credential.sh — mint one per-agent memory credential entry.
#
# Usage: gen-v1-memory-credential.sh ORG_ID AGENT_ID
#
# Prints exactly one compact JSON object to stdout:
#   {"org_id":"<canonical uuid>","agent_id":"<canonical uuid>","token":"ibex_pat_..."}
#
# WARNING: stdout is a secret. Add the object to the operator .env's
# IBEX_BOOTSTRAP_MEMORY_CREDENTIALS map list, then rerun `make v1-up` (or rerun
# bootstrap). Bootstrap reconciles the per-agent service_token row and seals the
# token into ibex_core.agent_memory_credentials under
# IBEX_MEMORY_CREDENTIAL_KEY; context and worker in the default db mode resolve
# that sealed row and no longer need the token in IBEX_CONTEXT_MEMORY_CREDENTIALS
# or IBEX_WORKER_MEMORY_CREDENTIALS (those maps are legacy env-mode only and are
# refused in db mode). Do not paste the token into tickets, logs, or shell
# history; no files are written and nothing is printed to stderr on success.
#
# The token has the same PAT shape as gen-v1-secrets.sh's gen_pat:
# ibex_pat_<uuid4>_<base64url of 32 random bytes>. The values are never passed
# as arguments to another process.
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "gen-v1-memory-credential.sh: usage: gen-v1-memory-credential.sh ORG_ID AGENT_ID" >&2
  exit 2
fi

command -v python3 >/dev/null 2>&1 || {
  echo "gen-v1-memory-credential.sh: python3 is required" >&2
  exit 1
}
command -v openssl >/dev/null 2>&1 || {
  echo "gen-v1-memory-credential.sh: openssl is required" >&2
  exit 1
}

normalize_uuid() {
  local label="$1" value="$2" out
  if ! out="$(python3 -c '
import sys
import uuid

try:
    print(uuid.UUID(sys.argv[1]))
except (ValueError, AttributeError):
    sys.exit(1)
' "$value")"; then
    echo "gen-v1-memory-credential.sh: $label is not a valid UUID" >&2
    exit 2
  fi
  printf '%s' "$out"
}

org_id="$(normalize_uuid ORG_ID "$1")"
agent_id="$(normalize_uuid AGENT_ID "$2")"

token_uuid="$(python3 -c 'import uuid; print(uuid.uuid4())')"
secret="$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n')"
token="ibex_pat_${token_uuid}_${secret}"

printf '{"org_id":"%s","agent_id":"%s","token":"%s"}\n' "$org_id" "$agent_id" "$token"
