"""Shared, import-free constants for the two-tenant C2B observation probe.

Paths are resolved from this file so the probe works from a dedicated checkout
and from a Git worktree alike. Nothing here performs I/O.
"""

from __future__ import annotations

from pathlib import Path

SCHEMA = "c2b.probe.v1"

DEFAULT_TIMEOUT_SECONDS = 20.0
DEFAULT_POLL_SECONDS = 30.0
POLL_INTERVAL_SECONDS = 2.0
# Every wait is finite: a timeout or poll window the transport cannot carry is
# refused by config validation rather than allowed to become a busy loop.
MAX_TIMEOUT_SECONDS = 3600.0
MAX_POLL_SECONDS = 3600.0
# 503 retries use bounded exponential backoff with jitter, capped well inside a
# normal poll window so the retry never extends the deadline.
MAX_BACKOFF_SECONDS = 5.0

MAX_RESPONSE_BYTES = 1 << 20
MAX_LIST_ITEMS = 100
MAX_TRACE_PAGES = 20
MAX_CANDIDATES = 500

# Bounded input reads: a malformed or hostile file cannot make the probe read
# without limit.
MAX_CONFIG_BYTES = 64 * 1024
MAX_SECRET_BYTES = 8 * 1024
MAX_INVENTORY_BYTES = 1 << 20
# The in-container client reads exactly one request from stdin.
MAX_REQUEST_BYTES = 1 << 20

ORG_KEYS = ("a", "b")

_HERE = Path(__file__).resolve().parent
REPO_ROOT = _HERE.parents[2]
DEV_TOOL = _HERE.parent / "dev-tool.sh"
EVIDENCE_ROOT = REPO_ROOT / "engineering" / "evidence" / "c2b"
# Provenance is scoped to the probe's own source so the probe's generated
# evidence, which is untracked by design, is not mistaken for a dirty source
# tree. Both are repository-relative.
PROVENANCE_PATHS = ("infra/scripts/probes", "infra/tests/b2_probe")
