"""Sealed per-agent memory credentials (ADR-0108).

The bootstrap command seals each per-agent PAT with a master KEK. The database
stores a wrapped DEK and ciphertext; the context assembly service unwraps and
opens the credential with the same key and canonical AAD.

Envelope format (matching Go ``packages/crypto``)::

    wrapped_dek = nonce(12) || AES-GCM(KEK, DEK, AAD)       # 60 bytes
    ciphertext  = nonce(12) || AES-GCM(DEK, token, AAD)

Both layers authenticate the same canonical AAD. No error message or exception
chain contains the master key, DEK, ciphertext, or token value.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

AAD_DOMAIN = "ibex.agent-memory-credential.v1"
KEY_ENV_VAR = "IBEX_MEMORY_CREDENTIAL_KEY"
KEY_ID_ENV_VAR = "IBEX_MEMORY_CREDENTIAL_KEY_ID"

_NONCE_SIZE = 12
_KEY_SIZE = 32
_DEK_SIZE = 32
_WRAPPED_DEK_SIZE = _NONCE_SIZE + _DEK_SIZE + 16  # 60
_MIN_CIPHERTEXT_SIZE = _NONCE_SIZE + 16 + 1  # 29
_MAX_CIPHERTEXT_SIZE = 512
_MAX_TOKEN_BYTES = 128
_MAX_KEY_ID_LENGTH = 64

_KEY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_PAT_RE = re.compile(
    r"^(ibex_pat_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    r"_[A-Za-z0-9_-]{16,128}$"
)

_KEY_ERROR = f"{KEY_ENV_VAR} must be a base64-encoded 32-byte key"
_KEY_ID_ERROR = (
    f"{KEY_ID_ENV_VAR} must match ^[a-z0-9][a-z0-9._-]*$ and be at most "
    f"{_MAX_KEY_ID_LENGTH} characters"
)
_CREDENTIAL_ERROR = "invalid sealed memory credential"


class SealedCredentialError(ValueError):
    """Raised for any sealed credential failure with a constant message.

    The message never carries the key, DEK, ciphertext, or token value, and
    callers cannot accidentally inspect a chained cause for secret material.
    """

    def __init__(self) -> None:
        super().__init__(_CREDENTIAL_ERROR)


@dataclass(frozen=True, slots=True)
class CredentialBinding:
    """The non-secret identifiers bound into a credential's canonical AAD."""

    key_id: str = field(repr=False)
    token_id: str = field(repr=False)
    org_id: str = field(repr=False)
    agent_id: str = field(repr=False)
    token_prefix: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class SealedCredentialBlob:
    """The two sealed envelope blobs; excluded from ``repr`` in full."""

    wrapped_dek: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)


def build_credential_aad(binding: CredentialBinding) -> bytes:
    """Return the canonical AAD matching Go ``AgentMemoryCredentialAAD``."""
    fields = (
        AAD_DOMAIN,
        binding.key_id,
        binding.token_id.lower(),
        binding.org_id.lower(),
        binding.agent_id.lower(),
        binding.token_prefix,
    )
    out = bytearray()
    for field_text in fields:
        encoded = field_text.encode("utf-8")
        out += len(encoded).to_bytes(4, "big")
        out += encoded
    return bytes(out)


def parse_credential_key(raw: str) -> bytes:
    """Decode a standard or unpadded base64 32-byte master key.

    The error names only the environment variable, never the supplied value.
    """
    if not isinstance(raw, str) or not raw:
        raise ValueError(_KEY_ERROR)
    decoded = _decode_base64(raw)
    if decoded is None or len(decoded) != _KEY_SIZE:
        raise ValueError(_KEY_ERROR)
    return decoded


def _decode_base64(raw: str) -> bytes | None:
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        pass
    try:
        padded = raw + "=" * (-len(raw) % 4)
        return base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError):
        return None


def validate_key_id(raw: object) -> str:
    """Validate the key identifier against the SQL CHECK pattern and length."""
    if not isinstance(raw, str):
        raise ValueError(_KEY_ID_ERROR)  # noqa: TRY004 - validator contract is ValueError
    if not _key_id_in_range(raw) or not _key_id_pattern_ok(raw):
        raise ValueError(_KEY_ID_ERROR)
    return raw


def _key_id_in_range(raw: str) -> bool:
    return 1 <= len(raw) <= _MAX_KEY_ID_LENGTH


def _key_id_pattern_ok(raw: str) -> bool:
    return _KEY_ID_RE.fullmatch(raw) is not None


