"""Policy-snapshot key-set parsing and revocation normalization."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Final

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.policy_jcs import _loads_strict

MIN_RSA_KEY_BITS: int = 2048
_INVALID_PEM_ERROR: Final[str] = "invalid policy public key PEM"


def _pem_bytes(pem_data: object) -> bytes:
    if isinstance(pem_data, str):
        return pem_data.encode("utf-8")
    if isinstance(pem_data, (bytes, bytearray)):
        return bytes(pem_data)
    raise ValueError(_INVALID_PEM_ERROR)


def _public_key_from_certificate(data: bytes) -> object:
    try:
        cert = x509.load_pem_x509_certificate(data)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError(_INVALID_PEM_ERROR) from None
    return cert.public_key()


def _load_public_key(data: bytes) -> object:
    try:
        return serialization.load_pem_public_key(data)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        return _public_key_from_certificate(data)


def _require_rsa_public_key(key: object) -> rsa.RSAPublicKey:
    if not isinstance(key, rsa.RSAPublicKey):
        raise ValueError("policy public key must be RSA")  # noqa: TRY004
    if key.key_size < MIN_RSA_KEY_BITS:
        raise ValueError("policy public key is too weak")
    return key


def parse_public_key_pem(pem_data: object) -> rsa.RSAPublicKey:
    """Parse one RSA public key (PKIX) or RSA X.509 certificate PEM."""
    data = _pem_bytes(pem_data)
    if not data.strip():
        raise ValueError(_INVALID_PEM_ERROR)
    return _require_rsa_public_key(_load_public_key(data))


def _normalize_key_id(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError("policy signing key id must be a string")  # noqa: TRY004
    key_id = raw.strip()
    if not key_id:
        raise ValueError("policy signing key id must not be blank")
    return key_id


def _require_json_object_text(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError("policy key set must be a JSON object string")  # noqa: TRY004
    if not raw.strip():
        raise ValueError("policy key set is empty")
    return raw


def _decode_key_set_json(raw: str) -> object:
    try:
        return _loads_strict(raw.encode("utf-8"))
    except ValueError:
        raise ValueError("policy key set is not valid JSON") from None


def _require_nonempty_key_object(decoded: object) -> dict[object, object]:
    if not isinstance(decoded, dict):
        raise ValueError("policy key set must be a non-empty JSON object")  # noqa: TRY004
    if not decoded:
        raise ValueError("policy key set must be a non-empty JSON object")
    return decoded


def _decode_key_set(raw: object) -> dict[object, object]:
    text = _require_json_object_text(raw)
    decoded = _decode_key_set_json(text)
    return _require_nonempty_key_object(decoded)


def _add_key_set_entry(
    keys: dict[str, rsa.RSAPublicKey],
    key_id_raw: object,
    pem_data: object,
) -> None:
    if not isinstance(pem_data, str):
        raise ValueError("policy key set values must be PEM strings")  # noqa: TRY004
    key_id = _normalize_key_id(key_id_raw)
    if key_id in keys:
        raise ValueError("duplicate policy signing key id")
    try:
        keys[key_id] = parse_public_key_pem(pem_data)
    except ValueError:
        raise ValueError("invalid policy public key") from None


def parse_key_set_json(raw: object) -> dict[str, rsa.RSAPublicKey]:
    """Parse a JSON object of key_id -> PEM-encoded RSA public key."""
    decoded = _decode_key_set(raw)
    keys: dict[str, rsa.RSAPublicKey] = {}
    for key_id_raw, pem_data in decoded.items():
        _add_key_set_entry(keys, key_id_raw, pem_data)
    return keys


def _parse_raw_public_key(raw_key: object) -> rsa.RSAPublicKey:
    if isinstance(raw_key, rsa.RSAPublicKey):
        return raw_key
    if not isinstance(raw_key, (str, bytes, bytearray)):
        raise ValueError("policy signing key must be an RSA public key")  # noqa: TRY004
    try:
        return parse_public_key_pem(raw_key)
    except ValueError:
        raise ValueError("invalid policy public key") from None


def _require_key_size(key: rsa.RSAPublicKey) -> rsa.RSAPublicKey:
    if key.key_size < MIN_RSA_KEY_BITS:
        raise ValueError("policy public key is too weak")
    return key


def _coerce_public_key(raw_key: object) -> rsa.RSAPublicKey:
    return _require_key_size(_parse_raw_public_key(raw_key))


def _require_key_mapping(keys: object) -> Mapping[object, object]:
    if not isinstance(keys, Mapping):
        raise ValueError("policy signing key set must not be empty")  # noqa: TRY004
    if not keys:
        raise ValueError("policy signing key set must not be empty")
    return keys


def _normalize_keys(keys: object) -> dict[str, rsa.RSAPublicKey]:
    mapping = _require_key_mapping(keys)
    out: dict[str, rsa.RSAPublicKey] = {}
    for raw_id, raw_key in mapping.items():
        key_id = _normalize_key_id(raw_id)
        if key_id in out:
            raise ValueError("duplicate policy signing key id")
        out[key_id] = _coerce_public_key(raw_key)
    return out


def _revoked_entries(raw: object) -> list[object]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, Iterable):
        return list(raw)
    raise ValueError("revoked key ids must be a sequence")


def _normalize_revoked(raw: object) -> frozenset[str]:
    revoked: set[str] = set()
    for entry in _revoked_entries(raw):
        if not isinstance(entry, str):
            raise ValueError("revoked key id must be a string")  # noqa: TRY004
        key_id = entry.strip()
        if not key_id:
            raise ValueError("revoked key id must not be blank")
        revoked.add(key_id)
    return frozenset(revoked)
