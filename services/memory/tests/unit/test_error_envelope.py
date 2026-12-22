"""Focused tests for the unified memory HTTP error envelope and request ids."""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from app import reqid
from app.auth.client import StaticTokenValidator
from app.config import Settings
from app.errors import http_exception_handler
from app.main import create_app
from app.reqid import HEADER, new_id, require_current, resolve_inbound
from tests.envelope_assertions import assert_error_envelope

_CANONICAL_LOWER_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)


class _ValidatePayload(BaseModel):
    count: int


class _MultiValidatePayload(BaseModel):
    count: int
    name: str


@pytest.fixture(autouse=True)
def _reset_request_id_context():
    token = reqid._request_id_var.set(None)
    try:
        yield
    finally:
        reqid._request_id_var.reset(token)


def _app() -> FastAPI:
    return create_app(
        settings=Settings(database_url=None),
        validator=StaticTokenValidator({}, available=True),
    )


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 80),
            "app": FastAPI(),
        }
    )


def _single_request_id(response) -> str:
    values = response.headers.get_list(HEADER)
    assert len(values) == 1, values
    return values[0]


def _assert_canonical_uuid4(value: str) -> None:
    assert isinstance(value, str)
    assert len(value) == 36
    assert _CANONICAL_LOWER_UUID_RE.fullmatch(value) is not None
    assert UUID(value).version == 4


def test_reqid_helpers_generate_uuid4_and_validate_inbound() -> None:
    generated = new_id()
    _assert_canonical_uuid4(generated)

    inbound = str(uuid4()).lower()
    assert resolve_inbound(inbound) == inbound
    assert resolve_inbound(f"  {inbound}  ") == inbound
    assert resolve_inbound(inbound.upper()) == inbound

    invalid = (
        None,
        "",
        "   ",
        "not-a-uuid",
        f"urn:uuid:{inbound}",
        f"{{{inbound}}}",
        inbound.replace("-", ""),
        f"urn:uuid:{'urn:uuid:' * 4}{inbound}",
        f"{inbound[:8]}\t{inbound[9:]}",
        f"{inbound[:8]}\x85{inbound[9:]}",
        f"\x85{inbound}\x85",
        f"\t{inbound}",
        f"{inbound}\n",
        f"\x00{inbound}",
        f"{inbound}\x7f",
    )
    for raw in invalid:
        replaced = resolve_inbound(raw)
        _assert_canonical_uuid4(replaced)
        assert replaced != raw


def test_require_current_generates_uuid4_outside_request_context() -> None:
    token = reqid._request_id_var.set(None)
    try:
        assert UUID(require_current()).version == 4
    finally:
        reqid._request_id_var.reset(token)


def test_request_id_middleware_echoes_valid_and_replaces_invalid() -> None:
    app = _http_app()
    inbound = str(uuid4()).lower()
    with TestClient(app) as client:
        generated = client.get("/health")
        assert generated.status_code == 200
        rid = _single_request_id(generated)
        _assert_canonical_uuid4(rid)

        echoed = client.get("/health", headers={HEADER: inbound})
        assert _single_request_id(echoed) == inbound

        normalized = client.get("/health", headers={HEADER: inbound.upper()})
        assert _single_request_id(normalized) == inbound

        for raw in ("garbage", "   "):
            replaced = client.get("/health", headers={HEADER: raw})
            rid = _single_request_id(replaced)
            _assert_canonical_uuid4(rid)
            assert rid != raw

        control = f"\x85{inbound}\x85"
        replaced = client.get("/health", headers={HEADER: control.encode("latin-1")})
        rid = _single_request_id(replaced)
        _assert_canonical_uuid4(rid)
        assert rid != control

        urn_inbound = f"urn:uuid:{inbound}"
        response = client.get("/__test/missing", headers={HEADER: urn_inbound})
        assert response.status_code == 404
        rid = _single_request_id(response)
        _assert_canonical_uuid4(rid)
        error = assert_error_envelope(response, "NOT_FOUND")
        assert error["request_id"] == rid
        assert rid != urn_inbound
        assert urn_inbound not in response.text


def test_validation_error_uses_stable_envelope_shape() -> None:
    app = _app()

    @app.post("/__test/validate")
    async def validate(payload: _ValidatePayload) -> dict[str, int]:
        return {"count": payload.count}

    inbound = str(uuid4())
    with TestClient(app) as client:
        response = client.post(
            "/__test/validate",
            headers={HEADER: inbound},
            json={"count": "not-an-int"},
        )

    assert response.status_code == 400
    error = assert_error_envelope(response, "VALIDATION_ERROR")
    assert error["message"] == "Request validation failed"
    assert error["detail"] == "One or more fields failed validation"
    assert error["request_id"] == inbound
    assert error["field_errors"] == [
        {
            "field": "count",
            "code": "int_parsing",
            "message": "Input should be a valid integer, unable to parse string as an integer",
        }
    ]
    assert _single_request_id(response) == inbound


