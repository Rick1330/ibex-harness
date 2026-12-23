"""Cross-runtime vectors for the request-idempotency-core.v1 fingerprint.

The vectors are one committed contract file read by this suite and by the Go
test in ``packages/idempotency/fingerprint_test.go``. Each entry freezes the
exact canonical UTF-8 bytes and SHA-256, so a canonicalization change (key
order, separators, ASCII escaping, number formatting, method casing) in either
runtime is a deliberate, reviewed contract change rather than silent drift.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from ibex_idempotency import (
    IDEMPOTENCY_CONTRACT,
    CanonicalizationError,
    canonical_request_bytes,
    fingerprint_request,
)

_VECTOR_FILE = (
    Path(__file__).resolve().parents[4]
    / "engineering"
    / "architecture-v2"
    / "contracts"
    / "request-idempotency-core-v1-vectors.json"
)
_DOCUMENT = json.loads(_VECTOR_FILE.read_text(encoding="utf-8"))
_VECTORS = _DOCUMENT["vectors"]


def _request_params(vector: dict) -> dict:
    request = vector["request"]
    assert request["contract"] == IDEMPOTENCY_CONTRACT
    return {
        "contract": request["contract"],
        "method": request["method"],
        "path": request["path"],
        "payload": request["payload"],
    }


@pytest.mark.parametrize("vector", _VECTORS, ids=[v["name"] for v in _VECTORS])
def test_canonical_bytes_and_fingerprint_vector(vector: dict) -> None:
    params = _request_params(vector)
    actual = canonical_request_bytes(**params)
    assert actual.decode("utf-8") == vector["canonical_utf8"]
    assert fingerprint_request(**params) == vector["sha256"]


@pytest.mark.parametrize(
    "vector", _DOCUMENT["rejected"], ids=[v["name"] for v in _DOCUMENT["rejected"]]
)
def test_out_of_domain_vectors_are_rejected(vector: dict) -> None:
    params = _request_params(vector)
    with pytest.raises(CanonicalizationError):
        canonical_request_bytes(**params)
