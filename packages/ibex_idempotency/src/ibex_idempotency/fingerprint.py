"""Canonical request fingerprinting for the shared idempotency ledger.

The ledger binds a claim to a ``request_hash`` so that a key reused with a
different request is rejected as a conflict instead of silently replaying an
unrelated response. The hash must be byte-identical across the Python and Go
runtimes that share the ledger, so the request is serialized as one RFC 8785
(JCS, ``jcs/v1``) canonical JSON envelope and hashed with SHA-256:

    {"contract": <contract id>, "method": <UPPER>, "path": <route template>,
     "payload": <request body>}

``path`` is the registered route template, never a caller-built string: it is
the server-assigned operation scope, so the same key used on two operations
cannot replay across them even though the ledger's unique key is only
``(organization_id, agent_id, dedupe_key)``.

Contract boundary: the payload must be I-JSON (see ``ibex_idempotency.jcs``).
Duplicate object names are rejected where raw JSON is parsed (the Go
canonicalizer) and are already collapsed by the time Python receives a mapping;
callers must not accept duplicate keys upstream. Values outside the domain
raise :class:`CanonicalizationError` and callers must fail closed rather than
fall back to a different serialization.
"""

from __future__ import annotations

import hashlib
from typing import Any

from ibex_idempotency.jcs import CanonicalizationError, canonicalize_json

# The single canonicalization contract shared by all ledger callers.
IDEMPOTENCY_CONTRACT = "request-idempotency-core.v1"

__all__ = [
    "IDEMPOTENCY_CONTRACT",
    "CanonicalizationError",
    "canonical_request_bytes",
    "fingerprint_request",
]


def canonical_request_bytes(
    *,
    contract: str,
    method: str,
    path: str,
    payload: Any,
) -> bytes:
    """Return the canonical UTF-8 byte form of a request for hashing."""
    return canonicalize_json(
        {
            "contract": contract,
            "method": method.upper(),
            "path": path,
            "payload": payload,
        }
    )


def fingerprint_request(
    *,
    contract: str,
    method: str,
    path: str,
    payload: Any,
) -> str:
    """Return the lowercase hex SHA-256 fingerprint of a normalized request."""
    return hashlib.sha256(
        canonical_request_bytes(contract=contract, method=method, path=path, payload=payload)
    ).hexdigest()
