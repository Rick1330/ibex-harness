"""BearerAuthMiddleware and URL/prefix helper tests."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
from support import (
    auth_header,
    call_asgi,
    http_scope,
    response_headers,
    response_json,
    response_status,
)

from mcp_runtime import middleware as middleware_module
from mcp_runtime.middleware import (
    BearerAuthConfig,
    BearerAuthMiddleware,
    _as_auth_error,
    origin_from_resource,
    path_is_protected,
)


class _AuthFailed(Exception):
    def __init__(self, message: str = "invalid token", code: str = "invalid_token") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class _AuthUnavailable(Exception):
    def __init__(self, message: str = "auth down", code: str = "auth_unavailable") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class _Principal:
    subject: str


class _Validator:
    def __init__(self, result: object) -> None:
        self.result = result
        self.tokens: list[str] = []

    async def validate(self, access_token: str) -> _Principal:
        self.tokens.append(access_token)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result  # type: ignore[return-value]


def _config(**overrides: Any) -> BearerAuthConfig[Any]:
    values: dict[str, Any] = {
        "realm": "ibex-test",
        "resource_url": "https://mcp.example.com/mcp",
        "get_validator": lambda: _Validator(_Principal("alice")),
        "parse_token": lambda value: (value or "").removeprefix("Bearer ").strip(),
        "bind_principal": lambda _token, _principal: None,
        "clear_principal": lambda: None,
        "auth_failed_error": _AuthFailed,
        "auth_unavailable_error": _AuthUnavailable,
    }
    values.update(overrides)
    return BearerAuthConfig(**values)


async def test_non_http_and_unprotected_paths_pass_through() -> None:
    seen: list[str] = []
    validator_calls: list[bool] = []

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        seen.append(scope["path"])

    def get_validator() -> None:
        validator_calls.append(True)

    middleware = BearerAuthMiddleware(
        downstream,
        _config(get_validator=get_validator),
    )
    await call_asgi(middleware, http_scope("/mcp", scope_type="lifespan"))
    await call_asgi(middleware, http_scope("/health", method="GET", headers=auth_header("tok")))

    assert seen == ["/mcp", "/health"]
    assert validator_calls == []


@pytest.mark.parametrize(
    ("path", "protected"),
    [
        ("/mcp", True),
        ("/mcp/", True),
        ("/mcp/session", True),
        ("/mcpfoo", False),
        ("/health", False),
        ("/", False),
    ],
)
async def test_protected_prefix_boundaries(path: str, protected: bool) -> None:
    downstream_calls: list[str] = []
    validator_calls: list[bool] = []

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        downstream_calls.append(scope["path"])

    def get_validator() -> None:
        validator_calls.append(True)

    middleware = BearerAuthMiddleware(downstream, _config(get_validator=get_validator))
    messages = await call_asgi(middleware, http_scope(path, headers=auth_header("tok")))

    if protected:
        assert validator_calls == [True]
        assert downstream_calls == []
        assert response_status(messages) == 503
    else:
        assert validator_calls == []
        assert downstream_calls == [path]
        assert messages == []


async def test_custom_protected_prefixes_override_default() -> None:
    downstream_calls: list[str] = []
    validator_calls: list[bool] = []

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        downstream_calls.append(scope["path"])

    def get_validator() -> None:
        validator_calls.append(True)

    middleware = BearerAuthMiddleware(
        downstream,
        _config(protected_prefixes=("/custom",), get_validator=get_validator),
    )
    default_mcp = await call_asgi(middleware, http_scope("/mcp"))
    custom_child = await call_asgi(middleware, http_scope("/custom/child"))
    custom_lookalike = await call_asgi(middleware, http_scope("/customfoo"))

    assert default_mcp == []
    assert response_status(custom_child) == 503
    assert custom_lookalike == []
    assert downstream_calls == ["/mcp", "/customfoo"]
    assert validator_calls == [True]


def _assert_auth_failed_challenge(messages: list[Any], *, code: str, message: str) -> None:
    assert response_status(messages) == 401
    assert response_json(messages) == {"error": {"code": code, "message": message}}
    headers = response_headers(messages)
    assert headers["www-authenticate"] == (
        'Bearer realm="ibex-test", '
        'resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"'
    )


async def test_missing_validator_returns_503_auth_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    denied: list[tuple[str, int]] = []
    downstream_calls: list[str] = []
    ticks = iter([10.0, 10.125])
    monkeypatch.setattr(
        middleware_module,
        "time",
        SimpleNamespace(perf_counter=lambda: next(ticks)),
    )

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        downstream_calls.append(scope["path"])

    middleware = BearerAuthMiddleware(
        downstream,
        _config(
            get_validator=lambda: None,
            emit_deny=lambda code, latency_ms: denied.append((code, latency_ms)),
        ),
    )
    messages = await call_asgi(middleware, http_scope("/mcp", headers=auth_header("tok")))

    assert downstream_calls == []
    assert response_status(messages) == 503
    assert response_json(messages) == {
        "error": {"code": "auth_unavailable", "message": "authentication service unavailable"}
    }
    assert "www-authenticate" not in response_headers(messages)
    assert denied == [("auth_unavailable", 125)]


async def test_auth_failed_error_returns_401_with_challenge() -> None:
    denied: list[tuple[str, int]] = []
    downstream_calls: list[str] = []
    bind_calls: list[tuple[str, object]] = []
    clear_calls: list[bool] = []
    validator = _Validator(_AuthFailed("invalid bearer", code="invalid_token"))

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        downstream_calls.append(scope["path"])

    middleware = BearerAuthMiddleware(
        downstream,
        _config(
            get_validator=lambda: validator,
            bind_principal=lambda token, principal: bind_calls.append((token, principal)),
            clear_principal=lambda: clear_calls.append(True),
            emit_deny=lambda code, latency_ms: denied.append((code, latency_ms)),
        ),
    )
    messages = await call_asgi(middleware, http_scope("/mcp", headers=auth_header("bad")))

    assert downstream_calls == []
    assert validator.tokens == ["bad"]
    assert bind_calls == []
    assert clear_calls == []
    _assert_auth_failed_challenge(messages, code="invalid_token", message="invalid bearer")
    assert len(denied) == 1
    assert denied[0][0] == "invalid_token"
    assert denied[0][1] >= 0


async def test_parse_token_auth_failure_returns_401_without_validating() -> None:
    denied: list[tuple[str, int]] = []
    downstream_calls: list[str] = []
    bind_calls: list[tuple[str, object]] = []
    validator = _Validator(_Principal("alice"))

    def parse_token(_value: str | None) -> str:
        raise _AuthFailed("missing bearer token", code="invalid_request")

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        downstream_calls.append(scope["path"])

    middleware = BearerAuthMiddleware(
        downstream,
        _config(
            get_validator=lambda: validator,
            parse_token=parse_token,
            bind_principal=lambda token, principal: bind_calls.append((token, principal)),
            emit_deny=lambda code, latency_ms: denied.append((code, latency_ms)),
        ),
    )
    messages = await call_asgi(middleware, http_scope("/mcp"))

    assert downstream_calls == []
    assert validator.tokens == []
    assert bind_calls == []
    _assert_auth_failed_challenge(
        messages,
        code="invalid_request",
        message="missing bearer token",
    )
    assert len(denied) == 1
    assert denied[0][0] == "invalid_request"
    assert denied[0][1] >= 0


async def test_auth_unavailable_error_returns_503() -> None:
    denied: list[tuple[str, int]] = []
    validator = _Validator(_AuthUnavailable("validator down", code="auth_unavailable"))

    async def downstream(_scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        raise AssertionError("downstream must not run on auth failure")

    middleware = BearerAuthMiddleware(
        downstream,
        _config(
            get_validator=lambda: validator,
            emit_deny=lambda code, latency_ms: denied.append((code, latency_ms)),
        ),
    )
    messages = await call_asgi(middleware, http_scope("/mcp", headers=auth_header("tok")))

    assert response_status(messages) == 503
    assert response_json(messages) == {
        "error": {"code": "auth_unavailable", "message": "validator down"}
    }
    assert "www-authenticate" not in response_headers(messages)
    assert denied[0][0] == "auth_unavailable"
    assert denied[0][1] >= 0


async def test_success_binds_and_clears_principal_around_downstream() -> None:
    events: list[tuple[Any, ...]] = []
    bound: list[object] = []
    principal = _Principal("alice")
    validator = _Validator(principal)

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        events.append(("downstream", bound[-1] if bound else None))

    def bind(token: str, value: _Principal) -> None:
        bound.append(value)
        events.append(("bind", token, value))

    def clear() -> None:
        bound.append(None)
        events.append(("clear",))

    middleware = BearerAuthMiddleware(
        downstream,
        _config(
            get_validator=lambda: validator,
            bind_principal=bind,
            clear_principal=clear,
        ),
    )
    messages = await call_asgi(middleware, http_scope("/mcp", headers=auth_header("secret")))

    assert messages == []
    assert validator.tokens == ["secret"]
    assert events == [
        ("bind", "secret", principal),
        ("downstream", principal),
        ("clear",),
    ]


async def test_downstream_exception_clears_principal_and_propagates() -> None:
    events: list[tuple[Any, ...]] = []
    principal = _Principal("alice")

    async def downstream(_scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        events.append(("downstream",))
        raise RuntimeError("boom")

    middleware = BearerAuthMiddleware(
        downstream,
        _config(
            get_validator=lambda: _Validator(principal),
            bind_principal=lambda token, value: events.append(("bind", token, value)),
            clear_principal=lambda: events.append(("clear",)),
        ),
    )

    with pytest.raises(RuntimeError, match="boom"):
        await call_asgi(middleware, http_scope("/mcp", headers=auth_header("secret")))

    assert events == [("bind", "secret", principal), ("downstream",), ("clear",)]


def test_as_auth_error_uses_attributes_and_fallbacks() -> None:
    class _Coded(Exception):
        code = "custom_code"
        message = "custom message"

    class _CodeOnly(Exception):
        code = "only_code"

    class _MessageOnly(Exception):
        message = "only message"

    coded = _as_auth_error(_Coded("ignored"), status=401)
    assert (coded.status, coded.code, coded.message, coded.www_authenticate) == (
        401,
        "custom_code",
        "custom message",
        None,
    )
    plain = _as_auth_error(ValueError("plain failure"), status=503)
    assert (plain.status, plain.code, plain.message, plain.www_authenticate) == (
        503,
        "auth_failed",
        "plain failure",
        None,
    )
    code_only = _as_auth_error(_CodeOnly("fallback message"), status=401)
    assert (code_only.code, code_only.message) == ("only_code", "fallback message")
    message_only = _as_auth_error(_MessageOnly("ignored"), status=401)
    assert (message_only.code, message_only.message) == ("auth_failed", "only message")


@pytest.mark.parametrize(
    ("resource_url", "expected"),
    [
        ("https://mcp.example.com/mcp", "https://mcp.example.com"),
        ("https://mcp.example.com/mcp/", "https://mcp.example.com"),
        ("https://mcp.example.com/mcp/session", "https://mcp.example.com"),
        ("https://mcp.example.com:8443/other/path/", "https://mcp.example.com:8443"),
        ("https://mcp.example.com/", "https://mcp.example.com"),
        ("not-a-url", "not-a-url"),
        ("/mcp", "/mcp"),
    ],
)
def test_origin_from_resource_edge_cases(resource_url: str, expected: str) -> None:
    assert origin_from_resource(resource_url) == expected


@pytest.mark.parametrize(
    ("path", "prefixes", "expected"),
    [
        ("/mcp", ("/mcp",), True),
        ("/mcp/", ("/mcp",), True),
        ("/mcp/session/1", ("/mcp",), True),
        ("/mcpfoo", ("/mcp",), False),
        ("/mc", ("/mcp",), False),
        ("/health", ("/mcp",), False),
        ("/custom", ("/mcp", "/custom"), True),
        ("/custom/child", ("/mcp", "/custom"), True),
        ("/customfoo", ("/mcp", "/custom"), False),
        ("/anything", (), False),
    ],
)
def test_path_is_protected_boundaries(
    path: str,
    prefixes: tuple[str, ...],
    expected: bool,
) -> None:
    assert path_is_protected(path, prefixes) is expected
