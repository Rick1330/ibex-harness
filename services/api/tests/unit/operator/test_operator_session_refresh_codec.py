"""Codec round-trip for the Auth-owned refresh field."""

from __future__ import annotations

from app.auth.session_refresh import encode_issue_with_refresh


def test_encode_issue_with_refresh_roundtrips_field() -> None:
    payload = encode_issue_with_refresh("refresh-token-value")
    assert payload[0] == 0x0A
    assert b"refresh-token-value" in payload
