"""Whole-body request caps on the operator MCP HTTP surface."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp_runtime.testing import (
    assert_payload_too_large,
    chunked_mcp_post,
    initialize_payload,
    mcp_headers,
    padded_json_body,
)

from app.protocol import MCP_PROTOCOL_VERSION_HEADER, PROTOCOL_VERSION_LATEST
from tests.fixtures import (
    TOKEN_A,
    AppOptions,
    disabled_settings,
    make_app,
    make_settings,
)

LIMIT = 512
DOCS = "https://docs.example.test"


def _tool_call_payload() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 9,
        "method": "tools/call",
        "params": {"name": "budget.get", "arguments": {"limit": 5}},
    }


def _app(
    *, limit: int = LIMIT, docs_base_url: str = DOCS
) -> tuple[TestClient, list[tuple[Any, Any]], list[str]]:
    calls: list[tuple[Any, Any]] = []

    async def executor(ctx: Any, args: Any) -> dict[str, Any]:
        calls.append((ctx, args))
        return {}

    client, sink = make_app(
        AppOptions(
            settings=make_settings(
                max_request_body_bytes=limit,
                docs_base_url=docs_base_url,
            ),
            executor=executor,
        )
    )
    return client, calls, sink.events


@pytest.mark.parametrize("pad_to", [None, LIMIT], ids=["under-cap", "exact-cap"])
def test_authenticated_body_at_or_under_cap_is_accepted(pad_to: int | None) -> None:
    client, calls, events = _app()
    body = padded_json_body(
        initialize_payload(PROTOCOL_VERSION_LATEST),
        pad_to=pad_to,
    )
    if pad_to is not None:
        assert len(body) == LIMIT
    headers = mcp_headers(
        token=TOKEN_A,
        protocol_header=MCP_PROTOCOL_VERSION_HEADER,
        protocol_version=PROTOCOL_VERSION_LATEST,
    )
    with client:
        response = client.post("/mcp", headers=headers, content=body)
        assert client.app.state.operator.mcp_app.settings.max_request_body_size == LIMIT
    assert response.status_code in (200, 202), response.text
    assert response.json()["result"]["protocolVersion"] == PROTOCOL_VERSION_LATEST
    assert calls == []
    assert events == []


def test_oversized_authenticated_tool_call_returns_ibex_envelope_without_invoking_tool() -> None:
    client, calls, events = _app()
    request_id = str(uuid4())
    body = padded_json_body(_tool_call_payload(), pad_to=LIMIT + 1)
    assert len(body) == LIMIT + 1
    headers = mcp_headers(
        token=TOKEN_A,
        protocol_header=MCP_PROTOCOL_VERSION_HEADER,
        protocol_version=PROTOCOL_VERSION_LATEST,
        request_id=request_id,
    )
    with client:
        response = client.post("/mcp", headers=headers, content=body)
    assert_payload_too_large(response, docs_base_url=DOCS, expected_request_id=request_id)
    assert calls == []
    assert events == []


def _post_oversized_initialize(
    client: TestClient,
    *,
    token: str | None = TOKEN_A,
) -> httpx.Response:
    body = padded_json_body(
        initialize_payload(PROTOCOL_VERSION_LATEST),
        pad_to=LIMIT + 1,
    )
    headers = mcp_headers(
        token=token,
        protocol_header=MCP_PROTOCOL_VERSION_HEADER,
        protocol_version=PROTOCOL_VERSION_LATEST,
    )
    with client:
        return client.post("/mcp", headers=headers, content=body)


def test_oversized_initialize_request_id_and_auth_order() -> None:
    anon_client, anon_calls, anon_events = _app()
    anon_response = _post_oversized_initialize(anon_client, token=None)
    assert anon_response.status_code == 401
    assert "WWW-Authenticate" in anon_response.headers
    assert anon_calls == []
    assert all(event.tool_name == "auth" for event in anon_events)

    client, calls, events = _app()
    response = _post_oversized_initialize(client)
    assert_payload_too_large(response, docs_base_url=DOCS, expected_request_id=None)
    assert calls == []
    assert events == []


def test_chunked_body_without_content_length_over_cap_is_rejected() -> None:
    client, calls, events = _app()
    request_id = str(uuid4())
    body = padded_json_body(_tool_call_payload(), pad_to=LIMIT + 1)
    headers = mcp_headers(
        token=TOKEN_A,
        protocol_header=MCP_PROTOCOL_VERSION_HEADER,
        protocol_version=PROTOCOL_VERSION_LATEST,
        request_id=request_id,
    )
    response = asyncio.run(
        chunked_mcp_post(client.app, body, headers=headers)
    )
    assert_payload_too_large(
        response,
        docs_base_url=DOCS,
        expected_request_id=request_id,
    )
    assert calls == []
    assert events == []


def test_disabled_gateway_probes_unchanged_with_body_cap_configured() -> None:
    client, _sink = make_app(
        AppOptions(
            settings=disabled_settings(
                max_request_body_bytes=1,
                docs_base_url=DOCS,
            ),
            executor=None,
            validator=None,
        )
    )
    with client:
        assert client.get("/health").status_code == 200
        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready", "service": "mcp-operator", "enabled": False}
        assert client.get("/metrics").status_code == 200
        assert client.post("/mcp", content=b"{}").status_code == 404
