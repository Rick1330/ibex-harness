"""Whole-body request caps on the memory MCP HTTP surface."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp_runtime.testing import (
    assert_payload_too_large,
    chunked_mcp_post,
    initialize_payload,
    mcp_headers,
    padded_json_body,
)

from app.agent_verifier import AllowAllAgentVerifier
from app.audit import MemoryAuditSink
from app.auth import StaticTokenValidator, ValidateResult
from app.config import Settings, get_settings
from app.main import CreateAppDeps, create_app
from app.permissions import MEMORY_READ, MEMORY_WRITE
from app.protocol import (
    MCP_PROTOCOL_VERSION_HEADER,
    PROTOCOL_VERSION_LATEST,
)
from tests.memory_fixtures import empty_search_response, memory_client_for

ORG = UUID("11111111-1111-1111-1111-111111111111")
AGENT = UUID("22222222-2222-2222-2222-222222222222")
TOKEN = "tok-body-limit"
LIMIT = 512
DOCS = "https://docs.example.test"


@pytest.fixture(autouse=True)
def _clear_settings() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _search_call_payload() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 9,
        "method": "tools/call",
        "params": {"name": "search_memory", "arguments": {"query": "must-not-run"}},
    }


def _app(*, limit: int = LIMIT, docs_base_url: str = DOCS) -> tuple[FastAPI, MemoryAuditSink, list[httpx.Request]]:
    outbound: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        outbound.append(request)
        return empty_search_response()

    settings = Settings(
        transport="streamable_http",
        resource_url="http://testserver/mcp",
        auth_server_url="http://auth.test",
        auth_grpc_addr="127.0.0.1:1",
        max_request_body_bytes=limit,
        docs_base_url=docs_base_url,
    )
    validator = StaticTokenValidator(
        {
            TOKEN: ValidateResult(
                org_id=ORG,
                permissions=MEMORY_READ | MEMORY_WRITE,
                agent_id=AGENT,
            )
        }
    )
    sink = MemoryAuditSink()
    application = create_app(
        settings=settings,
        deps=CreateAppDeps(
            validator=validator,
            audit_sink=sink,
            memory_client=memory_client_for(handler),
            agent_verifier=AllowAllAgentVerifier(),
        ),
    )
    return application, sink, outbound


@pytest.mark.parametrize("pad_to", [None, LIMIT], ids=["under-cap", "exact-cap"])
def test_authenticated_body_at_or_under_cap_is_accepted(pad_to: int | None) -> None:
    application, sink, outbound = _app()
    body = padded_json_body(
        initialize_payload(PROTOCOL_VERSION_LATEST),
        pad_to=pad_to,
    )
    if pad_to is not None:
        assert len(body) == LIMIT
    headers = mcp_headers(
        token=TOKEN,
        protocol_header=MCP_PROTOCOL_VERSION_HEADER,
        protocol_version=PROTOCOL_VERSION_LATEST,
    )
    with TestClient(application) as client:
        response = client.post("/mcp", headers=headers, content=body)
        assert application.state.mcp.mcp_app.settings.max_request_body_size == LIMIT
    assert response.status_code in (200, 202), response.text
    assert response.json()["result"]["protocolVersion"] == PROTOCOL_VERSION_LATEST
    assert outbound == []
    assert sink.events == []


def test_oversized_authenticated_tool_call_returns_ibex_envelope_without_invoking_tool() -> None:
    application, sink, outbound = _app()
    request_id = str(uuid4())
    body = padded_json_body(_search_call_payload(), pad_to=LIMIT + 1)
    assert len(body) == LIMIT + 1
    headers = mcp_headers(
        token=TOKEN,
        protocol_header=MCP_PROTOCOL_VERSION_HEADER,
        protocol_version=PROTOCOL_VERSION_LATEST,
        request_id=request_id,
    )
    with TestClient(application) as client:
        response = client.post("/mcp", headers=headers, content=body)
    assert_payload_too_large(response, docs_base_url=DOCS, expected_request_id=request_id)
    assert outbound == []
    assert sink.events == []


def _post_oversized_initialize(
    application: FastAPI,
    *,
    token: str | None = TOKEN,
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
    with TestClient(application) as client:
        return client.post("/mcp", headers=headers, content=body)


def test_oversized_initialize_request_id_and_auth_order() -> None:
    anon_application, anon_sink, anon_outbound = _app()
    anon_response = _post_oversized_initialize(anon_application, token=None)
    assert anon_response.status_code == 401
    assert "WWW-Authenticate" in anon_response.headers
    assert anon_outbound == []
    assert all(event.tool_name == "auth" for event in anon_sink.events)

    application, sink, outbound = _app()
    response = _post_oversized_initialize(application)
    assert_payload_too_large(response, docs_base_url=DOCS, expected_request_id=None)
    assert outbound == []
    assert sink.events == []


def test_chunked_body_without_content_length_over_cap_is_rejected() -> None:
    application, sink, outbound = _app()
    request_id = str(uuid4())
    body = padded_json_body(_search_call_payload(), pad_to=LIMIT + 1)
    headers = mcp_headers(
        token=TOKEN,
        protocol_header=MCP_PROTOCOL_VERSION_HEADER,
        protocol_version=PROTOCOL_VERSION_LATEST,
        request_id=request_id,
    )
    response = asyncio.run(
        chunked_mcp_post(application, body, headers=headers)
    )
    assert_payload_too_large(
        response,
        docs_base_url=DOCS,
        expected_request_id=request_id,
    )
    assert outbound == []
    assert sink.events == []
