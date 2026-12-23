"""Strict JCS canonicalization tests against the repository contract vectors."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pytest

from app.policy_jcs import MAX_SAFE_INTEGER, canonicalize

REPO_ROOT = Path(__file__).resolve().parents[3]
VECTORS_PATH = REPO_ROOT / "engineering/architecture-v2/contracts/jcs-test-vectors.json"
VECTORS = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))["vectors"]


@pytest.mark.parametrize("vector", VECTORS, ids=lambda v: v["name"])
def test_canonicalizer_matches_contract_vectors(vector: dict[str, object]) -> None:
    canonical = canonicalize(vector["input"])
    assert canonical.decode("utf-8") == vector["canonical_utf8"]
    assert hashlib.sha256(canonical).hexdigest() == vector["sha256"]
    assert canonicalize(canonical) == canonical


def test_canonicalizer_roundtrips_bytes_and_normalizes_numbers() -> None:
    assert canonicalize(b'{"b":2,"a":1}') == b'{"a":1,"b":2}'
    assert canonicalize(b'{"n":1.0,"m":-0.0}') == b'{"m":0,"n":1}'
    assert canonicalize({"a": [True, False, None]}) == b'{"a":[true,false,null]}'
    assert canonicalize(b'"a\\/b"') == b'"a/b"'
    assert canonicalize("\u0001é") == b'"\\u0001\xc3\xa9"'


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{",
        b'{"a":1,}',
        b'{"a":1,"a":2}',
        b'{"x":1.5}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":-Infinity}',
        b"\xff",
        b'"\\ud800"',
        b'{"x":1e}',
    ],
)
def test_canonicalizer_rejects_malformed_or_non_json_bytes(raw: bytes) -> None:
    with pytest.raises(ValueError):
        canonicalize(raw)


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        1.5,
        {1: "a"},
        ("tuple",),
        {"set"},
        object(),
        "\ud800",
    ],
)
def test_canonicalizer_rejects_non_json_python_values(value: object) -> None:
    with pytest.raises(ValueError):
        canonicalize(value)


def test_canonicalizer_rejects_lone_surrogate_object_key() -> None:
    with pytest.raises(ValueError):
        canonicalize({"\ud800": 1})


def test_canonicalizer_rejects_unbounded_numeric_exponents_quickly() -> None:
    started = time.perf_counter()
    payloads = (
        b'{"x":1e999999999}',
        b'{"x":-1e999999999}',
        b'{"x":1e-999999999}',
        b'{"x":' + b"9" * 40 + b"}",
        b'{"x":1e100000}',
    )
    for raw in payloads:
        with pytest.raises(ValueError):
            canonicalize(raw)
    assert time.perf_counter() - started < 0.5


def test_canonicalizer_rejects_integers_outside_rfc8785_safe_range() -> None:
    for value in (MAX_SAFE_INTEGER + 1, -(MAX_SAFE_INTEGER + 1)):
        with pytest.raises(ValueError):
            canonicalize({"value": value})
    raw = f'{{"value":{MAX_SAFE_INTEGER + 1}}}'.encode()
    with pytest.raises(ValueError):
        canonicalize(raw)


def test_canonicalizer_sorts_utf16_code_units() -> None:
    # U+1F600 encodes as D83D DE00; U+E000 is a single unit E000. UTF-16 order
    # puts the surrogate pair before U+E000, unlike code-point order.
    ordered = canonicalize({"\U0001f600": 1, "\ue000": 2})
    assert ordered == '{"\U0001f600":1,"\ue000":2}'.encode("utf-8")
