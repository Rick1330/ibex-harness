"""Shared assertions for the unified IBEX memory HTTP error envelope."""

from __future__ import annotations

from typing import Any


def assert_error_envelope(response: Any, expected_code: str | None = None) -> dict[str, Any]:
    """Assert ``{"error": {...}}`` plus the legacy 409 ``detail`` mirror."""
    body = response.json()
    expected_top_level = (
        {"error", "detail"} if response.status_code == 409 else {"error"}
    )
    assert set(body) == expected_top_level, body
    error = body["error"]
    assert isinstance(error, dict), body
    if expected_code is not None:
        assert error["code"] == expected_code, error
    assert isinstance(error.get("message"), str) and error["message"]
    request_id = error.get("request_id")
    assert isinstance(request_id, str) and request_id
    assert isinstance(error.get("timestamp"), str) and error["timestamp"].endswith("Z")
    if response.status_code == 409:
        assert body["detail"] == {
            key: value
            for key, value in error.items()
            if key not in ("request_id", "timestamp")
        }, body
    assert response.headers.get("X-Request-ID") == request_id
    if hasattr(response.headers, "get_list"):
        assert response.headers.get_list("X-Request-ID") == [request_id]
    return error


def normalized_error(response: Any, expected_code: str | None = None) -> dict[str, Any]:
    """Return the validated error envelope without per-request metadata."""
    error = assert_error_envelope(response, expected_code)
    return {
        key: value
        for key, value in error.items()
        if key not in ("request_id", "timestamp")
    }
