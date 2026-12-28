"""Audit sink selection and metadata-only emission."""

from __future__ import annotations

from uuid import UUID

import pytest
from mcp_gateway import ToolAuditEvent
from prometheus_client import REGISTRY

from app.audit import (
    ClickHouseOperatorAuditSink,
    LoggingOperatorAuditSink,
    build_operator_audit_sink,
    record_audit_outcome,
)

ORG = UUID("11111111-1111-1111-1111-111111111111")


def _event() -> ToolAuditEvent:
    return ToolAuditEvent(
        request_id="req-1",
        org_id=ORG,
        tool_name="session.get",
        decision="allow",
        success=True,
        latency_ms=4,
        tool_version="1.0.0",
        descriptor_hash="sha256:abc",
        scope="operator.read",
        scope_ok=True,
        principal_id="user-1",
        token_id="token-1",
        policy_source="policy_snapshot",
        policy_snapshot_id="snap-1",
        policy_snapshot_digest="a" * 64,
        policy_epoch=2,
    )


def test_build_selects_logging_sink_when_unset() -> None:
    assert isinstance(build_operator_audit_sink(""), LoggingOperatorAuditSink)


def test_build_selects_clickhouse_sink_when_set() -> None:
    sink = build_operator_audit_sink("http://default:ibexdev@127.0.0.1:8123")
    assert isinstance(sink, ClickHouseOperatorAuditSink)


@pytest.mark.asyncio
async def test_logging_sink_write_is_noop_safe() -> None:
    sink = LoggingOperatorAuditSink()
    await sink.write(_event())
    await sink.aclose()


@pytest.mark.asyncio
async def test_clickhouse_sink_posts_json_each_row() -> None:
    captured: dict[str, object] = {}

    class _Response:
        status_code = 200

    class _Client:
        async def post(
            self, url: str, *, params: object, json: object, auth: object = None
        ) -> _Response:
            captured["url"] = url
            captured["params"] = params
            captured["json"] = json
            return _Response()

        async def aclose(self) -> None:
            captured["closed"] = True

    sink = ClickHouseOperatorAuditSink("http://127.0.0.1:8123")
    sink._client = _Client()  # type: ignore[assignment]
    await sink.write(_event())
    await sink.aclose()

    assert captured["url"] == "http://127.0.0.1:8123"
    assert "mcp_tool_calls" in str(captured["params"])
    query = str(captured["params"])
    for column in (
        "tool_version",
        "descriptor_hash",
        "scope",
        "scope_ok",
        "decision",
        "principal_id",
        "token_id",
        "policy_source",
        "policy_snapshot_id",
        "policy_snapshot_digest",
        "policy_epoch",
    ):
        assert column in query
    row = captured["json"]
    assert isinstance(row, dict)
    assert row["tool_name"] == "session.get"
    assert row["tool_version"] == "1.0.0"
    assert row["descriptor_hash"] == "sha256:abc"
    assert row["scope"] == "operator.read"
    assert row["scope_ok"] is True
    assert row["decision"] == "allow"
    assert row["principal_id"] == "user-1"
    assert row["token_id"] == "token-1"
    assert row["policy_source"] == "policy_snapshot"
    assert row["policy_snapshot_id"] == "snap-1"
    assert row["policy_snapshot_digest"] == "a" * 64
    assert row["policy_epoch"] == 2
    for forbidden in (
        "content",
        "query",
        "arguments",
        "argument",
        "payload",
        "prompt",
        "result",
        "memory_content",
    ):
        assert forbidden not in row
    assert captured["closed"] is True


@pytest.mark.asyncio
async def test_clickhouse_sink_hides_transport_error_details() -> None:
    class _Client:
        async def post(self, url: str, *, params: object, json: object, auth: object = None):
            raise RuntimeError("connection to http://default:secret@clickhouse:8123 failed")

        async def aclose(self) -> None:
            return None

    sink = ClickHouseOperatorAuditSink("http://127.0.0.1:8123")
    sink._client = _Client()  # type: ignore[assignment]
    event = _event()
    with pytest.raises(RuntimeError) as excinfo:
        await sink.write(event)
    assert "secret" not in str(excinfo.value)


@pytest.mark.asyncio
async def test_clickhouse_sink_reports_status_without_body() -> None:
    class _Response:
        status_code = 500

    class _Client:
        async def post(
            self, url: str, *, params: object, json: object, auth: object = None
        ) -> _Response:
            return _Response()

        async def aclose(self) -> None:
            return None

    sink = ClickHouseOperatorAuditSink("http://127.0.0.1:8123")
    sink._client = _Client()  # type: ignore[assignment]
    event = _event()
    with pytest.raises(RuntimeError, match="status=500"):
        await sink.write(event)


def test_log_fields_include_caller_identity() -> None:
    from mcp_gateway import ToolAuditEvent

    event = ToolAuditEvent(
        request_id="req-2",
        org_id=ORG,
        tool_name="session.get",
        decision="allow",
        success=True,
        latency_ms=4,
        principal_id="user-1",
        token_id="token-1",
    )
    fields = event.as_log_fields()
    assert fields["principal_id"] == "user-1"
    assert fields["token_id"] == "token-1"


def test_clickhouse_credentials_are_moved_out_of_the_url() -> None:
    sink = ClickHouseOperatorAuditSink("http://default:secret@127.0.0.1:8123/db")
    assert "secret" not in sink._base_url
    assert sink._base_url == "http://127.0.0.1:8123/db"
    assert sink._auth is not None


def test_clickhouse_rejects_cleartext_credentials_off_localhost() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        ClickHouseOperatorAuditSink("http://default:secret@clickhouse.example.com:8123")


def _sample(name: str, labels: dict[str, str]) -> float:
    value = REGISTRY.get_sample_value(name, labels)
    return 0.0 if value is None else value


def test_record_audit_outcome_maps_known_outcomes_and_ignores_unknown() -> None:
    sink = "test-sink"
    labels = {"sink": sink}
    dropped_before = _sample("ibex_mcp_audit_dropped_total", {})
    emitted_before = _sample("ibex_mcp_audit_emitted_total", labels)
    errors_before = _sample("ibex_mcp_audit_sink_errors_total", labels)

    record_audit_outcome("dropped", sink)
    record_audit_outcome("emitted", sink)
    record_audit_outcome("emitted", sink)
    record_audit_outcome("sink_error", sink)
    record_audit_outcome("something_else", sink)

    assert _sample("ibex_mcp_audit_dropped_total", {}) == dropped_before + 1
    assert _sample("ibex_mcp_audit_emitted_total", labels) == emitted_before + 2
    assert _sample("ibex_mcp_audit_sink_errors_total", labels) == errors_before + 1
