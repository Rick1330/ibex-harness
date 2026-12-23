"""FastMCP server with search_memory / write_memory / record_feedback tools."""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import ConfigDict, Field

from app.agent_verifier import AgentVerifier
from app.audit import AsyncAuditEmitter, ToolCallAuditEvent
from app.clients.memory import MemoryHttpClient
from app.errors import MCPServiceError, RateLimitedError
from app.principal import require_principal
from app.ratelimit import McpRateLimiter, NoopMcpLimiter
from app.tools import (
    Category,
    FeedbackKind,
    parse_feedback_args,
    parse_lineage_args,
    parse_search_args,
    parse_write_args,
)
from app.tools import (
    get_memory_lineage as run_get_memory_lineage,
)
from app.tools import (
    record_feedback as run_record_feedback,
)
from app.tools import (
    search_memory as run_search_memory,
)
from app.tools import (
    write_memory as run_write_memory,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class McpServerWiring:
    """Bundles tool dependencies so registration helpers stay arity-safe."""

    audit: AsyncAuditEmitter
    memory_client: MemoryHttpClient | None
    agent_verifier: AgentVerifier | None = None
    rate_limiter: McpRateLimiter | None = None
    max_request_body_size: int | None = None


@dataclass(frozen=True, slots=True)
class _ToolRequest:
    tool_name: str
    raw: dict[str, Any]
    runner: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True, slots=True)
class _ToolCall:
    audit: AsyncAuditEmitter
    rate_limiter: McpRateLimiter
    request: _ToolRequest


def build_mcp_server(
    wiring: McpServerWiring,
    *,
    allow_test_hosts: bool = True,
    allowed_hosts: tuple[str, ...] = (),
    allowed_origins: tuple[str, ...] = (),
) -> FastMCP:
    limiter = wiring.rate_limiter or NoopMcpLimiter()
    bound = McpServerWiring(
        audit=wiring.audit,
        memory_client=wiring.memory_client,
        agent_verifier=wiring.agent_verifier,
        rate_limiter=limiter,
    )
    body_limit_kwargs: dict[str, Any] = {}
    if wiring.max_request_body_size is not None:
        body_limit_kwargs["max_request_body_size"] = wiring.max_request_body_size
    mcp = FastMCP(
        "ibex-mcp-memory",
        instructions=(
            "IBEX memory MCP resource server (G6.M1 / 3.5.E.2–E.4 / 5.B.3). "
            "search_memory, write_memory, record_feedback, and get_memory_lineage "
            "call the memory service over HTTP. Auth is required. Streamable HTTP "
            "is stateless (no EventStore resumability)."
        ),
        # Stateless + JSON responses: no session EventStore / resumable SSE
        # (explicitly out of scope for 3.5.E.1 — document in milestone MDX).
        stateless_http=True,
        json_response=True,
        transport_security=_transport_security(
            allow_test_hosts=allow_test_hosts,
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
        ),
        **body_limit_kwargs,
    )
    _register_search_tool(mcp, bound)
    _register_write_tool(mcp, bound)
    _register_feedback_tool(mcp, bound)
    _register_lineage_tool(mcp, bound)
    _forbid_undeclared_tool_args(mcp)
    return mcp


def _register_search_tool(mcp: FastMCP, wiring: McpServerWiring) -> None:
    limiter = wiring.rate_limiter or NoopMcpLimiter()

    @mcp.tool(
        name="search_memory",
        description="Search org-scoped memories via the memory service HTTP API.",
    )
    async def search_memory(
        query: Annotated[str, Field(min_length=1, max_length=2000)],
        limit: Annotated[int, Field(default=5, ge=1, le=50)] = 5,
        agent_id: UUID | None = None,
    ) -> str:
        return await _invoke_tool(
            _ToolCall(
                audit=wiring.audit,
                rate_limiter=limiter,
                request=_ToolRequest(
                    tool_name="search_memory",
                    raw=_optional_agent({"query": query, "limit": limit}, agent_id),
                    runner=lambda raw: _run_verified_tool(
                        raw, wiring.memory_client, wiring.agent_verifier, _SEARCH_TOOL
                    ),
                ),
            )
        )


def _register_write_tool(mcp: FastMCP, wiring: McpServerWiring) -> None:
    limiter = wiring.rate_limiter or NoopMcpLimiter()

    @mcp.tool(
        name="write_memory",
        description=(
            "Write an explicit memory through the memory service pipeline "
            "(metadata.mcp_source=mcp_explicit)."
        ),
    )
    async def write_memory(
        content: Annotated[str, Field(min_length=1, max_length=8000)],
        category: Category = "factual",
        confidence: Annotated[float, Field(default=0.6, ge=0.0, le=1.0)] = 0.6,
        agent_id: UUID | None = None,
    ) -> str:
        return await _invoke_tool(
            _ToolCall(
                audit=wiring.audit,
                rate_limiter=limiter,
                request=_ToolRequest(
                    tool_name="write_memory",
                    raw=_optional_agent(
                        {
                            "content": content,
                            "category": category,
                            "confidence": confidence,
                        },
                        agent_id,
                    ),
                    runner=lambda raw: _run_verified_tool(
                        raw, wiring.memory_client, wiring.agent_verifier, _WRITE_TOOL
                    ),
                ),
            )
        )


