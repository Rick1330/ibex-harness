"""Compatibility tests for the ``ibex_idempotency.jcs`` shim.

The authoritative RFC 8785 encoder suite lives in ``packages/ibex_jcs/tests``.
These tests prove the historical import path re-exports the shared objects and
still matches the contract vectors.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import ibex_jcs
import pytest

import ibex_idempotency
import ibex_idempotency.jcs as idempotency_jcs

REPO_ROOT = Path(__file__).resolve().parents[3]
JCS_VECTORS = REPO_ROOT / "engineering/architecture-v2/contracts/jcs-test-vectors.json"
VECTORS = json.loads(JCS_VECTORS.read_text(encoding="utf-8"))["vectors"]


def test_shim_reexports_shared_objects() -> None:
    assert idempotency_jcs.canonicalize_json is ibex_jcs.canonicalize_json
    assert idempotency_jcs.CanonicalizationError is ibex_jcs.CanonicalizationError
    assert idempotency_jcs.MAX_SAFE_INTEGER == ibex_jcs.MAX_SAFE_INTEGER
    assert ibex_idempotency.canonicalize_json is ibex_jcs.canonicalize_json
    assert ibex_idempotency.CanonicalizationError is ibex_jcs.CanonicalizationError
    assert ibex_idempotency.MAX_SAFE_INTEGER == ibex_jcs.MAX_SAFE_INTEGER


@pytest.mark.parametrize("vector", VECTORS, ids=lambda vector: vector["name"])
def test_shim_matches_contract_jcs_vectors(vector: dict[str, object]) -> None:
    canonical = idempotency_jcs.canonicalize_json(vector["input"])
    assert canonical.decode("utf-8") == vector["canonical_utf8"]
    assert hashlib.sha256(canonical).hexdigest() == vector["sha256"]
