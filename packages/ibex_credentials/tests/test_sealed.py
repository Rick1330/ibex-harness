"""Tests for sealed per-agent memory credential helpers (ADR-0108)."""

from __future__ import annotations

import base64
import os

import pytest

from ibex_credentials import (
    CredentialBinding,
    SealedCredentialBlob,
    SealedCredentialError,
    build_credential_aad,
    open_memory_credential,
    parse_credential_key,
    seal_memory_credential,
    validate_key_id,
)
from ibex_credentials.sealed import AESGCM, InvalidTag

_KEY_BYTES = bytes(range(32))
_KEY_B64 = base64.b64encode(_KEY_BYTES).decode()
_KEY_B64_RAW = _KEY_B64.rstrip("=")
_KEY_ID = "v1"
_TOKEN_ID = "44444444-4444-4444-8444-444444444444"
_ORG_ID = "11111111-1111-4111-8111-111111111111"
_AGENT_ID = "22222222-2222-4222-8222-222222222222"
_PREFIX = "ibex_pat_33333333-3333-4333-8333-333333333333"
_TOKEN = "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"

_AAD_HEX = (
    "0000001f696265782e6167656e742d6d656d6f72792d63726564656e7469616c2e7631"
    "000000027631"
    "0000002434343434343434342d343434342d343434342d383434342d343434343434343434343434"
    "0000002431313131313131312d313131312d343131312d383131312d313131313131313131313131"
    "0000002432323232323232322d323232322d343232322d383232322d323232323232323232323232"
    "0000002d696265785f7061745f33333333333333332d333333332d343333332d383333332d333333333333333333333333"
)

# Sealed by Go packages/crypto SealWithAAD with _KEY_B64 and the canonical AAD.
_GO_WRAPPED_HEX = (
    "ea48cc9426746a98eda98fee36e1d9f4044c0caa20dd1dc61ad3b2f13eb46feb"
    "c67b5c877c86fc0a26e12879be568128ed22738f507ad65ec67c2cfa"
)
_GO_CIPHERTEXT_HEX = (
    "4ba01bfa6c3e967b54ebe4f7518ee046691cdd8015c3ba8fca2960621cc15fc6"
    "5627346c4387b4ffb94237823d5a7f9ff0773150f6ff1aee4367eb7e78606a3"
    "7a7667705e0d5a2acfed2530aa867faf8358e99f53bdaca0786f3"
)

# Sealed by Python seal_memory_credential with _KEY_B64; opened by Go test.
_PY_WRAPPED_HEX = (
    "a03864f90e64e95b4227fee0a8577b1d2e930f206476ce146ec58adf924ef531"
    "420d1a8e3b33d26874c5cd36779c350e921093876d3f6f3e22e5ac3a"
)
_PY_CIPHERTEXT_HEX = (
    "187fa727e0e4ac449a7a8e65de41cfdfe7fa50ad08730884a37aa4adad4e64cb"
    "8c41fcb3dfaf34eb1718bb8071e66bdf938af27bc21b3ec95f16a663740920b9"
    "1ae947970c22b8f33128ff54ae5902704b3329ff3479269f3960"
)


def _binding(**overrides: str) -> CredentialBinding:
    values = {
        "key_id": _KEY_ID,
        "token_id": _TOKEN_ID,
        "org_id": _ORG_ID,
        "agent_id": _AGENT_ID,
        "token_prefix": _PREFIX,
    }
    values.update(overrides)
    return CredentialBinding(**values)


def _aad() -> bytes:
    return build_credential_aad(_binding())


def _seal() -> tuple[bytes, bytes]:
    return seal_memory_credential(_KEY_BYTES, _binding(), _TOKEN)


def _blob(wrapped: bytes, ciphertext: bytes) -> SealedCredentialBlob:
    return SealedCredentialBlob(wrapped_dek=wrapped, ciphertext=ciphertext)


