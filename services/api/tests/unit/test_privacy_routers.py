"""Direct unit tests for privacy router handlers (deps injected)."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from apierror_py import INSUFFICIENT_PERMISSIONS, NOT_FOUND
from authclient.permissions import (
    LEGAL_HOLD_MANAGE,
    OPERATOR_METADATA_READ,
    READ_ONLY,
)

from app.auth.client import ValidateResult
from app.errors import ApiError
from app.pagination import CursorPage, ListQuery, PaginationMeta
from app.routers import capture_policies as capture_router
from app.routers import legal_holds as holds_router
from app.schemas.capture_policies import (
    CapturePolicyCreate,
    CapturePolicyPatch,
    CapturePolicyResponse,
)
from app.schemas.legal_holds import LegalHoldCreate, LegalHoldResponse
from tests.unit.org_user_test_support import (
    ManagedClientOpts,
    bearer_headers,
    managed_org_client,
)

_TS = datetime(2026, 9, 16, 12, 0, 0, tzinfo=UTC)

_LEGACY_LIST_ENDPOINTS = (
    ("/legal-holds", LEGAL_HOLD_MANAGE, "app.services.legal_holds.list_active_holds"),
    (
        "/capture-policies",
        OPERATOR_METADATA_READ,
        "app.services.capture_policies.list_policies",
    ),
)
_PAGINATED_LIST_ENDPOINTS = (
    (
        "/legal-holds/paginated",
        LEGAL_HOLD_MANAGE,
        "app.services.legal_holds.list_active_holds_paginated",
    ),
    (
        "/capture-policies/paginated",
        OPERATOR_METADATA_READ,
        "app.services.capture_policies.list_policies_paginated",
    ),
)
_ALL_LIST_ENDPOINTS = _LEGACY_LIST_ENDPOINTS + _PAGINATED_LIST_ENDPOINTS


def _token(org_id, *, user_id=None, permissions: int = 0) -> ValidateResult:
    return ValidateResult(org_id=org_id, permissions=permissions, user_id=user_id)


def _client_result(org_id: UUID, permissions: int) -> ValidateResult:
    return ValidateResult(
        org_id=org_id,
        permissions=permissions,
        user_id=str(uuid4()),
    )


def _hold_resp(org: UUID, *, user: UUID, cleared: bool = False) -> LegalHoldResponse:
    return LegalHoldResponse(
        id=uuid4(),
        org_id=org,
        scope="org",
        reason="x",
        set_by=user,
        cleared_by=user if cleared else None,
        created_at=_TS,
        cleared_at=_TS if cleared else None,
    )


def _policy_resp(org: UUID) -> CapturePolicyResponse:
    return CapturePolicyResponse(
        id=uuid4(),
        org_id=org,
        agent_id=None,
        mode="metadata_only",
        priority=1,
        created_at=_TS,
        updated_at=_TS,
    )


def _hold_page(org: UUID) -> CursorPage[LegalHoldResponse]:
    return CursorPage(
        data=[_hold_resp(org, user=uuid4())],
        pagination=PaginationMeta(has_more=False),
    )


def _policy_page(org: UUID) -> CursorPage[CapturePolicyResponse]:
    return CursorPage(
        data=[_policy_resp(org)],
        pagination=PaginationMeta(has_more=False),
    )


def _empty_page() -> CursorPage:
    return CursorPage(data=[], pagination=PaginationMeta(has_more=False))


@pytest.mark.asyncio
async def test_list_holds_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    org = uuid4()
    session = AsyncMock()
    expected = [_hold_resp(org, user=uuid4())]
    mock = AsyncMock(return_value=expected)
    monkeypatch.setattr(holds_router.hold_service, "list_active_holds", mock)
    out = await holds_router.list_holds(
        org, _token(org, permissions=LEGAL_HOLD_MANAGE), session
    )
    assert out == expected
    assert mock.await_args.args == (session, org)
    assert mock.await_args.kwargs == {}


@pytest.mark.asyncio
async def test_list_holds_paginated_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    org = uuid4()
    session = AsyncMock()
    expected = _hold_page(org)
    mock = AsyncMock(return_value=expected)
    monkeypatch.setattr(
        holds_router.hold_service, "list_active_holds_paginated", mock
    )
    query = ListQuery(cursor="opaque-cursor", limit=25)
    out = await holds_router.list_holds_paginated(
        org, _token(org, permissions=LEGAL_HOLD_MANAGE), session, query
    )
    assert out == expected
    assert mock.await_args.args == (session, org)
    assert mock.await_args.kwargs == {"cursor": "opaque-cursor", "limit": 25}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("call",),
    [
        ("set",),
        ("clear",),
    ],
)
async def test_hold_mutations_require_user_id(call: str) -> None:
    org = uuid4()
    token = _token(org, user_id=None)
    session = AsyncMock()
    if call == "set":
        pending = holds_router.set_hold(org, LegalHoldCreate(reason="x"), token, session)
    else:
        pending = holds_router.clear_hold(org, uuid4(), token, session)
    with pytest.raises(ApiError) as ei:
        await pending
    assert ei.value.code == INSUFFICIENT_PERMISSIONS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("call", "cleared"),
    [
        ("set", False),
        ("clear", True),
    ],
)
async def test_hold_mutations_ok(
    monkeypatch: pytest.MonkeyPatch, call: str, cleared: bool
) -> None:
    org = uuid4()
    user = uuid4()
    resp = _hold_resp(org, user=user, cleared=cleared)
    mock = AsyncMock(return_value=resp)
    attr = "set_hold" if call == "set" else "clear_hold"
    monkeypatch.setattr(holds_router.hold_service, attr, mock)
    token = _token(org, user_id=str(user))
    if call == "set":
        out = await holds_router.set_hold(org, LegalHoldCreate(reason="x"), token, AsyncMock())
        assert out.id == resp.id
    else:
        out = await holds_router.clear_hold(org, resp.id, token, AsyncMock())
        assert out.cleared_at is not None
    mock.assert_awaited()


@pytest.mark.asyncio
async def test_capture_list_policies(monkeypatch: pytest.MonkeyPatch) -> None:
    org = uuid4()
    session = AsyncMock()
    ctx = capture_router._Ctx(org_id=org, session=session)
    expected = [_policy_resp(org)]
    mock = AsyncMock(return_value=expected)
    monkeypatch.setattr(capture_router.capture_service, "list_policies", mock)
    out = await capture_router.list_capture_policies(ctx)
    assert out == expected
    assert mock.await_args.args == (session, org)
    assert mock.await_args.kwargs == {}


@pytest.mark.asyncio
async def test_capture_list_policies_paginated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org = uuid4()
    session = AsyncMock()
    ctx = capture_router._Ctx(org_id=org, session=session)
    expected = _policy_page(org)
    mock = AsyncMock(return_value=expected)
    monkeypatch.setattr(
        capture_router.capture_service, "list_policies_paginated", mock
    )
    query = ListQuery(cursor="opaque-cursor", limit=20)
    out = await capture_router.list_capture_policies_paginated(ctx, query)
    assert out == expected
    assert mock.await_args.args == (session, org)
    assert mock.await_args.kwargs == {"cursor": "opaque-cursor", "limit": 20}


@pytest.mark.asyncio
async def test_capture_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    org = uuid4()
    ctx = capture_router._Ctx(org_id=org, session=AsyncMock())
    monkeypatch.setattr(
        capture_router.capture_service, "resolve_mode", AsyncMock(return_value="full")
    )
    assert await capture_router.resolve_capture_mode(ctx, agent_id=None) == {"mode": "full"}


@pytest.mark.asyncio
async def test_capture_create_patch_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    org = uuid4()
    ctx = capture_router._Ctx(org_id=org, session=AsyncMock())
    pid = uuid4()
    row = CapturePolicyResponse(
        id=pid,
        org_id=org,
        agent_id=None,
        mode="redacted",
        priority=2,
        created_at=_TS,
        updated_at=_TS,
    )
    monkeypatch.setattr(
        capture_router.capture_service, "create_policy", AsyncMock(return_value=row)
    )
    monkeypatch.setattr(
        capture_router.capture_service, "patch_policy", AsyncMock(return_value=row)
    )
    monkeypatch.setattr(capture_router.capture_service, "delete_policy", AsyncMock())
    assert (
        await capture_router.create_capture_policy(CapturePolicyCreate(mode="redacted"), ctx)
    ).id == pid
    assert (
        await capture_router.patch_capture_policy(pid, CapturePolicyPatch(priority=3), ctx)
    ).id == pid
    await capture_router.delete_capture_policy(pid, ctx)


def test_make_ctx_asserts_org() -> None:
    org = uuid4()
    session = MagicMock()
    ctx = capture_router._make_ctx(org, org, session)
    assert ctx.org_id == org
    other = uuid4()
    with pytest.raises(ApiError):
        capture_router._make_ctx(org, other, session)


@dataclass(frozen=True)
class _OrgRead:
    """One org-scoped GET: path suffix, optional stubbed capture service, gate state."""

    suffix: str
    operator_feature_enabled: bool = True
    service: str | None = None
    value: object = None


_CAPTURE_READ_SUFFIXES = (
    "/capture-policies",
    "/capture-policies/paginated",
    "/capture-policies/resolved",
)

_CAPTURE_READS = (
    pytest.param(
        _OrgRead("/capture-policies", service="list_policies", value=[]),
        id="list-policies",
    ),
    pytest.param(
        _OrgRead(
            "/capture-policies/paginated",
            service="list_policies_paginated",
            value=_empty_page(),
        ),
        id="list-policies-paginated",
    ),
    pytest.param(
        _OrgRead("/capture-policies/resolved", service="resolve_mode", value="full"),
        id="resolved-mode",
    ),
)


def _org_read_response(case: _OrgRead, permissions: int):
    org = uuid4()
    opts = ManagedClientOpts(org_id=org, result=_client_result(org, permissions))
    with ExitStack() as stack:
        client, _res, _pub = stack.enter_context(managed_org_client(opts))
        if case.service is not None:
            stack.enter_context(
                patch(
                    f"app.services.capture_policies.{case.service}",
                    new=AsyncMock(return_value=case.value),
                )
            )
        client.app.state.settings.operator_feature_enabled = case.operator_feature_enabled
        return client.get(f"/v1/organizations/{org}{case.suffix}", headers=bearer_headers())


def _assert_org_read_allowed(case: _OrgRead) -> None:
    assert _org_read_response(case, OPERATOR_METADATA_READ).status_code == 200


def _assert_org_read_denied(case: _OrgRead) -> None:
    resp = _org_read_response(case, READ_ONLY)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == INSUFFICIENT_PERMISSIONS


@pytest.mark.parametrize(
    "suffix",
    ("/legal-holds", "/legal-holds/paginated", *_CAPTURE_READ_SUFFIXES),
)
def test_org_read_routes_deny_viewer_bitmap(suffix: str) -> None:
    _assert_org_read_denied(_OrgRead(suffix))


@pytest.mark.parametrize(("suffix", "permissions", "target"), _LEGACY_LIST_ENDPOINTS)
def test_legacy_privacy_list_endpoints_return_arrays(
    suffix: str, permissions: int, target: str
) -> None:
    org = uuid4()
    item = _hold_resp(org, user=uuid4()) if suffix == "/legal-holds" else _policy_resp(org)
    mock = AsyncMock(return_value=[item])
    with (
        managed_org_client(
            ManagedClientOpts(org_id=org, result=_client_result(org, permissions))
        ) as (client, _res, _pub),
        patch(target, new=mock),
    ):
        resp = client.get(
            f"/v1/organizations/{org}{suffix}", headers=bearer_headers()
        )
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) == 1
    assert body[0]["id"] == str(item.id)
    assert mock.await_args.args[1] == org
    assert mock.await_args.kwargs == {}


@pytest.mark.parametrize(
    ("suffix", "target"),
    (
        ("/legal-holds", "app.services.legal_holds.list_active_holds"),
        (
            "/legal-holds/paginated",
            "app.services.legal_holds.list_active_holds_paginated",
        ),
    ),
)
def test_list_holds_survives_disabled_operator_feature(suffix: str, target: str) -> None:
    org = uuid4()
    paginated = suffix.endswith("/paginated")
    value = _hold_page(org) if paginated else [_hold_resp(org, user=uuid4())]
    opts = ManagedClientOpts(
        org_id=org,
        result=_client_result(org, LEGAL_HOLD_MANAGE),
        operator_feature_enabled=False,
    )
    with (
        managed_org_client(opts) as (client, _res, _pub),
        patch(target, new=AsyncMock(return_value=value)),
    ):
        client.app.state.settings.operator_feature_enabled = False
        resp = client.get(
            f"/v1/organizations/{org}{suffix}", headers=bearer_headers()
        )
    assert resp.status_code == 200
    body = resp.json()
    if paginated:
        assert set(body) == {"data", "pagination"}
    else:
        assert isinstance(body, list)


@pytest.mark.parametrize("suffix", ("/legal-holds", "/legal-holds/paginated"))
def test_legal_holds_read_denies_missing_bit_with_operator_disabled(
    suffix: str,
) -> None:
    org = uuid4()
    opts = ManagedClientOpts(
        org_id=org,
        result=_client_result(org, READ_ONLY),
        operator_feature_enabled=False,
    )
    with managed_org_client(opts) as (client, _res, _pub):
        client.app.state.settings.operator_feature_enabled = False
        resp = client.get(
            f"/v1/organizations/{org}{suffix}", headers=bearer_headers()
        )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == INSUFFICIENT_PERMISSIONS


@pytest.mark.parametrize("case", _CAPTURE_READS)
def test_capture_policy_reads_with_operator_metadata_read(case: _OrgRead) -> None:
    _assert_org_read_allowed(case)


@pytest.mark.parametrize("case", _CAPTURE_READS)
def test_capture_policy_reads_survive_disabled_operator_feature(
    case: _OrgRead,
) -> None:
    """The operator feature gate covers the operator surface, not these org reads."""
    _assert_org_read_allowed(replace(case, operator_feature_enabled=False))


@pytest.mark.parametrize("suffix", _CAPTURE_READ_SUFFIXES)
def test_capture_policy_reads_still_deny_missing_bit_with_operator_disabled(
    suffix: str,
) -> None:
    _assert_org_read_denied(_OrgRead(suffix, operator_feature_enabled=False))


@pytest.mark.parametrize(("suffix", "permissions", "target"), _PAGINATED_LIST_ENDPOINTS)
def test_privacy_list_endpoints_forward_query_params(
    suffix: str, permissions: int, target: str
) -> None:
    org = uuid4()
    page = _hold_page(org) if suffix.startswith("/legal-holds") else _policy_page(org)
    mock = AsyncMock(return_value=page)
    with (
        managed_org_client(
            ManagedClientOpts(org_id=org, result=_client_result(org, permissions))
        ) as (client, _res, _pub),
        patch(target, new=mock),
    ):
        resp = client.get(
            f"/v1/organizations/{org}{suffix}",
            params={"limit": 25, "cursor": "next-page-cursor"},
            headers=bearer_headers(),
        )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"data", "pagination"}
    assert body["pagination"]["has_more"] is False
    assert mock.await_args.kwargs == {"cursor": "next-page-cursor", "limit": 25}


@pytest.mark.parametrize(("suffix", "permissions", "target"), _PAGINATED_LIST_ENDPOINTS)
@pytest.mark.parametrize("limit", (0, 101))
def test_privacy_list_endpoints_reject_out_of_range_limit(
    suffix: str, permissions: int, target: str, limit: int
) -> None:
    org = uuid4()
    mock = AsyncMock()
    with (
        managed_org_client(
            ManagedClientOpts(org_id=org, result=_client_result(org, permissions))
        ) as (client, _res, _pub),
        patch(target, new=mock),
    ):
        resp = client.get(
            f"/v1/organizations/{org}{suffix}",
            params={"limit": limit},
            headers=bearer_headers(),
        )
    # The API maps RequestValidationError to 400 VALIDATION_ERROR (not 422).
    assert resp.status_code == 400
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert any("limit" in fe.get("field", "") for fe in error.get("field_errors") or [])
    assert mock.await_count == 0


@pytest.mark.parametrize(
    "suffix,permissions",
    [
        (suffix, permissions)
        for suffix, permissions, _ in _PAGINATED_LIST_ENDPOINTS
    ],
)
def test_privacy_list_endpoints_expose_invalid_cursor(
    suffix: str, permissions: int
) -> None:
    org = uuid4()
    with managed_org_client(
        ManagedClientOpts(org_id=org, result=_client_result(org, permissions))
    ) as (client, _res, _pub):
        resp = client.get(
            f"/v1/organizations/{org}{suffix}",
            params={"cursor": "not-a-valid-cursor"},
            headers=bearer_headers(),
        )
    assert resp.status_code == 400
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["message"] == "Invalid cursor"


@pytest.mark.parametrize(("suffix", "permissions", "target"), _ALL_LIST_ENDPOINTS)
def test_privacy_list_endpoints_reject_foreign_org_path(
    suffix: str, permissions: int, target: str
) -> None:
    token_org = uuid4()
    path_org = uuid4()
    mock = AsyncMock()
    with (
        managed_org_client(
            ManagedClientOpts(
                org_id=token_org,
                result=_client_result(token_org, permissions),
            )
        ) as (client, _res, _pub),
        patch(target, new=mock),
    ):
        resp = client.get(
            f"/v1/organizations/{path_org}{suffix}", headers=bearer_headers()
        )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == NOT_FOUND
    assert mock.await_count == 0
