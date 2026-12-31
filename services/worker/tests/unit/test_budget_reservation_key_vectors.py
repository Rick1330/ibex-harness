"""Golden-vector conformance tests for GAP-006 budget reservation keys (ADR-0106 §4)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from uuid import UUID

import pytest

from app.budget_pricing import budget_reservation_key, fingerprint_extraction_call

_VECTORS_PATH = (
    Path(__file__).resolve().parents[4]
    / "engineering"
    / "architecture-v2"
    / "contracts"
    / "budget-reservation-keys-v1-vectors.json"
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _load_vectors() -> dict:
    return json.loads(_VECTORS_PATH.read_text(encoding="utf-8"))


def test_vectors_header_and_arrays() -> None:
    vectors = _load_vectors()
    assert vectors["format"] == "budget-reservation-keys.v1"
    assert vectors["contract"] == "budget-reservation.v1"
    assert vectors["hash"] == "sha256"
    assert vectors["go_chat"]
    assert vectors["python_extraction"]


def test_request_hashes_are_lowercase_sha256_hex() -> None:
    vectors = _load_vectors()
    for entry in vectors["go_chat"] + vectors["python_extraction"]:
        assert _HEX64.fullmatch(entry["request_hash"]), entry["name"]


def test_vector_names_unique_within_and_across_schemes() -> None:
    vectors = _load_vectors()
    names = [entry["name"] for entry in vectors["go_chat"] + vectors["python_extraction"]]
    assert len(names) == len(set(names))


@pytest.mark.parametrize(
    "vector", _load_vectors()["python_extraction"], ids=lambda entry: entry["name"]
)
def test_python_extraction_vectors(vector: dict) -> None:
    key = budget_reservation_key(
        session_id=UUID(vector["session_id"]),
        first_turn_index=vector["first_turn_index"],
    )
    assert key == vector["key"]
    digest = fingerprint_extraction_call(
        provider=vector["provider"],
        model=vector["model"],
        system_prompt=vector["system_prompt"],
        user_content=vector["user_content"],
    )
    assert digest == vector["request_hash"]


def test_namespace_separation_between_go_and_python_schemes() -> None:
    vectors = _load_vectors()
    go_entries = vectors["go_chat"]
    py_entries = vectors["python_extraction"]
    go_keys = [entry["key"] for entry in go_entries]
    py_keys = [entry["key"] for entry in py_entries]

    assert all(key.startswith("chat:") for key in go_keys)
    assert all(key.startswith("extraction:") for key in py_keys)
    assert not any(key.startswith("extraction:") for key in go_keys)
    assert not any(key.startswith("chat:") for key in py_keys)
    assert set(go_keys).isdisjoint(py_keys)

    for entry in go_entries:
        assert entry["key"] == "chat:" + entry["request_id"]
        expected = hashlib.sha256(entry["key"].encode("utf-8")).hexdigest()
        assert entry["request_hash"] == expected
