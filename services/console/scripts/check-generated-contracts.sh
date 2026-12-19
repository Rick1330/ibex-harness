#!/usr/bin/env bash
# Verify committed generated Console contracts match services/api/openapi.snapshot.json.
set -euo pipefail

console_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
spec_path="${console_dir}/../api/openapi.snapshot.json"
baseline_dir="${IBEX_CONSOLE_CONTRACT_BASELINE:-${console_dir}/shared/operator/generated}"

if [[ ! -f "${spec_path}" ]]; then
  echo "check-generated-contracts: OpenAPI snapshot not found at ${spec_path}" >&2
  exit 1
fi

if [[ ! -d "${baseline_dir}" ]]; then
  echo "check-generated-contracts: baseline generated directory not found at ${baseline_dir}" >&2
  exit 1
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "${tmp_dir}"' EXIT

IBEX_CONSOLE_GENERATED_OUTPUT="${tmp_dir}" pnpm --dir "${console_dir}" exec openapi-ts -f openapi-ts.config.ts

if ! diff -ru "${baseline_dir}" "${tmp_dir}"; then
  echo "check-generated-contracts: generated Console contracts drifted from ${spec_path}." >&2
  echo "Regenerate them with: pnpm --filter @ibex/console generate:contracts" >&2
  exit 1
fi

echo "check-generated-contracts: generated Console contracts match ${spec_path}."