def _assert_opaque_error(exc_info: pytest.ExceptionInfo[SealedCredentialError]) -> None:
    assert str(exc_info.value) == "invalid sealed memory credential"
    assert exc_info.value.__cause__ is None
    rendered = f"{exc_info.value!r} {exc_info.value}"
    for secret in (_TOKEN, _KEY_B64, _KEY_BYTES.hex()):
        assert secret not in rendered
    assert "ibex_pat_" not in rendered


def test_build_credential_aad_matches_go() -> None:
    assert build_credential_aad(_binding()).hex() == _AAD_HEX


def test_build_credential_aad_normalizes_uuid_case() -> None:
    lower = _binding(
        token_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        org_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        agent_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc",
    )
    upper_values = {
        "token_id": lower.token_id.upper(),
        "org_id": lower.org_id.upper(),
        "agent_id": lower.agent_id.upper(),
    }
    for value in upper_values.values():
        assert value != value.lower(), "uppercase fixture must change under .upper()"
    upper = _binding(**upper_values)
    assert build_credential_aad(lower) == build_credential_aad(upper)


def test_build_credential_aad_changes_per_field() -> None:
    base = _aad()
    variants = [
        build_credential_aad(_binding(key_id="v2")),
        build_credential_aad(_binding(token_id="55555555-5555-4555-8555-555555555555")),
        build_credential_aad(_binding(org_id="99999999-9999-4999-8999-999999999999")),
        build_credential_aad(_binding(agent_id="88888888-8888-4888-8888-888888888888")),
        build_credential_aad(
            _binding(token_prefix="ibex_pat_aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
        ),
    ]
    for variant in variants:
        assert variant != base


def test_parse_credential_key_std_and_raw() -> None:
    assert parse_credential_key(_KEY_B64) == _KEY_BYTES
    assert parse_credential_key(_KEY_B64_RAW) == _KEY_BYTES


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not-base64!!",
        base64.b64encode(b"short").decode(),
        base64.b64encode(b"x" * 33).decode(),
    ],
)
def test_parse_credential_key_errors_name_env_only(raw: str) -> None:
    with pytest.raises(ValueError) as exc_info:
        parse_credential_key(raw)
    message = str(exc_info.value)
    assert "IBEX_MEMORY_CREDENTIAL_KEY" in message
    if raw:
        assert raw not in message


def test_validate_key_id_accepts_and_rejects() -> None:
    for valid in ("v1", "v2.2026", "k-1", "a" * 64):
        assert validate_key_id(valid) == valid
    for invalid in ("", "V1", ".v1", "v/1", "a" * 65, "v 1"):
        with pytest.raises(ValueError) as exc_info:
            validate_key_id(invalid)
        assert "IBEX_MEMORY_CREDENTIAL_KEY_ID" in str(exc_info.value)
        if invalid:
            assert invalid not in str(exc_info.value)


def test_seal_open_roundtrip() -> None:
    wrapped, ciphertext = _seal()
    assert len(wrapped) == 60
    assert 29 <= len(ciphertext) <= 512
    assert open_memory_credential(_KEY_BYTES, _binding(), _blob(wrapped, ciphertext)) == _TOKEN


def test_open_go_sealed_golden_vector() -> None:
    assert (
        open_memory_credential(
            parse_credential_key(_KEY_B64),
            _binding(),
            _blob(
                bytes.fromhex(_GO_WRAPPED_HEX),
                bytes.fromhex(_GO_CIPHERTEXT_HEX),
            ),
        )
        == _TOKEN
    )


def test_open_python_sealed_vector_roundtrips() -> None:
    assert (
        open_memory_credential(
            _KEY_BYTES,
            _binding(),
            _blob(
                bytes.fromhex(_PY_WRAPPED_HEX),
                bytes.fromhex(_PY_CIPHERTEXT_HEX),
            ),
        )
        == _TOKEN
    )


