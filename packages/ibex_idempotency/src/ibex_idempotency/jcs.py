"""Compatibility shim for the shared RFC 8785 (JCS) encoder.

The canonicalizer now lives in :mod:`ibex_jcs` so that every IBEX Python
service can share one implementation. This module keeps the historical
``ibex_idempotency.jcs`` import path and re-exports the identical objects.
"""

from __future__ import annotations

from ibex_jcs import MAX_SAFE_INTEGER, CanonicalizationError, canonicalize_json

__all__ = ["MAX_SAFE_INTEGER", "CanonicalizationError", "canonicalize_json"]
