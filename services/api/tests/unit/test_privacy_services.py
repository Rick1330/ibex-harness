"""Unit tests for legal hold + capture policy services."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from apierror_py import (
    CAPTURE_POLICY_CONFLICT,
    LEGAL_HOLD_SCOPE_CONFLICT,
    NOT_FOUND,
    SERVICE_DEGRADED,
    VALIDATION_ERROR,
    http_status_for_code,
)
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.errors import ApiError
from app.pagination import CursorPage, decode_cursor, encode_cursor
from app.schemas.capture_policies import CapturePolicyCreate, CapturePolicyPatch
from app.schemas.legal_holds import LegalHoldCreate
from app.services import capture_policies as capture_svc
from app.services import legal_holds as hold_svc

_TS = datetime(2026, 9, 16, 12, 0, 0, tzinfo=UTC)


def _raw_cursor(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


_RECURSION_CURSOR = _raw_cursor(b"[" * 20000 + b"0" + b"]" * 20000)


def _normalized_sql(session: AsyncMock) -> str:
    return " ".join(str(session.execute.await_args.args[0]).split())


def _integrity(constraint: str) -> IntegrityError:
    class _Orig(Exception):
        def __init__(self) -> None:
            self.constraint_name = constraint

    return IntegrityError("stmt", {}, _Orig())


def _dbapi_error(sqlstate: str) -> DBAPIError:
    class _Orig(Exception):
        def __init__(self) -> None:
            self.sqlstate = sqlstate

    return DBAPIError("stmt", {}, _Orig())


def _hold_row(*, org, hold_id=None, cleared=False, created_at=_TS):
    return {
        "id": hold_id or uuid4(),
        "org_id": org,
        "scope": "org",
        "reason": "investigation",
        "set_by": uuid4(),
        "cleared_by": uuid4() if cleared else None,
        "created_at": created_at,
        "cleared_at": created_at if cleared else None,
    }


@dataclass(frozen=True)
class _PolicySpec:
    org: UUID
    pid: UUID | None = None
    mode: str = "redacted"
    priority: int = 1
    created_at: datetime = _TS
    updated_at: datetime = _TS


def _policy_row(spec: _PolicySpec):
    return {
        "id": spec.pid or uuid4(),
        "org_id": spec.org,
        "agent_id": None,
        "mode": spec.mode,
        "priority": spec.priority,
        "created_at": spec.created_at,
        "updated_at": spec.updated_at,
    }


def _mappings_first(row):
    return MagicMock(
        mappings=MagicMock(return_value=MagicMock(first=MagicMock(return_value=row)))
    )


def _mappings_all(rows):
    return MagicMock(
        mappings=MagicMock(return_value=MagicMock(all=MagicMock(return_value=rows)))
    )


def _mock_session(rows) -> AsyncMock:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_mappings_all(rows))
    return session


def _two_hold_rows(org: UUID) -> list[dict[str, object]]:
    latest = _TS + timedelta(minutes=2)
    return [
        _hold_row(org=org, created_at=latest),
        _hold_row(org=org, created_at=latest - timedelta(minutes=1)),
    ]


def _two_policy_rows(org: UUID) -> list[dict[str, object]]:
    first = _TS
    second = _TS + timedelta(seconds=1)
    return [
        _policy_row(
            _PolicySpec(org=org, priority=1, created_at=first, updated_at=first)
        ),
        _policy_row(
            _PolicySpec(org=org, priority=2, created_at=second, updated_at=second)
        ),
    ]


def _hold_cursor_payload(cursor_id: UUID, created_at: datetime) -> dict[str, object]:
    return {"created_at": created_at.isoformat(), "id": str(cursor_id)}


def _policy_cursor_payload(cursor_id: UUID, created_at: datetime) -> dict[str, object]:
    return {
        "priority": 7,
        "created_at": created_at.isoformat(),
        "id": str(cursor_id),
    }


_LIST_ROWS_CASES = (
    pytest.param(hold_svc.list_active_holds_paginated, _two_hold_rows, id="holds"),
    pytest.param(capture_svc.list_policies_paginated, _two_policy_rows, id="policies"),
)


_HOLD_INVALID_CURSORS = (
    pytest.param("%%%", id="malformed-base64"),
    pytest.param(_raw_cursor(b"{not-json"), id="malformed-json"),
    pytest.param(_raw_cursor(b"[1,2]"), id="non-object-json"),
    pytest.param(encode_cursor({}), id="missing-fields"),
    pytest.param(encode_cursor({"created_at": _TS.isoformat()}), id="missing-id"),
    pytest.param(encode_cursor({"id": str(uuid4())}), id="missing-created-at"),
    pytest.param(
        encode_cursor({"created_at": "2026-01-01T00:00:00", "id": str(uuid4())}),
        id="naive-datetime",
    ),
    pytest.param(
        encode_cursor({"created_at": _TS.isoformat(), "id": "not-a-uuid"}),
        id="bad-uuid",
    ),
    pytest.param(
        encode_cursor({"created_at": 123, "id": str(uuid4())}),
        id="wrong-type-created-at",
    ),
    pytest.param(
        encode_cursor({"created_at": _TS.isoformat(), "id": 42}),
        id="wrong-type-id",
    ),
    pytest.param(
        encode_cursor(
            {
                "created_at": "0001-01-01T00:00:00+23:59",
                "id": str(uuid4()),
            }
        ),
        id="timestamp-offset-overflow",
    ),
    pytest.param(_RECURSION_CURSOR, id="deeply-nested-json"),
)

_CAPTURE_INVALID_CURSORS = (
    pytest.param("%%%", id="malformed-base64"),
    pytest.param(_raw_cursor(b"{not-json"), id="malformed-json"),
    pytest.param(_raw_cursor(b"[1,2]"), id="non-object-json"),
    pytest.param(encode_cursor({}), id="missing-fields"),
    pytest.param(
        encode_cursor({"created_at": _TS.isoformat(), "id": str(uuid4())}),
        id="missing-priority",
    ),
    pytest.param(
        encode_cursor({"priority": 1, "id": str(uuid4())}),
        id="missing-created-at",
    ),
    pytest.param(
        encode_cursor({"priority": 1, "created_at": _TS.isoformat()}),
        id="missing-id",
    ),
    pytest.param(
        encode_cursor(
            {
                "priority": 1,
                "created_at": "2026-01-01T00:00:00",
                "id": str(uuid4()),
            }
        ),
        id="naive-datetime",
    ),
    pytest.param(
        encode_cursor(
            {"priority": 1, "created_at": _TS.isoformat(), "id": "not-a-uuid"}
        ),
        id="bad-uuid",
    ),
    pytest.param(
        encode_cursor(
            {"priority": "1", "created_at": _TS.isoformat(), "id": str(uuid4())}
        ),
        id="wrong-type-priority-string",
    ),
    pytest.param(
        encode_cursor(
            {"priority": True, "created_at": _TS.isoformat(), "id": str(uuid4())}
        ),
        id="wrong-type-priority-bool",
    ),
    pytest.param(
        encode_cursor(
            {"priority": 1, "created_at": 123, "id": str(uuid4())}
        ),
        id="wrong-type-created-at",
    ),
    pytest.param(
        encode_cursor(
            {"priority": 1, "created_at": _TS.isoformat(), "id": 42}
        ),
        id="wrong-type-id",
    ),
    pytest.param(
        encode_cursor(
            {
                "priority": 2**31,
                "created_at": _TS.isoformat(),
                "id": str(uuid4()),
            }
        ),
        id="priority-above-int32",
    ),
    pytest.param(
        encode_cursor(
            {
                "priority": -(2**31) - 1,
                "created_at": _TS.isoformat(),
                "id": str(uuid4()),
            }
        ),
        id="priority-below-int32",
    ),
    pytest.param(
        encode_cursor(
            {
                "priority": 10**20,
                "created_at": _TS.isoformat(),
                "id": str(uuid4()),
            }
        ),
        id="priority-huge",
    ),
    pytest.param(
        encode_cursor(
            {
                "priority": 1,
                "created_at": "0001-01-01T00:00:00+23:59",
                "id": str(uuid4()),
            }
        ),
        id="timestamp-offset-overflow",
    ),
    pytest.param(_RECURSION_CURSOR, id="deeply-nested-json"),
)


@pytest.mark.asyncio
async def test_set_hold_conflict_when_active() -> None:
    session = AsyncMock()
    session.rollback = AsyncMock()
    org = uuid4()
    user = uuid4()
    body = LegalHoldCreate(reason="x")
    session.execute = AsyncMock(
        side_effect=[
            MagicMock(),  # bounded lock wait
            MagicMock(),  # retention-sweep advisory lock
            MagicMock(),  # per-org advisory lock
            _integrity("legal_holds_one_active_per_scope"),
        ]
    )
    with pytest.raises(ApiError) as ei:
        await hold_svc.set_hold(session, org, body, set_by=user)
    assert ei.value.code == LEGAL_HOLD_SCOPE_CONFLICT
    session.rollback.assert_awaited()


@pytest.mark.asyncio
async def test_set_hold_requires_user() -> None:
    session = AsyncMock()
    org = uuid4()
    body = LegalHoldCreate(reason="x")
    with pytest.raises(ApiError) as ei:
        await hold_svc.set_hold(session, org, body, set_by=None)  # type: ignore[arg-type]
    assert ei.value.code == VALIDATION_ERROR


@pytest.mark.asyncio
async def test_set_hold_happy() -> None:
    session = AsyncMock()
    org = uuid4()
    user = uuid4()
    row = _hold_row(org=org)
    session.execute = AsyncMock(
        side_effect=[
            MagicMock(),  # bounded lock wait
            MagicMock(),  # retention-sweep advisory lock
            MagicMock(),  # per-org advisory lock
            _mappings_first(row),
        ]
    )
    session.commit = AsyncMock()
    out = await hold_svc.set_hold(session, org, LegalHoldCreate(reason="investigation"), set_by=user)
    assert out.id == row["id"]
    assert out.reason == "investigation"
    session.commit.assert_awaited()
    # The wait bound is real static SQL and runs before either lock; then both
    # locks are real statements, not unused mock entries: the shared retention
    # key first, then the per-org key the purge path also takes.
    lock_timeout, sweep_lock, org_lock = session.execute.await_args_list[:3]
    assert str(lock_timeout.args[0]) == hold_svc.HOLD_LOCK_TIMEOUT_SQL
    assert "pg_advisory_xact_lock" in str(sweep_lock.args[0])
    assert sweep_lock.args[1] == {"key": hold_svc.RETENTION_SWEEP_LOCK_KEY}
    assert "pg_advisory_xact_lock" in str(org_lock.args[0])
    assert "org_id" in org_lock.args[1]


def test_retention_sweep_lock_key_matches_the_migration() -> None:
    """The Python constant and the SQL literal must not drift apart.

    Hold creation and the sweep only serialize if both sides hash the same
    string; a rename on either side would silently reopen the race.
    """
    migration = (
        Path(__file__).resolve().parents[4]
        / "infra"
        / "migrations"
        / "postgres"
        / "000084_retention_sweep_legal_hold.up.sql"
    )
    assert (
        f"hashtext('{hold_svc.RETENTION_SWEEP_LOCK_KEY}')"
        in migration.read_text(encoding="utf-8")
    )


@pytest.mark.asyncio
async def test_set_hold_insert_no_row() -> None:
    session = AsyncMock()
    org = uuid4()
    body = LegalHoldCreate(reason="x")
    user = uuid4()
    session.execute = AsyncMock(
        side_effect=[
            MagicMock(),  # bounded lock wait
            MagicMock(),  # retention-sweep advisory lock
            MagicMock(),  # per-org advisory lock
            _mappings_first(None),
        ]
    )
    with pytest.raises(ApiError) as ei:
        await hold_svc.set_hold(session, org, body, set_by=user)
    assert ei.value.code == VALIDATION_ERROR


@pytest.mark.asyncio
async def test_set_hold_other_integrity_reraises() -> None:
    session = AsyncMock()
    session.rollback = AsyncMock()
    org = uuid4()
    body = LegalHoldCreate(reason="x")
    user = uuid4()
    session.execute = AsyncMock(
        side_effect=[
            MagicMock(),  # bounded lock wait
            MagicMock(),  # retention-sweep advisory lock
            MagicMock(),  # per-org advisory lock
            _integrity("some_other_constraint"),
        ]
    )
    with pytest.raises(IntegrityError):
        await hold_svc.set_hold(session, org, body, set_by=user)


@pytest.mark.asyncio
async def test_set_hold_lock_timeout_maps_to_degraded() -> None:
    session = AsyncMock()
    session.rollback = AsyncMock()
    session.execute = AsyncMock(side_effect=_dbapi_error("55P03"))
    with pytest.raises(ApiError) as ei:
        await hold_svc.set_hold(session, uuid4(), LegalHoldCreate(reason="x"), set_by=uuid4())
    assert ei.value.code == SERVICE_DEGRADED
    assert http_status_for_code(ei.value.code) == 503
    session.rollback.assert_awaited()


@pytest.mark.asyncio
async def test_set_hold_other_db_error_reraises() -> None:
    session = AsyncMock()
    session.rollback = AsyncMock()
    session.execute = AsyncMock(side_effect=_dbapi_error("40001"))
    with pytest.raises(DBAPIError):
        await hold_svc.set_hold(session, uuid4(), LegalHoldCreate(reason="x"), set_by=uuid4())
    session.rollback.assert_awaited()


@pytest.mark.asyncio
async def test_list_active_holds() -> None:
    session = AsyncMock()
    org = uuid4()
    row = _hold_row(org=org)
    session.execute = AsyncMock(return_value=_mappings_all([row]))
    out = await hold_svc.list_active_holds(session, org)
    assert isinstance(out, list)
    assert len(out) == 1
    assert out[0].id == row["id"]
    sql = _normalized_sql(session)
    assert "WHERE org_id = :org_id AND cleared_at IS NULL" in sql
    assert "ORDER BY created_at DESC" in sql
    assert "LIMIT" not in sql
    assert session.execute.await_args.args[1] == {"org_id": str(org)}


@pytest.mark.asyncio
async def test_list_active_holds_prefetches_and_sets_next_cursor() -> None:
    session = AsyncMock()
    org = uuid4()
    rows = [
        _hold_row(org=org, created_at=_TS + timedelta(minutes=3)),
        _hold_row(org=org, created_at=_TS + timedelta(minutes=2)),
        _hold_row(org=org, created_at=_TS + timedelta(minutes=1)),
    ]
    session.execute = AsyncMock(return_value=_mappings_all(rows))
    out = await hold_svc.list_active_holds_paginated(session, org, limit=2)
    assert isinstance(out, CursorPage)
    assert [hold.id for hold in out.data] == [rows[0]["id"], rows[1]["id"]]
    assert out.pagination.has_more is True
    assert out.pagination.next_cursor is not None
    assert decode_cursor(out.pagination.next_cursor) == {
        "created_at": rows[1]["created_at"].isoformat(),
        "id": str(rows[1]["id"]),
    }
    params = session.execute.await_args.args[1]
    assert params["limit"] == 3
    sql = _normalized_sql(session)
    assert "WHERE org_id = CAST(:org_id AS uuid)" in sql
    assert "AND cleared_at IS NULL" in sql
    assert "CAST(:cursor_created_at AS timestamptz) IS NULL" in sql
    assert "created_at < CAST(:cursor_created_at AS timestamptz)" in sql
    assert "id < CAST(:cursor_id AS uuid)" in sql
    assert "ORDER BY created_at DESC, id DESC" in sql
    assert "LIMIT :limit" in sql


@pytest.mark.asyncio
@pytest.mark.parametrize(("service", "rows_factory"), _LIST_ROWS_CASES)
async def test_list_exact_limit_has_no_next_cursor(service, rows_factory) -> None:
    org = uuid4()
    session = _mock_session(rows_factory(org))
    out = await service(session, org, limit=2)
    assert len(out.data) == 2
    assert out.pagination.has_more is False
    assert out.pagination.next_cursor is None
    assert session.execute.await_args.args[1]["limit"] == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(("service", "rows_factory"), _LIST_ROWS_CASES)
async def test_list_next_cursor_round_trips_to_bind_params(
    service, rows_factory
) -> None:
    org = uuid4()
    rows = rows_factory(org)
    session = _mock_session(rows)
    first = await service(session, org, limit=1)
    assert first.pagination.next_cursor is not None
    session = _mock_session([])
    await service(session, org, cursor=first.pagination.next_cursor, limit=5)
    params = session.execute.await_args.args[1]
    assert params["cursor_created_at"] == rows[0]["created_at"]
    assert isinstance(params["cursor_created_at"], datetime)
    assert params["cursor_id"] == str(rows[0]["id"])
    assert params.get("cursor_priority") == rows[0].get("priority")
    assert params["limit"] == 6


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("service", "make_cursor", "expected_priority"),
    (
        pytest.param(
            hold_svc.list_active_holds_paginated,
            _hold_cursor_payload,
            None,
            id="holds",
        ),
        pytest.param(
            capture_svc.list_policies_paginated,
            _policy_cursor_payload,
            7,
            id="policies",
        ),
    ),
)
async def test_list_applies_decoded_cursor(
    service, make_cursor, expected_priority
) -> None:
    org = uuid4()
    created_at = datetime(2026, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))
    cursor_id = uuid4()
    cursor = encode_cursor(make_cursor(cursor_id, created_at))
    session = _mock_session([])
    out = await service(session, org, cursor=cursor, limit=5)
    assert out.data == []
    assert out.pagination.has_more is False
    assert out.pagination.next_cursor is None
    params = session.execute.await_args.args[1]
    assert params["org_id"] == str(org)
    assert params["cursor_created_at"] == datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    assert isinstance(params["cursor_created_at"], datetime)
    assert params["cursor_created_at"].utcoffset() == timedelta(0)
    assert params["cursor_id"] == str(cursor_id)
    assert params["limit"] == 6
    assert params.get("cursor_priority") == expected_priority


@pytest.mark.asyncio
@pytest.mark.parametrize("cursor", _HOLD_INVALID_CURSORS)
async def test_list_active_holds_rejects_invalid_cursor_before_query(
    cursor: str,
) -> None:
    session = AsyncMock()
    with pytest.raises(ApiError) as ei:
        await hold_svc.list_active_holds_paginated(session, uuid4(), cursor=cursor)
    assert ei.value.code == VALIDATION_ERROR
    assert ei.value.message == "Invalid cursor"
    assert session.execute.await_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind",),
    [
        ("clear_hold",),
        ("get_policy",),
        ("delete_policy",),
    ],
)
async def test_privacy_not_found(kind: str) -> None:
    session = AsyncMock()
    org, oid, actor = uuid4(), uuid4(), uuid4()
    if kind == "delete_policy":
        session.execute = AsyncMock(return_value=MagicMock(first=MagicMock(return_value=None)))
        call = capture_svc.delete_policy(session, org, oid)
    elif kind == "get_policy":
        session.execute = AsyncMock(return_value=_mappings_first(None))
        call = capture_svc.get_policy(session, org, oid)
    else:
        session.execute = AsyncMock(return_value=_mappings_first(None))
        call = hold_svc.clear_hold(session, org, oid, cleared_by=actor)
    with pytest.raises(ApiError) as ei:
        await call
    assert ei.value.code == NOT_FOUND


@pytest.mark.asyncio
async def test_clear_hold_happy() -> None:
    session = AsyncMock()
    org = uuid4()
    row = _hold_row(org=org, cleared=True)
    session.execute = AsyncMock(return_value=_mappings_first(row))
    session.commit = AsyncMock()
    out = await hold_svc.clear_hold(session, org, row["id"], cleared_by=uuid4())
    assert out.cleared_at is not None
    session.commit.assert_awaited()


def test_constraint_name_from_diag() -> None:
    class _Diag:
        constraint_name = "legal_holds_one_active_per_scope"

    class _Orig(Exception):
        diag = _Diag()

    exc = IntegrityError("stmt", {}, _Orig())
    assert hold_svc._is_scope_conflict(exc)


def test_constraint_name_fallback_str() -> None:
    exc = IntegrityError("stmt", {}, Exception("legal_holds_one_active_per_scope boom"))
    assert hold_svc._is_scope_conflict(exc)


@pytest.mark.asyncio
async def test_resolve_mode_default() -> None:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=MagicMock(first=MagicMock(return_value=None)))
    mode = await capture_svc.resolve_mode(session, uuid4())
    assert mode == "metadata_only"


@pytest.mark.asyncio
async def test_resolve_mode_with_agent() -> None:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=MagicMock(first=MagicMock(return_value=("full",))))
    mode = await capture_svc.resolve_mode(session, uuid4(), agent_id=uuid4())
    assert mode == "full"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "mode", "priority"),
    [
        ("list", "redacted", 1),
        ("create", "redacted", 10),
    ],
)
async def test_policy_list_and_create(kind: str, mode: str, priority: int) -> None:
    session = AsyncMock()
    org = uuid4()
    row = _policy_row(_PolicySpec(org=org, mode=mode, priority=priority))
    if kind == "list":
        session.execute = AsyncMock(return_value=_mappings_all([row]))
        out = await capture_svc.list_policies(session, org)
        assert isinstance(out, list)
        assert len(out) == 1
        assert out[0].mode == mode
        sql = _normalized_sql(session)
        assert "WHERE org_id = :org_id" in sql
        assert "ORDER BY priority ASC, created_at ASC" in sql
        assert "LIMIT" not in sql
        assert session.execute.await_args.args[1] == {"org_id": str(org)}
        return
    session.execute = AsyncMock(return_value=_mappings_first(row))
    session.commit = AsyncMock()
    created = await capture_svc.create_policy(
        session, org, CapturePolicyCreate(mode=mode, priority=priority)
    )
    assert created.id == row["id"]
    assert created.mode == mode


@pytest.mark.asyncio
async def test_list_policies_prefetches_and_sets_next_cursor() -> None:
    session = AsyncMock()
    org = uuid4()
    first_id, second_id, third_id = uuid4(), uuid4(), uuid4()
    t1 = _TS
    t2 = _TS + timedelta(seconds=1)
    rows = [
        _policy_row(
            _PolicySpec(org=org, pid=first_id, priority=1, created_at=t1, updated_at=t1)
        ),
        _policy_row(
            _PolicySpec(org=org, pid=second_id, priority=1, created_at=t2, updated_at=t2)
        ),
        _policy_row(
            _PolicySpec(org=org, pid=third_id, priority=2, created_at=t1, updated_at=t1)
        ),
    ]
    session.execute = AsyncMock(return_value=_mappings_all(rows))
    out = await capture_svc.list_policies_paginated(session, org, limit=2)
    assert isinstance(out, CursorPage)
    assert [policy.id for policy in out.data] == [first_id, second_id]
    assert out.pagination.has_more is True
    assert out.pagination.next_cursor is not None
    assert decode_cursor(out.pagination.next_cursor) == {
        "priority": 1,
        "created_at": t2.isoformat(),
        "id": str(second_id),
    }
    params = session.execute.await_args.args[1]
    assert params["org_id"] == str(org)
    assert params["limit"] == 3
    assert params["cursor_priority"] is None
    assert params["cursor_created_at"] is None
    assert params["cursor_id"] is None
    sql = _normalized_sql(session)
    assert "WHERE org_id = CAST(:org_id AS uuid)" in sql
    assert "CAST(:cursor_priority AS integer) IS NULL" in sql
    assert "priority > CAST(:cursor_priority AS integer)" in sql
    assert "created_at > CAST(:cursor_created_at AS timestamptz)" in sql
    assert "id > CAST(:cursor_id AS uuid)" in sql
    assert "ORDER BY priority ASC, created_at ASC, id ASC" in sql
    assert "LIMIT :limit" in sql


@pytest.mark.asyncio
@pytest.mark.parametrize("cursor", _CAPTURE_INVALID_CURSORS)
async def test_list_policies_rejects_invalid_cursor_before_query(
    cursor: str,
) -> None:
    session = AsyncMock()
    with pytest.raises(ApiError) as ei:
        await capture_svc.list_policies_paginated(session, uuid4(), cursor=cursor)
    assert ei.value.code == VALIDATION_ERROR
    assert ei.value.message == "Invalid cursor"
    assert session.execute.await_count == 0


@pytest.mark.asyncio
async def test_delete_policy_happy() -> None:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=MagicMock(first=MagicMock(return_value=(uuid4(),))))
    session.commit = AsyncMock()
    await capture_svc.delete_policy(session, uuid4(), uuid4())
    session.commit.assert_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("execute_side",),
    [
        (Exception("org_capture_policies_org_agent_unique violated"),),
        ("no_row",),
    ],
)
async def test_create_policy_conflict_paths(execute_side: object) -> None:
    session = AsyncMock()
    org = uuid4()
    body = CapturePolicyCreate(mode="none", priority=1)
    if execute_side == "no_row":
        session.execute = AsyncMock(return_value=_mappings_first(None))
    else:
        session.execute = AsyncMock(side_effect=execute_side)
    with pytest.raises(ApiError) as ei:
        await capture_svc.create_policy(session, org, body)
    assert ei.value.code == CAPTURE_POLICY_CONFLICT


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("updated_mode", "expect_ok"),
    [
        ("full", True),
        (None, False),
    ],
)
async def test_patch_policy_paths(updated_mode: str | None, expect_ok: bool) -> None:
    session = AsyncMock()
    org = uuid4()
    pid = uuid4()
    current = _policy_row(_PolicySpec(org=org, pid=pid, mode="none", priority=1))
    updated = None if updated_mode is None else {**current, "mode": updated_mode, "priority": 2}
    session.execute = AsyncMock(
        side_effect=[_mappings_first(current), _mappings_first(updated)]
    )
    body = CapturePolicyPatch(mode="full", priority=2) if expect_ok else CapturePolicyPatch(mode="full")
    if expect_ok:
        session.commit = AsyncMock()
        out = await capture_svc.patch_policy(session, org, pid, body)
        assert out.mode == "full"
        assert out.priority == 2
        return
    with pytest.raises(ApiError) as ei:
        await capture_svc.patch_policy(session, org, pid, body)
    assert ei.value.code == NOT_FOUND