def test_validation_error_preserves_multiple_field_errors() -> None:
    app = _app()

    @app.post("/__test/validate-many")
    async def validate_many(payload: _MultiValidatePayload) -> dict[str, object]:
        return {"count": payload.count, "name": payload.name}

    with TestClient(app) as client:
        response = client.post("/__test/validate-many", json={"count": "not-an-int"})

    assert response.status_code == 400
    error = assert_error_envelope(response, "VALIDATION_ERROR")
    assert error["field_errors"] == [
        {
            "field": "count",
            "code": "int_parsing",
            "message": "Input should be a valid integer, unable to parse string as an integer",
        },
        {"field": "name", "code": "missing", "message": "Field required"},
    ]


def _http_app() -> FastAPI:
    app = _app()

    @app.get("/__test/retry")
    async def retry() -> dict[str, bool]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "IDEMPOTENCY_IN_PROGRESS",
                "message": "Request with this idempotency key is in progress",
            },
            headers={"Retry-After": "7"},
        )

    @app.get("/__test/duplicate")
    async def duplicate() -> dict[str, bool]:
        existing_id = str(uuid4())
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DUPLICATE_CONTENT",
                "message": "A memory with identical content already exists",
                "existing_memory_id": existing_id,
            },
        )

    @app.get("/__test/conflicting")
    async def conflicting() -> dict[str, bool]:
        existing_id = str(uuid4())
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DUPLICATE_CONTENT",
                "message": "A memory with identical content already exists",
                "request_id": "spoofed-request-id",
                "timestamp": "spoofed-timestamp",
                "existing_memory_id": existing_id,
            },
            headers={"Retry-After": "9", "X-Request-ID": "spoofed"},
        )

    @app.get("/__test/missing")
    async def missing() -> dict[str, bool]:
        raise HTTPException(status_code=404, detail="Resource is not here")

    return app


def test_http_exception_dict_preserves_headers_and_extra_detail_keys() -> None:
    app = _http_app()
    inbound = str(uuid4())
    with TestClient(app) as client:
        retry = client.get("/__test/retry", headers={HEADER: inbound})
        duplicate = client.get("/__test/duplicate", headers={HEADER: inbound})

    assert retry.status_code == 409
    retry_body = retry.json()
    retry_error = assert_error_envelope(retry, "IDEMPOTENCY_IN_PROGRESS")
    assert retry_error["request_id"] == inbound
    assert retry_error["message"] == "Request with this idempotency key is in progress"
    assert retry.headers["Retry-After"] == "7"
    assert retry_body["detail"] == {
        "code": "IDEMPOTENCY_IN_PROGRESS",
        "message": "Request with this idempotency key is in progress",
    }
    assert _single_request_id(retry) == inbound

    assert duplicate.status_code == 409
    duplicate_body = duplicate.json()
    duplicate_error = assert_error_envelope(duplicate, "DUPLICATE_CONTENT")
    assert duplicate_error["message"] == "A memory with identical content already exists"
    assert UUID(duplicate_error["existing_memory_id"]).version == 4
    assert duplicate_body["detail"]["code"] == "DUPLICATE_CONTENT"
    assert (
        duplicate_body["detail"]["existing_memory_id"]
        == duplicate_error["existing_memory_id"]
    )
    assert _single_request_id(duplicate) == inbound


def test_http_exception_conflicting_detail_and_headers_are_authoritative() -> None:
    app = _http_app()
    inbound = str(uuid4())
    with TestClient(app) as client:
        response = client.get("/__test/conflicting", headers={HEADER: inbound})

    assert response.status_code == 409
    error = assert_error_envelope(response, "DUPLICATE_CONTENT")
    assert error["message"] == "A memory with identical content already exists"
    assert error["request_id"] == inbound
    assert error["timestamp"].endswith("Z")
    assert error["timestamp"] != "spoofed-timestamp"
    assert UUID(error["existing_memory_id"]).version == 4
    assert response.headers["Retry-After"] == "9"
    assert _single_request_id(response) == error["request_id"] == inbound
    body = response.json()
    assert set(body) == {"error", "detail"}
    detail = body["detail"]
    assert detail["code"] == "DUPLICATE_CONTENT"
    assert detail["message"] == "A memory with identical content already exists"
    assert detail["existing_memory_id"] == error["existing_memory_id"]
    assert "request_id" not in detail
    assert "timestamp" not in detail
    assert "spoofed-request-id" not in response.text
    assert "spoofed-timestamp" not in response.text


def test_http_exception_incomplete_mapping_falls_back_to_status_mapping() -> None:
    inbound = str(uuid4())
    token = reqid._request_id_var.set(inbound)
    try:
        code_only = http_exception_handler(
            _request(),
            StarletteHTTPException(status_code=400, detail={"code": "X"}),
        )
        message_only = http_exception_handler(
            _request(),
            StarletteHTTPException(status_code=403, detail={"message": "only"}),
        )
    finally:
        reqid._request_id_var.reset(token)

    assert code_only.status_code == 400
    code_error = json.loads(code_only.body)["error"]
    assert code_error["code"] == "VALIDATION_ERROR"
    assert code_error["message"] != "X"
    assert code_error["request_id"] == inbound
    assert code_only.headers.getlist("X-Request-ID") == [inbound]

    assert message_only.status_code == 403
    message_error = json.loads(message_only.body)["error"]
    assert message_error["code"] == "INSUFFICIENT_PERMISSIONS"
    assert message_error["message"] != "only"
    assert message_error["request_id"] == inbound
    assert message_only.headers.getlist("X-Request-ID") == [inbound]