def open_memory_credential(
    key: bytes,
    binding: CredentialBinding,
    blob: SealedCredentialBlob,
) -> str:
    """Open a sealed per-agent memory credential and return its PAT.

    Every failure raises :class:`SealedCredentialError` with the constant
    message, including malformed lengths, wrong key, tampered bytes, changed
    AAD fields, invalid UTF-8/PAT shape, and a prefix that does not match the
    plaintext token.
    """
    try:
        return _open_memory_credential(key, binding, blob)
    except Exception:  # noqa: BLE001 - collapse every failure to one opaque error
        raise SealedCredentialError() from None


def _open_memory_credential(
    key: bytes,
    binding: CredentialBinding,
    blob: SealedCredentialBlob,
) -> str:
    _require_key(key)
    validate_key_id(binding.key_id)
    _require_sealed_lengths(blob.wrapped_dek, blob.ciphertext)
    aad = build_credential_aad(binding)
    dek = _decrypt_dek(key, blob.wrapped_dek, aad)
    plaintext = _decrypt_token(dek, blob.ciphertext, aad)
    token = plaintext.decode("utf-8")
    _validate_token_and_prefix(token, binding.token_prefix)
    return token


def seal_memory_credential(
    key: bytes,
    binding: CredentialBinding,
    token: str,
) -> tuple[bytes, bytes]:
    """Seal a PAT with fresh random DEK and nonces for cross-language tests.

    Returns ``(wrapped_dek, ciphertext)``. Production sealing is done by the Go
    bootstrap command; this helper lets tests prove both implementations
    interoperate. Inputs are validated and failures use the same opaque error.
    """
    try:
        return _seal_memory_credential(key, binding, token)
    except Exception:  # noqa: BLE001 - collapse every failure to one opaque error
        raise SealedCredentialError() from None


def _seal_memory_credential(
    key: bytes,
    binding: CredentialBinding,
    token: str,
) -> tuple[bytes, bytes]:
    _require_key(key)
    validate_key_id(binding.key_id)
    _validate_token_and_prefix(token, binding.token_prefix)
    aad = build_credential_aad(binding)
    dek = os.urandom(_DEK_SIZE)
    wrapped = _seal_blob(key, dek, aad)
    ciphertext = _seal_blob(dek, token.encode("utf-8"), aad)
    if len(wrapped) != _WRAPPED_DEK_SIZE:  # pragma: no cover - invariant
        raise SealedCredentialError()
    _require_sealed_lengths(wrapped, ciphertext)
    return wrapped, ciphertext


def _seal_blob(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(_NONCE_SIZE)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _require_key(key: bytes) -> None:
    if not isinstance(key, (bytes, bytearray)) or len(key) != _KEY_SIZE:
        raise SealedCredentialError()


def _require_sealed_lengths(wrapped_dek: bytes, ciphertext: bytes) -> None:
    _require_bytes(wrapped_dek)
    _require_bytes(ciphertext)
    if len(wrapped_dek) != _WRAPPED_DEK_SIZE:
        raise SealedCredentialError()
    _require_ciphertext_length(ciphertext)


def _require_bytes(value: object) -> None:
    if not isinstance(value, (bytes, bytearray)):
        raise SealedCredentialError()


def _require_ciphertext_length(ciphertext: bytes) -> None:
    if not _MIN_CIPHERTEXT_SIZE <= len(ciphertext) <= _MAX_CIPHERTEXT_SIZE:
        raise SealedCredentialError()


def _decrypt_dek(key: bytes, wrapped_dek: bytes, aad: bytes) -> bytes:
    nonce = wrapped_dek[:_NONCE_SIZE]
    try:
        dek = AESGCM(key).decrypt(nonce, wrapped_dek[_NONCE_SIZE:], aad)
    except InvalidTag:
        raise SealedCredentialError() from None
    if len(dek) != _DEK_SIZE:
        raise SealedCredentialError()
    return dek


def _decrypt_token(dek: bytes, ciphertext: bytes, aad: bytes) -> bytes:
    nonce = ciphertext[:_NONCE_SIZE]
    try:
        return AESGCM(dek).decrypt(nonce, ciphertext[_NONCE_SIZE:], aad)
    except InvalidTag:
        raise SealedCredentialError() from None


def _validate_token_and_prefix(token: object, token_prefix: str) -> None:
    text = _validate_token_shape(token)
    match = _PAT_RE.fullmatch(text)
    if match is None or match.group(1) != token_prefix:
        raise SealedCredentialError()


def _validate_token_shape(token: object) -> str:
    if not isinstance(token, str) or len(token.encode("utf-8")) > _MAX_TOKEN_BYTES:
        raise SealedCredentialError()
    return token
