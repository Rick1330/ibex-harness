#!/usr/bin/env bash
# Resolve SOURCE_DATE_EPOCH for reproducible image builds and export it to the job.
#
# Input: INPUT_EPOCH (optional explicit Unix timestamp; empty uses the checked-out commit).
# Writes SOURCE_DATE_EPOCH=<seconds> to $GITHUB_ENV when set and prints it; fails closed
# on a non-numeric or multiline value.
set -euo pipefail

epoch="${INPUT_EPOCH:-}"
if [[ -z "${epoch}" ]]; then
  epoch="$(git log -1 --format=%ct HEAD)"
fi
if [[ ! "${epoch}" =~ ^[0-9]+$ ]]; then
  echo "::error::SOURCE_DATE_EPOCH resolved to non-numeric value: '${epoch}'" >&2
  exit 1
fi
if [[ -n "${GITHUB_ENV:-}" ]]; then
  printf 'SOURCE_DATE_EPOCH=%s\n' "${epoch}" >> "${GITHUB_ENV}"
fi
printf 'SOURCE_DATE_EPOCH=%s\n' "${epoch}"
