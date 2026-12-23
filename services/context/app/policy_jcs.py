"""Strict JCS-compatible canonical JSON for policy-snapshot verification.

The canonicalizer mirrors the Go ``packages/canonicaljson`` contract used to
produce JSON Web Key / JCS-style claim payloads. It accepts only JSON values,
rejects duplicate object keys and non-finite numbers, sorts object keys by
UTF-16 code units, normalizes integral numbers, and bounds numeric tokens
before any integer conversion to avoid exponent-driven allocation attacks.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any, Final

MAX_SAFE_INTEGER: Final[int] = (1 << 53) - 1
_MIN_SAFE_INTEGER: Final[int] = -MAX_SAFE_INTEGER
_MAX_JSON_NUMBER_CHARS: Final[int] = 32
_SAFE_INTEGER_ERROR: Final[str] = "JSON number is outside RFC 8785 exact integer range"
_NON_FINITE_ERROR: Final[str] = "non-finite JSON number"
_CONTROL_ESCAPES: Final[dict[str, str]] = {
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}
_ESCAPE_MAP: Final[dict[str, str]] = {
    '"': '\\"',
    "\\": "\\\\",
    **_CONTROL_ESCAPES,
}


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


def _escape_char(char: str) -> str:
    escaped = _ESCAPE_MAP.get(char)
    if escaped is not None:
        return escaped
    code = ord(char)
    if code < 0x20:
        return f"\\u{code:04x}"
    _require_valid_code_unit(code)
    return char


def _encode_string(value: str) -> bytes:
    parts = ['"', *(_escape_char(char) for char in value), '"']
    try:
        return "".join(parts).encode("utf-8")
    except UnicodeEncodeError as exc:  # pragma: no cover - surrogates rejected above
        raise ValueError("string is not valid UTF-8") from exc


def _encode_none(_value: object) -> bytes:
    return b"null"


def _encode_bool(value: bool) -> bytes:
    return b"true" if value else b"false"


def _encode_int(value: int) -> bytes:
    return str(_require_safe_integer(value)).encode("ascii")


def _encode_float(value: float) -> bytes:
    if not math.isfinite(value):
        raise ValueError(_NON_FINITE_ERROR)
    if not value.is_integer():
        raise ValueError("non-integer JSON number")
    return _encode_int(int(value))


def _encode_list(value: list[object]) -> bytes:
    return b"[" + b",".join(_encode_value(item) for item in value) + b"]"


def _require_string_keys(value: dict[object, object]) -> None:
    for key in value:
        if not isinstance(key, str):
            raise ValueError("JSON object keys must be strings")  # noqa: TRY004


def _encode_dict(value: dict[str, object]) -> bytes:
    _require_string_keys(value)
    try:
        items = sorted(value.items(), key=lambda item: item[0].encode("utf-16-be"))
    except UnicodeEncodeError as exc:
        raise ValueError("JSON object key is not valid Unicode") from exc
    encoded = (_encode_string(key) + b":" + _encode_value(item) for key, item in items)
    return b"{" + b",".join(encoded) + b"}"


_ENCODERS: Final[dict[type, Callable[[Any], bytes]]] = {
    type(None): _encode_none,
    bool: _encode_bool,
    int: _encode_int,
    float: _encode_float,
    str: _encode_string,
    list: _encode_list,
    dict: _encode_dict,
}


def _encode_value(value: object) -> bytes:
    encoder = _ENCODERS.get(type(value))
    if encoder is None:
        raise ValueError("value is not a JSON type")
    return encoder(value)


def canonicalize(value: object) -> bytes:
    """Return RFC 8785 / JCS-compatible canonical UTF-8 JSON bytes.

    ``bytes``/``bytearray`` inputs are parsed as strict JSON (duplicate object
    keys, non-finite numbers, and non-integer floats are rejected). Python
    values are encoded directly; non-JSON types are rejected.
    """
    if isinstance(value, (bytes, bytearray)):
        value = _loads_strict(bytes(value))
    try:
        return _encode_value(value)
    except (UnicodeEncodeError, RecursionError) as exc:
        raise ValueError("value is not canonical JSON") from exc
