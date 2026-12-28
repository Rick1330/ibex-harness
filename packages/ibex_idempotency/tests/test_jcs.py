"""Unit tests for the RFC 8785 canonicalization used by the request fingerprint."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from ibex_idempotency import CanonicalizationError, canonicalize_json

REPO_ROOT = Path(__file__).resolve().parents[3]
JCS_VECTORS = (
    REPO_ROOT / "engineering/architecture-v2/contracts/jcs-test-vectors.json"
)
VECTORS = json.loads(JCS_VECTORS.read_text(encoding="utf-8"))["vectors"]


def _utf8(value: object) -> str:
    return canonicalize_json(value).decode("utf-8")


@pytest.mark.parametrize("vector", VECTORS, ids=lambda vector: vector["name"])
def test_matches_contract_jcs_vectors(vector: dict[str, object]) -> None:
    canonical = canonicalize_json(vector["input"])
    assert canonical.decode("utf-8") == vector["canonical_utf8"]
    assert hashlib.sha256(canonical).hexdigest() == vector["sha256"]


def test_object_keys_sort_and_compact_separators() -> None:
    assert _utf8({"b": 2, "a": 1}) == '{"a":1,"b":2}'


def test_keys_sort_by_utf16_code_units_not_code_points() -> None:
    # U+1F600 is a surrogate pair (D83D DE00) in UTF-16, so it sorts before
    # U+FFFF even though its code point is larger.
    assert _utf8({"\uffff": 1, "\U0001F600": 2}) == '{"\U0001F600":2,"\uffff":1}'


def test_string_escaping_matches_es6() -> None:
    value = "\u0001\b\t\n\f\r\"\\/\u007f\u2028é"
    assert _utf8(value) == '"\\u0001\\b\\t\\n\\f\\r\\"\\\\/\u007f\u2028é"'


def test_lone_surrogate_is_rejected() -> None:
    with pytest.raises(CanonicalizationError):
        canonicalize_json("\ud800")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0"),
        (1, "1"),
        (-1, "-1"),
        ((1 << 53) - 1, "9007199254740991"),
        (-(1 << 53) + 1, "-9007199254740991"),
        (1.0, "1"),
        (-0.0, "0"),
        (0.1, "0.1"),
        (1.5, "1.5"),
        (1e20, "100000000000000000000"),
        (1e21, "1e+21"),
        (1e-7, "1e-7"),
        (1.2345678901234567e20, "123456789012345670000"),
    ],
)
def test_number_serialization(value: float, expected: str) -> None:
    assert _utf8(value) == expected


def test_integer_outside_ijson_range_is_rejected() -> None:
    with pytest.raises(CanonicalizationError):
        canonicalize_json(1 << 53)
    with pytest.raises(CanonicalizationError):
        canonicalize_json(-(1 << 53))


def test_non_finite_number_is_rejected() -> None:
    for value in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(CanonicalizationError):
            canonicalize_json(value)


def test_unsupported_values_are_rejected() -> None:
    for value in ((1, 2), {1, 2}, b"bytes", object()):
        with pytest.raises(CanonicalizationError):
            canonicalize_json(value)


def test_non_string_object_key_is_rejected() -> None:
    with pytest.raises(CanonicalizationError):
        canonicalize_json({1: "one"})


def test_nested_containers() -> None:
    assert _utf8({"arr": [3, 2, 1], "obj": {"b": None, "a": True}}) == (
        '{"arr":[3,2,1],"obj":{"a":true,"b":null}}'
    )


def test_null_and_empty_containers() -> None:
    assert _utf8(None) == "null"
    assert _utf8({}) == "{}"
    assert _utf8([]) == "[]"
