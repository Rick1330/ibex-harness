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
# A skip observation is confirmed twice across this gap so a candidate that is
# published late cannot slip past a single read.
SKIP_RECHECK_SECONDS = 1.0

MAX_RESPONSE_BYTES = 1 << 20
MAX_LIST_ITEMS = 100
MAX_TRACE_PAGES = 20
MAX_CANDIDATES = 500

ORG_KEYS = ("a", "b")

_HERE = Path(__file__).resolve().parent
REPO_ROOT = _HERE.parents[2]
DEV_TOOL = _HERE.parent / "dev-tool.sh"
EVIDENCE_ROOT = REPO_ROOT / "engineering" / "evidence" / "c2b"
# Provenance is scoped to the probe's own source so the probe's generated
# evidence, which is untracked by design, is not mistaken for a dirty source
# tree. Both are repository-relative.
PROVENANCE_PATHS = ("infra/scripts/probes", "infra/tests/b2_probe")
