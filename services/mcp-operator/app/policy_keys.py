"""Policy-signing key set parsing for ``policy-snapshot.v1`` verification."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from authclient.codec import MAX_KEY_ID_BYTES
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509 import load_pem_x509_certificate

MIN_RSA_KEY_BITS: int = 2048


class PolicyKeySet:
    """Authority-owned policy-signing public keys keyed by ``key_id``."""

    def __init__(self, keys: Mapping[str, rsa.RSAPublicKey]) -> None:
        if not keys:
            raise ValueError("policy snapshot key set must not be empty")
        self._keys = _normalize_keys(keys)

    def lookup(self, key_id: str) -> rsa.RSAPublicKey | None:
        return self._keys.get(key_id)

    @property
    def key_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._keys))


def _normalize_keys(keys: Mapping[str, rsa.RSAPublicKey]) -> dict[str, rsa.RSAPublicKey]:
    normalized: dict[str, rsa.RSAPublicKey] = {}
    for raw_id, key in keys.items():
        _store_key(normalized, raw_id, key)
    return normalized


def _store_key(
    target: dict[str, rsa.RSAPublicKey], raw_id: str, key: rsa.RSAPublicKey
) -> None:
    key_id = _checked_key_id(raw_id)
    if key_id in target:
        raise ValueError(f"duplicate policy snapshot key id {key_id!r}")
    if not isinstance(key, rsa.RSAPublicKey):
        raise TypeError(f"policy snapshot key {key_id!r} is not an RSA public key")
    if key.key_size < MIN_RSA_KEY_BITS:
        raise ValueError(f"policy snapshot key {key_id!r} is too weak")
    target[key_id] = key


def _checked_key_id(raw_id: object) -> str:
    if not isinstance(raw_id, str):
        raise TypeError("policy snapshot key id must be text")
    return _normalize_key_id_text(raw_id.strip(), "policy snapshot key id")


def _normalize_key_id_text(key_id: str, label: str) -> str:
    if not key_id:
        raise ValueError(f"{label} must not be empty")
    _require_encodable_key_id(key_id, label)
    return key_id


def _require_encodable_key_id(key_id: str, label: str) -> None:
    try:
        encoded = key_id.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{label} is not valid text") from exc
    if len(encoded) > MAX_KEY_ID_BYTES:
        raise ValueError(f"{label} exceeds decoder limit")


def parse_public_key_pem(pem_data: str) -> rsa.RSAPublicKey:
    """Parse one RSA public key (PKIX PEM or X.509 certificate)."""
    _require_pem_text(pem_data)
    return _require_supported_key(_load_public_key(pem_data.encode("utf-8")))


def _require_pem_text(pem_data: object) -> None:
    if not isinstance(pem_data, str):
        raise TypeError("public key PEM must be text")
    if not pem_data.strip():
        raise ValueError("invalid public key PEM")


def _require_supported_key(loaded: Any) -> rsa.RSAPublicKey:
    if not isinstance(loaded, rsa.RSAPublicKey):
        raise TypeError("public key is not RSA")
    if loaded.key_size < MIN_RSA_KEY_BITS:
        raise ValueError("public key is too weak")
    return loaded


def _load_public_key(raw: bytes) -> rsa.RSAPublicKey | Any:
    loaded = _try_load_public_key(raw)
    if loaded is not None:
        return loaded
    return _load_certificate_key(raw)


def _try_load_public_key(raw: bytes) -> Any | None:
    try:
        return serialization.load_pem_public_key(raw)
    except (TypeError, ValueError, UnsupportedAlgorithm):
        return None


def _load_certificate_key(raw: bytes) -> Any:
    try:
        return load_pem_x509_certificate(raw).public_key()
    except (TypeError, ValueError, UnsupportedAlgorithm) as exc:
        raise ValueError("invalid public key PEM") from exc


def parse_policy_key_set_json(raw: object) -> PolicyKeySet:
    """Parse ``{"key_id": "<PEM>"}`` from server configuration (never callers)."""
    decoded = _decode_key_set(raw)
    keys: dict[str, rsa.RSAPublicKey] = {}
    for raw_id, pem_data in decoded.items():
        _store_parsed_key(keys, raw_id, pem_data)
    return PolicyKeySet(keys)


def _decode_key_set(raw: object) -> dict[str, Any]:
    if not isinstance(raw, str):
        raise TypeError("policy snapshot key set must be a JSON object string")
    if not raw or not raw.strip():
        raise ValueError("policy snapshot key set is empty")
    decoded = _load_json_object(raw)
    if not decoded:
        raise ValueError("policy snapshot key set must not be empty")
    return decoded


class _DuplicateKeyError(ValueError):
    """Duplicate JSON object property inside the key-set configuration."""


def _load_json_object(raw: str) -> dict[str, Any]:
    try:
        decoded = json.loads(raw, object_pairs_hook=_reject_duplicate_object_keys)
    except _DuplicateKeyError as exc:
        raise ValueError("duplicate policy snapshot key id") from exc
    except (TypeError, ValueError) as exc:
        raise ValueError("policy snapshot key set is not valid JSON") from exc
    if not isinstance(decoded, dict):
        raise TypeError("policy snapshot key set must be a JSON object")
    return decoded


def _reject_duplicate_object_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError()
        result[key] = value
    return result


def _store_parsed_key(
    keys: dict[str, rsa.RSAPublicKey], raw_id: object, pem_data: object
) -> None:
    if not isinstance(raw_id, str) or not isinstance(pem_data, str):
        raise TypeError("policy snapshot key set entries must be strings")
    key_id = _checked_key_id(raw_id)
    if key_id in keys:
        raise ValueError(f"duplicate policy snapshot key id {key_id!r}")
    keys[key_id] = _parse_key_entry(key_id, pem_data)


def _parse_key_entry(key_id: str, pem_data: str) -> rsa.RSAPublicKey:
    try:
        return parse_public_key_pem(pem_data)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"policy snapshot key {key_id!r} is invalid") from exc


__all__ = [
    "MIN_RSA_KEY_BITS",
    "PolicyKeySet",
    "parse_policy_key_set_json",
    "parse_public_key_pem",
]