def _register_feedback_tool(mcp: FastMCP, wiring: McpServerWiring) -> None:
    limiter = wiring.rate_limiter or NoopMcpLimiter()

    @mcp.tool(
        name="record_feedback",
        description=(
            "Record positive/negative/neutral usefulness feedback for a memory "
            "via POST /v1/memories/{id}/feedback."
        ),
    )
    async def record_feedback(
        memory_id: UUID,
        feedback: FeedbackKind,
        session_id: UUID | None = None,
        trace_id: UUID | None = None,
        notes: Annotated[str | None, Field(default=None, max_length=2000)] = None,
    ) -> str:
        raw: dict[str, Any] = {"memory_id": str(memory_id), "feedback": feedback}
        if session_id is not None:
            raw["session_id"] = str(session_id)
        if trace_id is not None:
            raw["trace_id"] = str(trace_id)
        if notes is not None:
            raw["notes"] = notes
        return await _invoke_tool(
            _ToolCall(
                audit=wiring.audit,
                rate_limiter=limiter,
                request=_ToolRequest(
                    tool_name="record_feedback",
                    raw=raw,
                    runner=lambda payload: _run_feedback(
                        payload, wiring.memory_client, wiring.agent_verifier
                    ),
                ),
            )
        )


def _register_lineage_tool(mcp: FastMCP, wiring: McpServerWiring) -> None:
    limiter = wiring.rate_limiter or NoopMcpLimiter()

    @mcp.tool(
        name="get_memory_lineage",
        description=(
            "Read the bounded supersession/contradiction/specialization lineage "
            "of one memory via GET /v1/memories/{id}/lineage."
        ),
    )
    async def get_memory_lineage(
        memory_id: UUID,
        max_depth: Annotated[int, Field(default=3, ge=1, le=5)] = 3,
    ) -> str:
        return await _invoke_tool(
            _ToolCall(
                audit=wiring.audit,
                rate_limiter=limiter,
                request=_ToolRequest(
                    tool_name="get_memory_lineage",
                    raw={"memory_id": str(memory_id), "max_depth": max_depth},
                    runner=lambda raw: run_get_memory_lineage(
                        require_principal(),
                        parse_lineage_args(raw),
                        wiring.memory_client,
                        wiring.agent_verifier,
                    ),
                ),
            )
        )


def _forbid_undeclared_tool_args(mcp: FastMCP) -> None:
    """Reject unknown tool arguments and advertise additionalProperties: false."""
    for tool in mcp._tool_manager._tools.values():
        model = tool.fn_metadata.arg_model
        type.__setattr__(
            model,
            "model_config",
            ConfigDict(arbitrary_types_allowed=True, extra="forbid"),
        )
        model.model_rebuild(force=True)
        schema = model.model_json_schema(by_alias=True)
        schema["additionalProperties"] = False
        tool.parameters = schema


def _transport_security(
    *,
    allow_test_hosts: bool,
    allowed_hosts: tuple[str, ...] = (),
    allowed_origins: tuple[str, ...] = (),
) -> TransportSecuritySettings:
    if allow_test_hosts:
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=False,
            allowed_hosts=["127.0.0.1:*", "localhost:*", "testserver", "testserver:*"],
            allowed_origins=[
                "http://127.0.0.1:*",
                "http://localhost:*",
                "http://testserver",
            ],
        )
    # P1-14: protection stays on outside development, and the allow-list comes
    # from IBEX_MCP_ALLOWED_HOSTS. An empty list therefore rejects every request
    # with 421: that is fail-closed, and a protected deployment without a
    # configured host is undeployable on purpose until an operator lists one.
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(allowed_hosts),
        allowed_origins=list(allowed_origins),
    )


def _optional_agent(payload: dict[str, Any], agent_id: UUID | None) -> dict[str, Any]:
    if agent_id is not None:
        return {**payload, "agent_id": str(agent_id)}
    return payload


@dataclass(frozen=True, slots=True)
class _VerifiedTool:
    parse: Callable[[dict[str, Any] | None], Any]
    run: Callable[..., Awaitable[dict[str, Any]]]


_SEARCH_TOOL = _VerifiedTool(parse_search_args, run_search_memory)
_WRITE_TOOL = _VerifiedTool(parse_write_args, run_write_memory)


async def _run_verified_tool(
    raw: dict[str, Any],
    client: MemoryHttpClient | None,
    agent_verifier: AgentVerifier | None,
    tool: _VerifiedTool,
) -> dict[str, Any]:
    return await tool.run(
        require_principal(), tool.parse(raw), client, agent_verifier
    )


async def _run_feedback(
    raw: dict[str, Any],
    client: MemoryHttpClient | None,
    agent_verifier: AgentVerifier | None,
) -> dict[str, Any]:
    return await run_record_feedback(
        require_principal(),
        parse_feedback_args(raw),
        client,
        agent_verifier,
    )


async def _invoke_tool(call: _ToolCall) -> str:
    started = time.perf_counter()
    request_id = str(uuid.uuid4())
    principal = require_principal()
    success = False
    error_code = ""
    tool_name = call.request.tool_name
    try:
        decision = await call.rate_limiter.check(principal.org_id)
        if not decision.allowed:
            raise RateLimitedError()
        result = await call.request.runner(call.request.raw)
        success = True
        return json.dumps(result, separators=(",", ":"), sort_keys=True)
    except MCPServiceError as exc:
        error_code = exc.code
        logger.info(
            "mcp tool failed tool_name=%s error_code=%s request_id=%s",
            tool_name,
            exc.code,
            request_id,
        )
        raise
    except Exception:
        error_code = "internal_error"
        logger.exception(
            "mcp tool internal_error tool_name=%s request_id=%s",
            tool_name,
            request_id,
        )
        raise
    finally:
        latency_ms = int((time.perf_counter() - started) * 1000)
        call.audit.emit(
            ToolCallAuditEvent(
                request_id=request_id,
                org_id=principal.org_id,
                agent_id=principal.agent_id,
                tool_name=tool_name,
                latency_ms=latency_ms,
                success=success,
                error_code=error_code,
            )
        )