def test_open_rejects_wrong_key_and_aad_field_changes() -> None:
    wrapped, ciphertext = _seal()
    blob = _blob(wrapped, ciphertext)
    wrong = bytes(byte ^ 0xFF for byte in _KEY_BYTES)
    with pytest.raises(SealedCredentialError) as exc_info:
        open_memory_credential(wrong, _binding(), blob)
    _assert_opaque_error(exc_info)

    changed = [
        _binding(key_id="v2"),
        _binding(token_id="55555555-5555-4555-8555-555555555555"),
        _binding(org_id="99999999-9999-4999-8999-999999999999"),
        _binding(agent_id="88888888-8888-4888-8888-888888888888"),
        _binding(token_prefix="ibex_pat_aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"),
    ]
    for binding in changed:
        with pytest.raises(SealedCredentialError) as exc_info:
            open_memory_credential(_KEY_BYTES, binding, blob)
        _assert_opaque_error(exc_info)


def test_open_rejects_tampered_blobs() -> None:
    wrapped, ciphertext = _seal()
    bad_wrapped = bytearray(wrapped)
    bad_wrapped[-1] ^= 0xFF
    bad_ciphertext = bytearray(ciphertext)
    bad_ciphertext[-1] ^= 0xFF
    for w, c in ((bytes(bad_wrapped), ciphertext), (wrapped, bytes(bad_ciphertext))):
        with pytest.raises(SealedCredentialError) as exc_info:
            open_memory_credential(_KEY_BYTES, _binding(), _blob(w, c))
        _assert_opaque_error(exc_info)


@pytest.mark.parametrize("wrapped_len", [0, 59, 61])
@pytest.mark.parametrize("ciphertext_len", [0, 28, 513])
def test_open_rejects_malformed_lengths(wrapped_len: int, ciphertext_len: int) -> None:
    with pytest.raises(SealedCredentialError) as exc_info:
        open_memory_credential(
            _KEY_BYTES,
            _binding(),
            _blob(b"w" * wrapped_len, b"c" * ciphertext_len),
        )
    _assert_opaque_error(exc_info)


def _raw_seal_with_token(key: bytes, token_text: str) -> tuple[bytes, bytes]:
    """Build a structurally valid envelope bypassing PAT validation."""
    aad = _aad()
    dek = os.urandom(32)
    wrapped_nonce = os.urandom(12)
    wrapped = wrapped_nonce + AESGCM(key).encrypt(wrapped_nonce, dek, aad)
    ct_nonce = os.urandom(12)
    ciphertext = ct_nonce + AESGCM(dek).encrypt(ct_nonce, token_text.encode(), aad)
    return wrapped, ciphertext


def test_open_rejects_invalid_pat_shape_and_prefix_mismatch() -> None:
    for bad_token in ("not-a-pat", f"ibex_pat_33333333-3333-4333-8333-333333333333_{'a' * 129}"):
        wrapped, ciphertext = _raw_seal_with_token(_KEY_BYTES, bad_token)
        with pytest.raises(SealedCredentialError) as exc_info:
            open_memory_credential(_KEY_BYTES, _binding(), _blob(wrapped, ciphertext))
        _assert_opaque_error(exc_info)

    mismatch_prefix = "ibex_pat_aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    wrapped, ciphertext = _seal()
    with pytest.raises(SealedCredentialError) as exc_info:
        open_memory_credential(
            _KEY_BYTES,
            _binding(token_prefix=mismatch_prefix),
            _blob(wrapped, ciphertext),
        )
    _assert_opaque_error(exc_info)


def test_seal_rejects_invalid_key_id_and_token() -> None:
    with pytest.raises(SealedCredentialError):
        seal_memory_credential(_KEY_BYTES, _binding(key_id="BAD"), _TOKEN)
    with pytest.raises(SealedCredentialError):
        seal_memory_credential(_KEY_BYTES, _binding(), "short")
    with pytest.raises(SealedCredentialError):
        seal_memory_credential(b"short", _binding(), _TOKEN)


def test_invalid_tag_helper_is_wired() -> None:
    # Guard the imported exception type so a cryptography upgrade cannot silently
    # change the failure path without a test failure.
    assert issubclass(InvalidTag, Exception)
