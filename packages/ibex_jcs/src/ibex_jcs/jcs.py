"""RFC 8785 (JCS) canonical JSON encoding shared across IBEX Python services.

This module is the Python side of the cross-runtime canonicalization contract.
It is used by the idempotency request fingerprint (whose Go side is
``packages/idempotency/fingerprint.go`` over ``packages/canonicaljson``) and
by any other Python service that must emit the same bytes as the Go
canonicalizer. Both read the same golden vectors in
``engineering/architecture-v2/contracts/jcs-test-vectors.json``.

The accepted domain is I-JSON, narrowed to what a request contract can carry
without lossy conversion:

* object keys are strings, sorted by UTF-16 code units (RFC 8785 §3.2.3) rather
  than by code point, which differs for non-BMP keys;
* strings are valid Unicode scalar sequences (no lone surrogates);
* integers stay inside the IEEE-754 exact integer range, ``±(2**53 - 1)``;
* numbers are finite IEEE-754 doubles.

Anything outside that domain raises :class:`CanonicalizationError` instead of
being silently rounded: two runtimes that disagree about a rounded number would
accept the same key with different digests.

Nesting depth is implementation-bounded: this recursive encoder fails closed
with :class:`CanonicalizationError` when Python's recursion limit is reached (a
few hundred levels), while the Go canonicalizer accepts up to about 10,000. A
deep document is therefore rejected, never hashed with different bytes.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

# Largest integer an IEEE-754 double represents exactly (I-JSON range).
MAX_SAFE_INTEGER = (1 << 53) - 1


class CanonicalizationError(ValueError):
    """Raised when a value is outside the JCS/I-JSON fingerprint domain."""


def canonicalize_json(value: Any) -> bytes:
    """Return the RFC 8785 canonical UTF-8 encoding of ``value``."""
    try:
        return _encode_value(value).encode("utf-8")
    except RecursionError as exc:
        raise CanonicalizationError("value is nested too deeply") from exc
    except UnicodeEncodeError as exc:
        raise CanonicalizationError("string is not valid Unicode") from exc


def _encode_value(value: Any) -> str:
    if isinstance(value, Mapping):
        return _encode_object(value)
    if isinstance(value, list):
        return "[" + ",".join(_encode_value(item) for item in value) + "]"
    return _encode_scalar(value)


def _encode_scalar(value: Any) -> str:
    if value is None:
        return "null"
    # bool is a subclass of int; it must be checked first.
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return _encode_int(value)
    if isinstance(value, float):
        return _encode_float(value)
    if isinstance(value, str):
        return _encode_string(value)
    raise CanonicalizationError(f"unsupported JSON value type {type(value).__name__}")


def _encode_int(value: int) -> str:
    if abs(value) > MAX_SAFE_INTEGER:
        raise CanonicalizationError("integer outside the I-JSON exact range")
    return str(value)


def _encode_float(value: float) -> str:
    if not math.isfinite(value):
        raise CanonicalizationError("non-finite JSON number")
    if value == 0:
        # Covers -0.0: ES6 serializes both zeros as "0".
        return "0"
    sign = "-" if value < 0 else ""
    return sign + _format_es6_positive(abs(value))


def _format_es6_positive(value: float) -> str:
    """Format a positive finite double per ECMAScript ``Number::toString``."""
    # repr() is the shortest round-tripping decimal; ES6 repositions it.
    normalized = Decimal(repr(value)).normalize()
    digits = "".join(str(digit) for digit in normalized.as_tuple().digits)
    point = len(digits) + int(normalized.as_tuple().exponent)
    return _place_digits(digits, point)


def _place_digits(digits: str, point: int) -> str:
    """Place the decimal point of ``digits`` per the ES6 formatting rules."""
    count = len(digits)
    if 0 < point <= count:
        fraction = "." + digits[point:] if point < count else ""
        return digits[:point] + fraction
    if count < point <= 21:
        return digits + "0" * (point - count)
    if -6 < point <= 0:
        return "0." + "0" * (-point) + digits
    exponent = point - 1
    mantissa = digits if count == 1 else digits[0] + "." + digits[1:]
    return f"{mantissa}e{'+' if exponent >= 0 else '-'}{abs(exponent)}"


def _encode_string(value: str) -> str:
    _reject_lone_surrogates(value)
    # json.dumps with ensure_ascii=False matches the JCS string escaping for
    # every valid Unicode string: short escapes for \b \t \n \f \r, lowercase
    # \u00xx for the remaining C0 controls, and literal non-ASCII.
    return json.dumps(value, ensure_ascii=False)


def _reject_lone_surrogates(value: str) -> None:
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise CanonicalizationError("lone surrogate in JSON string")


def _encode_object(mapping: Mapping[Any, Any]) -> str:
    keys: list[str] = []
    for key in mapping:
        if not isinstance(key, str):
            raise CanonicalizationError("JSON object key must be a string")
        _reject_lone_surrogates(key)
        keys.append(key)
    # RFC 8785 sorts by UTF-16 code units, not code points.
    keys.sort(key=lambda item: item.encode("utf-16-be"))
    members = (f"{_encode_string(key)}:{_encode_value(mapping[key])}" for key in keys)
    return "{" + ",".join(members) + "}"


__all__ = ["MAX_SAFE_INTEGER", "CanonicalizationError", "canonicalize_json"]
