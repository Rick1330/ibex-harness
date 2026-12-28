"""Strict JCS-compatible canonical JSON for policy-snapshot verification.

The parser and domain checks mirror the Go ``packages/canonicaljson`` contract
used to produce JSON Web Key / JCS-style claim payloads, while encoding is
delegated to the shared ``ibex_jcs`` encoder (``packages/ibex_jcs``). It accepts
only JSON values, rejects duplicate object keys and non-finite numbers, sorts
object keys by UTF-16 code units, normalizes integral numbers, and bounds
numeric tokens before any integer conversion to avoid exponent-driven
allocation attacks.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Final, cast

from ibex_jcs import (
    MAX_SAFE_INTEGER,
    CanonicalizationError,
    canonicalize_json,
)

_MIN_SAFE_INTEGER: Final[int] = -MAX_SAFE_INTEGER
_MAX_JSON_NUMBER_CHARS: Final[int] = 32
_SAFE_INTEGER_ERROR: Final[str] = "JSON number is outside RFC 8785 exact integer range"
_NON_FINITE_ERROR: Final[str] = "non-finite JSON number"


def _reject_constant(_text: str) -> object:
    raise ValueError(_NON_FINITE_ERROR)


def _reject_long_number(text: str) -> None:
    if len(text) > _MAX_JSON_NUMBER_CHARS:
        raise ValueError("JSON number is too long")


def _require_safe_integer(value: int) -> int:
    if value < _MIN_SAFE_INTEGER:
        raise ValueError(_SAFE_INTEGER_ERROR)
    if value > MAX_SAFE_INTEGER:
        raise ValueError(_SAFE_INTEGER_ERROR)
    return value


def _parse_json_int(text: str) -> int:
    _reject_long_number(text)
    try:
        return _require_safe_integer(int(text))
    except ValueError as exc:  # pragma: no cover - json already validated digits
        raise ValueError("invalid JSON integer") from exc


def _decimal_from_text(text: str) -> Decimal:
    _reject_long_number(text)
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("invalid JSON number") from exc


def _require_finite_decimal(parsed: Decimal) -> None:
    if not parsed.is_finite():
        raise ValueError(_NON_FINITE_ERROR)


def _require_integral_decimal(parsed: Decimal) -> None:
    if parsed != parsed.to_integral_value():
        raise ValueError("non-integer JSON number")


def _require_safe_integer_decimal(parsed: Decimal) -> None:
    if parsed < _MIN_SAFE_INTEGER:
        raise ValueError(_SAFE_INTEGER_ERROR)
    if parsed > MAX_SAFE_INTEGER:
        raise ValueError(_SAFE_INTEGER_ERROR)


def _decimal_to_int(parsed: Decimal) -> int:
    _require_finite_decimal(parsed)
    _require_integral_decimal(parsed)
    _require_safe_integer_decimal(parsed)
    return int(parsed)


def _parse_json_float(text: str) -> int:
    return _decimal_to_int(_decimal_from_text(text))


def _object_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON object key")
        out[key] = value
    return out


def _loads_strict(raw: bytes) -> object:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("JSON is not valid UTF-8") from exc
    try:
        return json.loads(
            text,
            object_pairs_hook=_object_pairs,
            parse_int=_parse_json_int,
            parse_float=_parse_json_float,
            parse_constant=_reject_constant,
        )
    except (TypeError, RecursionError, ValueError) as exc:
        raise ValueError("invalid JSON") from exc


def _require_valid_code_unit(code: int) -> None:
    if code < 0xD800:
        return
    if code > 0xDFFF:
        return
    raise ValueError("lone surrogate is not valid JSON text")


def _normalize_string(value: str) -> str:
    for char in value:
        _require_valid_code_unit(ord(char))
    return value


def _normalize_float(value: float) -> int:
    if not math.isfinite(value):
        raise ValueError(_NON_FINITE_ERROR)
    if not value.is_integer():
        raise ValueError("non-integer JSON number")
    return _require_safe_integer(int(value))


def _validate_key(key: object) -> str:
    if not isinstance(key, str):
        raise ValueError("JSON object keys must be strings")  # noqa: TRY004
    if any(0xD800 <= ord(char) <= 0xDFFF for char in key):
        raise ValueError("JSON object key is not valid Unicode")
    return key


def _normalize_dict(value: dict[object, object]) -> dict[str, object]:
    keys = [_validate_key(key) for key in value]
    return {key: _normalize_value(value[key]) for key in keys}


def _normalize_none(_value: object) -> object:
    return None


def _normalize_bool(value: object) -> object:
    return value


def _normalize_int(value: object) -> object:
    return _require_safe_integer(cast(int, value))


def _normalize_float_value(value: object) -> object:
    return _normalize_float(cast(float, value))


def _normalize_str(value: object) -> object:
    return _normalize_string(cast(str, value))


def _normalize_list(value: object) -> object:
    return [_normalize_value(item) for item in cast(list[object], value)]


def _normalize_dict_value(value: object) -> object:
    return _normalize_dict(cast(dict[object, object], value))


_NORMALIZERS: Final[dict[type, Callable[[object], object]]] = {
    type(None): _normalize_none,
    bool: _normalize_bool,
    int: _normalize_int,
    float: _normalize_float_value,
    str: _normalize_str,
    list: _normalize_list,
    dict: _normalize_dict_value,
}


def _normalize_value(value: object) -> object:
    normalizer = _NORMALIZERS.get(type(value))
    if normalizer is None:
        raise ValueError("value is not a JSON type")
    return normalizer(value)


def canonicalize(value: object) -> bytes:
    """Return RFC 8785 / JCS-compatible canonical UTF-8 JSON bytes.

    ``bytes``/``bytearray`` inputs are parsed as strict JSON (duplicate object
    keys, non-finite numbers, and non-integer floats are rejected). Python
    values are validated and normalized to standard JSON values before the
    shared encoder; non-JSON types are rejected.
    """
    if isinstance(value, (bytes, bytearray)):
        value = _loads_strict(bytes(value))
    try:
        normalized = _normalize_value(value)
        return canonicalize_json(normalized)
    except CanonicalizationError as exc:
        raise ValueError("value is not canonical JSON") from exc
    except (UnicodeEncodeError, RecursionError) as exc:
        raise ValueError("value is not canonical JSON") from exc
