"""Shared zero-dependency RFC 8785 (JCS) canonical JSON encoder."""

from ibex_jcs.jcs import MAX_SAFE_INTEGER, CanonicalizationError, canonicalize_json

__all__ = ["MAX_SAFE_INTEGER", "CanonicalizationError", "canonicalize_json"]
