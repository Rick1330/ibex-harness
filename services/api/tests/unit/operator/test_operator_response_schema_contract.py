"""OpenAPI schema contract for closed operator response models."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.pagination import PaginationMeta
from app.schemas.operator_evidence_deletions import (
    AuditChainSummary,
    ErasureJob,
    ErasureStatusCounts,
    OperatorEvidenceDeletions,
    TombstoneEventCounts,
    TombstoneSummary,
)
from app.schemas.operator_memories import OperatorMemoryDetail
from app.schemas.operator_session import (
    OperatorSessionLoginResponse,
    OperatorSessionMeResponse,
    OperatorSessionRefreshResponse,
)


def _default_key_paths(node: Any, path: str = "") -> list[str]:
    if isinstance(node, dict):
        own = [path or "/"] if "default" in node else []
        return own + [
            found
            for key, value in node.items()
            for found in _default_key_paths(value, f"{path}/{key}")
        ]
    if isinstance(node, list):
        return [
            found
            for index, value in enumerate(node)
            for found in _default_key_paths(value, f"{path}/{index}")
        ]
    return []


def _assert_all_fields_required_and_closed(schema: dict[str, Any]) -> None:
    assert schema["additionalProperties"] is False
    properties = schema["properties"]
    assert set(schema["required"]) == set(properties)
    assert _default_key_paths(schema) == []


@pytest.mark.parametrize(
    "model",
    [OperatorEvidenceDeletions, OperatorMemoryDetail],
    ids=["evidence_deletions", "memory_detail"],
)
def test_operator_response_schemas_require_all_fields_and_strip_defaults(
    model: type[Any],
) -> None:
    schema = model.model_json_schema()

    _assert_all_fields_required_and_closed(schema)
    defs = schema.get("$defs", {})
    assert defs
    for nested_name, nested_schema in defs.items():
        assert nested_schema["additionalProperties"] is False, nested_name
        assert set(nested_schema["required"]) == set(nested_schema["properties"]), nested_name
        assert _default_key_paths(nested_schema) == [], nested_name


def test_operator_runtime_defaults_still_apply() -> None:
    assert AuditChainSummary().continuity_ok is True
    assert TombstoneEventCounts().forgotten == 0
    assert ErasureJob(
        id="job-1",
        status="succeeded",
        created_at="2026-11-02T12:00:00Z",
    ).receipts == []
    summary = OperatorEvidenceDeletions(
        range="24h",
        window_start="2026-11-01T12:00:00Z",
        window_end="2026-11-02T12:00:00Z",
        observed_at="2026-11-02T12:00:00Z",
        tombstones=TombstoneSummary(events=TombstoneEventCounts()),
        erasures=ErasureStatusCounts(),
        audit=AuditChainSummary(),
    )
    assert summary.schema_version == "operator.evidence.deletions.v1"
    assert summary.jobs_truncated is False
    assert summary.jobs == []


@pytest.mark.parametrize(
    ("model", "required", "optional"),
    [
        (
            OperatorSessionLoginResponse,
            {"status", "provisional", "org_id", "csrf_token"},
            {"warning"},
        ),
        (
            OperatorSessionRefreshResponse,
            {"status", "provisional", "csrf_token"},
            {"org_id"},
        ),
        (
            OperatorSessionMeResponse,
            {"auth", "org_id", "provisional"},
            {"sub"},
        ),
    ],
    ids=["login", "refresh", "me"],
)
def test_closed_session_response_schemas_keep_optional_fields_optional(
    model: type[Any],
    required: set[str],
    optional: set[str],
) -> None:
    schema = model.model_json_schema()

    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == required
    assert set(schema["properties"]) == required | optional
    assert optional.isdisjoint(schema["required"])


def test_session_response_validation_accepts_omission_and_rejects_unknown() -> None:
    org_id = str(uuid4())
    login = OperatorSessionLoginResponse.model_validate(
        {
            "status": "ok",
            "provisional": True,
            "org_id": org_id,
            "csrf_token": "csrf",
        }
    )
    assert login.warning is None
    with pytest.raises(ValidationError):
        OperatorSessionLoginResponse.model_validate(
            {
                "status": "ok",
                "provisional": True,
                "org_id": org_id,
                "csrf_token": "csrf",
                "unexpected": True,
            }
        )

    refresh = OperatorSessionRefreshResponse.model_validate(
        {"status": "ok", "provisional": True, "csrf_token": "csrf"}
    )
    assert refresh.org_id is None
    with pytest.raises(ValidationError):
        OperatorSessionRefreshResponse.model_validate(
            {"status": "ok", "provisional": True, "csrf_token": "csrf", "unexpected": 1}
        )

    me = OperatorSessionMeResponse.model_validate(
        {"auth": "cookie", "org_id": org_id, "provisional": True}
    )
    assert me.sub is None
    with pytest.raises(ValidationError):
        OperatorSessionMeResponse.model_validate(
            {"auth": "cookie", "org_id": org_id, "provisional": True, "unexpected": "x"}
        )


def test_pagination_cursor_metadata_bounds_cursor_length() -> None:
    cursor = "a" * 2048
    meta = PaginationMeta(has_more=True, next_cursor=cursor, prev_cursor=cursor)
    assert meta.next_cursor == cursor
    assert meta.prev_cursor == cursor
    with pytest.raises(ValidationError):
        PaginationMeta(has_more=True, next_cursor="a" * 2049)
    with pytest.raises(ValidationError):
        PaginationMeta(has_more=True, prev_cursor="a" * 2049)
