"""RFC 8785 (JCS) canonicalization for ``policy-snapshot.v1`` claim payloads.

This module is a thin compatibility adapter over the shared implementation in
``ibex_idempotency.jcs`` (``packages/ibex_idempotency``). The JCS encoder and
its exception type live there so every Python runtime that admits or verifies
signed payloads canonicalizes to the same bytes; this adapter preserves
mcp-operator's existing ``app.policy_jcs`` import surface and owns the
policy-snapshot payload size bound.
"""

from __future__ import annotations

from ibex_idempotency.jcs import (
    MAX_SAFE_INTEGER,
    CanonicalizationError,
    canonicalize_json,
)

MAX_PAYLOAD_BYTES = 16 * 1024

__all__ = ["MAX_PAYLOAD_BYTES", "MAX_SAFE_INTEGER", "CanonicalizationError", "canonicalize_json"]