def test_direct_http_exception_handler_replaces_spoofed_request_id_header() -> None:
    inbound = str(uuid4())
    token = reqid._request_id_var.set(inbound)
    try:
        response = http_exception_handler(
            _request(),
            StarletteHTTPException(
                status_code=409,
                detail="conflict",
                headers={"Retry-After": "3", "X-Request-ID": "spoofed"},
            ),
        )
    finally:
        reqid._request_id_var.reset(token)

    assert response.status_code == 409
    assert response.headers.getlist("X-Request-ID") == [inbound]
    assert response.headers["Retry-After"] == "3"
    assert "spoofed" not in response.body.decode()
    body = json.loads(response.body)
    assert body["error"]["request_id"] == inbound
    assert body["detail"] == {
        "code": "VALIDATION_ERROR",
        "message": "conflict",
    }


def test_http_exception_mapping_subclass_detail_is_mapped() -> None:
    inbound = str(uuid4())
    existing_id = str(uuid4())
    detail = OrderedDict(
        [
            ("code", "DUPLICATE_CONTENT"),
            ("message", "A memory with identical content already exists"),
            ("existing_memory_id", existing_id),
        ]
    )
    token = reqid._request_id_var.set(inbound)
    try:
        response = http_exception_handler(
            _request(),
            StarletteHTTPException(
                status_code=409,
                detail=detail,
                headers={"Retry-After": "5"},
            ),
        )
    finally:
        reqid._request_id_var.reset(token)

    body = json.loads(response.body)
    assert response.status_code == 409
    assert set(body) == {"error", "detail"}
    error = body["error"]
    assert error["code"] == "DUPLICATE_CONTENT"
    assert error["message"] == "A memory with identical content already exists"
    assert error["existing_memory_id"] == existing_id
    assert error["request_id"] == inbound
    assert error["timestamp"].endswith("Z")
    assert body["detail"] == {
        "code": "DUPLICATE_CONTENT",
        "message": "A memory with identical content already exists",
        "existing_memory_id": existing_id,
    }
    assert response.headers["Retry-After"] == "5"
    assert response.headers["X-Request-ID"] == inbound
    assert response.headers.getlist("X-Request-ID") == [inbound]


def test_http_exception_plain_string_maps_status_without_detail() -> None:
    app = _http_app()
    with TestClient(app) as client:
        missing = client.get("/__test/missing")
        method_not_allowed = client.post("/health")

    assert missing.status_code == 404
    missing_error = assert_error_envelope(missing, "NOT_FOUND")
    assert missing_error["message"] == "Resource is not here"
    assert "detail" not in missing.json()

    assert method_not_allowed.status_code == 405
    method_error = assert_error_envelope(method_not_allowed, "METHOD_NOT_ALLOWED")
    assert method_error["message"] == "Method Not Allowed"
    assert "detail" not in method_not_allowed.json()


@pytest.mark.parametrize(
    ("status_code", "expected_code"),
    [
        (401, "INVALID_TOKEN"),
        (403, "INSUFFICIENT_PERMISSIONS"),
        (404, "NOT_FOUND"),
        (405, "METHOD_NOT_ALLOWED"),
        (503, "SERVICE_DEGRADED"),
        (500, "INTERNAL_ERROR"),
        (418, "VALIDATION_ERROR"),
    ],
)
def test_http_exception_status_mapping_matches_api(
    status_code: int, expected_code: str
) -> None:
    inbound = str(uuid4())
    token = reqid._request_id_var.set(inbound)
    try:
        response = http_exception_handler(
            _request(),
            StarletteHTTPException(status_code=status_code, detail="plain failure"),
        )
    finally:
        reqid._request_id_var.reset(token)
    body = json.loads(response.body)
    assert response.status_code == status_code
    assert body["error"]["code"] == expected_code
    assert body["error"]["message"] == "plain failure"
    assert body["error"]["request_id"] == inbound
    assert response.headers["X-Request-ID"] == inbound
    assert response.headers.getlist("X-Request-ID") == [inbound]


def test_ready_body_is_unchanged_but_carries_request_id_header() -> None:
    with TestClient(_app()) as client:
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "service_not_ready",
            "message": "IBEX_MEMORY_DATABASE_URL not set",
            "dependency": "bootstrap",
        }
    }
    assert "request_id" not in response.json()["error"]
    assert "timestamp" not in response.json()["error"]
    rid = _single_request_id(response)
    assert UUID(rid).version == 4
