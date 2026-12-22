"""Unhandled exceptions render the JSON envelope; the ASGI server still logs them.

What these tests prove: the client gets the stable envelope, and the handler's own
log record carries no exception text. What they do **not** prove: that the process
log is free of the message. Starlette's ``ServerErrorMiddleware`` re-raises after
the handler runs, so the ASGI server logs the traceback. The last test pins that
re-raise so the narrower guarantee cannot be re-read as a broader one.
"""

from __future__ import annotations

import json
import logging
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import reqid
from app.auth.client import StaticTokenValidator
from app.config import Settings
from app.errors import unhandled_error_handler
from app.main import create_app

_LEAK = "memory-content-must-not-leak"


def _app_with_failing_route() -> FastAPI:
    app = create_app(
        settings=Settings(database_url=""),
        validator=StaticTokenValidator({}, available=True),
    )

    @app.get("/boom")
    async def boom() -> None:
        msg = f"write failed for {_LEAK}"
        raise RuntimeError(msg)

    return app


def test_unhandled_exception_returns_envelope_and_a_content_free_handler_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = _app_with_failing_route()
    # Starlette's ServerErrorMiddleware re-raises after writing the response; the
    # client is what must see the envelope, so do not let TestClient re-raise.
    # This client never observes the ASGI-level traceback, which is why the
    # assertions below are scoped to the response and to this handler's record.
    inbound = str(uuid4())
    with (
        caplog.at_level(logging.ERROR, logger="app.errors"),
        TestClient(app, raise_server_exceptions=False) as client,
    ):
        resp = client.get("/boom", headers={"X-Request-ID": inbound})

    assert resp.status_code == 500
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert error["message"] == "An unexpected error occurred"
    request_id = error["request_id"]
    assert request_id == inbound
    assert error["timestamp"].endswith("Z")
    assert resp.headers["X-Request-ID"] == request_id
    assert resp.headers.get_list("X-Request-ID") == [request_id]
    # The response never echoes the exception text, type, or traceback.
    assert _LEAK not in resp.text
    assert "RuntimeError" not in resp.text
    assert "Traceback" not in resp.text

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        f"unhandled exception type=RuntimeError method=GET path=/boom request_id={request_id}"
        in message
        for message in messages
    )

    # The handler's record is the leak path it controls: it names the type, method
    # and path, and carries no traceback. This says nothing about the ASGI server's
    # record of the re-raised exception — see the next test.
    assert _LEAK not in caplog.text
    for record in caplog.records:
        assert _LEAK not in record.getMessage()
        assert record.exc_info is None
        assert record.exc_text is None


def test_unhandled_handler_direct_call_shares_request_id_across_body_header_and_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    request = Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/boom",
            "raw_path": b"/boom",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 80),
            "app": FastAPI(),
        }
    )
    token = reqid._request_id_var.set(None)
    try:
        with caplog.at_level(logging.ERROR, logger="app.errors"):
            response = unhandled_error_handler(request, RuntimeError(f"boom {_LEAK}"))
    finally:
        reqid._request_id_var.reset(token)

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/json")
    body = json.loads(response.body)
    assert set(body) == {"error"}
    error = body["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert error["message"] == "An unexpected error occurred"
    request_id = error["request_id"]
    assert UUID(request_id).version == 4
    assert request_id != "-"
    assert error["timestamp"].endswith("Z")
    assert response.headers["X-Request-ID"] == request_id
    assert response.headers.getlist("X-Request-ID") == [request_id]

    text = response.body.decode()
    assert _LEAK not in text
    assert "RuntimeError" not in text
    assert "Traceback" not in text

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        f"unhandled exception type=RuntimeError method=GET path=/boom request_id={request_id}"
        in message
        for message in messages
    )
    assert _LEAK not in caplog.text


def test_unhandled_exception_is_reraised_to_the_asgi_server() -> None:
    """Pin the re-raise: the ASGI server, not this handler, logs the traceback."""
    app = _app_with_failing_route()
    with (
        TestClient(app, raise_server_exceptions=True) as client,
        pytest.raises(RuntimeError, match=_LEAK),
    ):
        client.get("/boom")
