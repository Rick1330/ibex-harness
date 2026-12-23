"""RFC 8785 (JCS) canonicalization for ``policy-snapshot.v1`` claim payloads.

The claim schema contains strings and bounded integers, so canonicalization is
deliberately strict: only JSON values the claim contract can carry are encoded.
Object keys sort by UTF-16 code units, strings keep RFC 8785 escaping, and
numbers use ECMAScript serialization. Failures raise a malformed-snapshot error
via the shared exception type passed by the verifier.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

MAX_PAYLOAD_BYTES = 16 * 1024
# Claim integers must stay inside the IEEE-754 exact integer range so Python's
# canonical bytes match the Go issuer's RFC 8785 canonicalization exactly.
MAX_SAFE_INTEGER = (1 << 53) - 1


class CanonicalizationError(ValueError):
    """Raised when a value cannot be represented as canonical JCS bytes."""


def canonicalize_json(value: Any) -> bytes:
    """Return RFC 8785 canonical UTF-8 JSON bytes for the supported value set."""
    try:
        return _encode_value(value).encode("utf-8")
    except (RecursionError, UnicodeEncodeError) as exc:
        raise CanonicalizationError("value cannot be canonicalized") from exc


def _encode_value(value: Any) -> str:
    if isinstance(value, Mapping):
        return _encode_object(value)
    if isinstance(value, list):
        return "[" + ",".join(_encode_value(item) for item in value) + "]"
    return _encode_scalar(value)


def _encode_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return _encode_int(value)
    if isinstance(value, float):
        return _encode_float(value)
    if isinstance(value, str):
        return _encode_string(value)
    raise CanonicalizationError("unsupported JSON value")


def _encode_int(value: int) -> str:
    if abs(value) > MAX_SAFE_INTEGER:
        raise CanonicalizationError("integer outside RFC 8785 exact range")
    return str(value)


def _encode_string(value: str) -> str:
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise CanonicalizationError("lone surrogate in JSON string")
    return json.dumps(value, ensure_ascii=False)


def _encode_float(value: float) -> str:
    if not math.isfinite(value):
        raise CanonicalizationError("non-finite JSON number")
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    return sign + _format_es6_positive(abs(value))


def _format_es6_positive(value: float) -> str:
    """Format a positive finite float per ECMAScript Number::toString (RFC 8785)."""
    normalized = Decimal(repr(value)).normalize()
    digits = "".join(str(digit) for digit in normalized.as_tuple().digits)
    if not digits or not digits.strip("0"):
        return "0"
    exponent = int(normalized.as_tuple().exponent)
    return _format_es6_digits(digits, len(digits) + exponent)


def _format_es6_digits(digits: str, point: int) -> str:
    count = len(digits)
    if 0 < point <= count:
        fraction = "." + digits[point:] if point < count else ""
        return digits[:point] + fraction
    if count < point <= 21:
        return digits + "0" * (point - count)
    if -5 <= point <= 0:
        return "0." + "0" * (-point) + digits
    return _format_scientific(digits, point - 1)


def _format_scientific(digits: str, exponent: int) -> str:
    sign = "+" if exponent >= 0 else "-"
    mantissa = digits if len(digits) == 1 else digits[0] + "." + digits[1:]
    return f"{mantissa}e{sign}{abs(exponent)}"


def _encode_object(mapping: Mapping[Any, Any]) -> str:
    keys = [_object_key(key) for key in mapping]
    keys.sort(key=lambda item: item.encode("utf-16-be"))
    parts = [
        _encode_string(key) + ":" + _encode_value(mapping[key])
        for key in keys
    ]
    return "{" + ",".join(parts) + "}"


def _object_key(key: Any) -> str:
    if not isinstance(key, str):
        raise CanonicalizationError("JSON object key must be a string")
    if any(0xD800 <= ord(char) <= 0xDFFF for char in key):
        raise CanonicalizationError("lone surrogate in JSON key")
    return key


__all__ = ["MAX_PAYLOAD_BYTES", "MAX_SAFE_INTEGER", "CanonicalizationError", "canonicalize_json"]
