"""Contract tests for runtime-checked S14 metadata formatters.

These tests also act as mutation checks: replacing a formatter with ``str`` or
another leaky callable must make the shared contract assertions fail.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from uuid import UUID

import pytest

from app.error_metadata import (
    field_metadata_label,
    int_metadata_label,
    uuid_metadata_label,
)

MARKER = "S14-SYNTHETIC-MARKER"


class _SecretObject:
    def __str__(self) -> str:
        raise AssertionError(MARKER)

    def __repr__(self) -> str:
        raise AssertionError(MARKER)

    def __format__(self, spec: str) -> str:
        del spec
        raise AssertionError(MARKER)


class _SecretUuid(UUID):
    def __str__(self) -> str:
        raise AssertionError(MARKER)


class _SecretInt(int):
    def __str__(self) -> str:
        raise AssertionError(MARKER)


class _SecretString(str):
    def __str__(self) -> str:
        raise AssertionError(MARKER)


def assert_uuid_contract(label: Callable[[object], str]) -> None:
    for number in (0, 1, (1 << 128) - 1):
        value = UUID(int=number)
        assert label(value) == str(value)
        assert len(label(value)) == 36
        assert re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", label(value)
        )
    for value in (
        MARKER,
        str(UUID(int=1)),
        {"content": MARKER},
        [MARKER],
        None,
        True,
        123,
        _SecretObject(),
        _SecretUuid(int=1),
        UUID.__new__(UUID),
    ):
        assert label(value) == "unknown"
    for corrupt in (MARKER, _SecretObject(), True, -1, 1 << 128):
        value = UUID.__new__(UUID)
        object.__setattr__(value, "int", corrupt)
        assert label(value) == "unknown"
    assert MARKER not in f"record {label(MARKER)}"


def assert_int_contract(label: Callable[[object], str]) -> None:
    for value in (0, 1, -1, (1 << 63) - 1, -(1 << 63)):
        assert label(value) == str(value)
    for value in (
        True,
        1.0,
        MARKER,
        _SecretObject(),
        _SecretInt(1),
        None,
        [1],
        (1 << 63),
        -(1 << 63) - 1,
    ):
        assert label(value) == "unknown"
    assert MARKER not in f"record {label(MARKER)}"


def assert_field_contract(label: Callable[[object], str]) -> None:
    for value in ("backend", "confidence", "embedding_model", "limit", "memory:write"):
        assert label(value) == value
    for value in (
        MARKER,
        "request_content",
        _SecretString("content"),
        _SecretObject(),
        1,
        None,
        ["content"],
    ):
        assert label(value) == "unknown"
    assert MARKER not in f"record {label(MARKER)}"


def test_uuid_metadata_contract() -> None:
    assert_uuid_contract(uuid_metadata_label)


def test_int_metadata_contract() -> None:
    assert_int_contract(int_metadata_label)


def test_field_metadata_contract() -> None:
    assert_field_contract(field_metadata_label)


def test_uuid_contract_detects_loss_of_runtime_validation() -> None:
    with pytest.raises(AssertionError):
        assert_uuid_contract(str)


def test_int_contract_detects_loss_of_runtime_validation() -> None:
    with pytest.raises(AssertionError):
        assert_int_contract(str)


def test_field_contract_detects_loss_of_runtime_validation() -> None:
    with pytest.raises(AssertionError):
        assert_field_contract(str)


def test_malicious_values_never_invoke_formatting() -> None:
    secret = _SecretObject()
    assert uuid_metadata_label(secret) == "unknown"
    assert int_metadata_label(secret) == "unknown"
    assert field_metadata_label(secret) == "unknown"
