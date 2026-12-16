"""Trusted-loopback X-Forwarded-Proto scheme handling tests."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings
from app.main import ApiRuntimeOverrides, create_app
from app.middleware.forwarded_scheme import ForwardedSchemeMiddleware
from app.rate_limit import InMemoryRateLimiter, RateLimitLimits
from tests.unit.rate_limit_test_support import BASE_MINUTE

_LOGIN = "/v1/operator/session/login"
_LOGIN_SLASH = "/v1/operator/session/login/"


def _settings() -> Settings:
    return Settings(
        database_url=None,
        environment="development",
        operator_feature_enabled=True,
        jwt_hmac_secret="h" * 32,
        dashboard_csrf_secret="c" * 32,
    )


def _login_client(limiter: InMemoryRateLimiter | None = None, client=("127.0.0.1", 40000)):
    validator = StaticTokenValidator(
        {
            "ibex_pat_forwarded_scheme": ValidateResult(
                org_id=uuid4(),
                permissions=1,
                user_id="user-1",
            )
        }
    )
    runtime = (
        ApiRuntimeOverrides(rate_limiter=limiter) if limiter is not None else None
    )
    app = create_app(settings=_settings(), validator=validator, runtime=runtime)
    return TestClient(app, client=client)


def _redirect_location(*, header: str | None = None, peer=("127.0.0.1", 40000)) -> str:
    headers = {"X-Forwarded-Proto": header} if header is not None else {}
    with _login_client(client=peer) as client:
        response = client.post(_LOGIN_SLASH, headers=headers, follow_redirects=False)
    assert response.status_code == 307
    return response.headers["location"]


def test_loopback_forwarded_proto_https_redirects_to_https() -> None:
    location = _redirect_location(header="https")
    assert location.startswith("https://")
    assert location.endswith(_LOGIN)


def test_missing_or_untrusted_forwarded_proto_keeps_http_redirect() -> None:
    assert _redirect_location().startswith("http://")
    assert _redirect_location(
        header="https", peer=("198.51.100.20", 40000)
    ).startswith("http://")


@pytest.mark.parametrize("header", ["ftp", "https,http", "http https", "", " https ,http"])
def test_malformed_forwarded_proto_is_ignored(header: str) -> None:
    assert _redirect_location(header=header).startswith("http://")


def test_forwarded_proto_never_changes_login_peer_bucket() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(BASE_MINUTE),
    )
    with _login_client(limiter=limiter) as client:
        first = client.post(
            _LOGIN,
            json={"pat": "ibex_pat_forwarded_scheme"},
            headers={"X-Forwarded-For": "203.0.113.10", "X-Forwarded-Proto": "https"},
        )
        second = client.post(
            _LOGIN,
            json={"pat": "ibex_pat_forwarded_scheme"},
            headers={"X-Forwarded-For": "198.51.100.99", "X-Forwarded-Proto": "https"},
        )
    assert first.status_code == 200
    assert second.status_code == 429


class _CaptureApp:
    def __init__(self) -> None:
        self.scope: dict | None = None

    async def __call__(self, scope, receive, send) -> None:
        del receive, send
        self.scope = scope


async def _run_middleware(client, headers) -> dict:
    inner = _CaptureApp()
    middleware = ForwardedSchemeMiddleware(inner)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": headers,
        "client": client,
        "server": ("test", 80),
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_message):
        return None

    await middleware(scope, receive, send)
    assert inner.scope is not None
    return inner.scope


@pytest.mark.parametrize(
    ("client", "headers", "expected_scheme"),
    [
        (("127.0.0.1", 1234), [(b"x-forwarded-proto", b"https")], "https"),
        (("::1", 1234), [(b"x-forwarded-proto", b" HTTPS ")], "https"),
        (("::ffff:127.0.0.1", 1234), [(b"x-forwarded-proto", b"https")], "https"),
        (("198.51.100.1", 1234), [(b"x-forwarded-proto", b"https")], "http"),
        (("127.0.0.1", 1), [(b"x-forwarded-proto", b"ftp")], "http"),
        (
            ("127.0.0.1", 1),
            [(b"x-forwarded-proto", b"https"), (b"x-forwarded-proto", b"http")],
            "http",
        ),
    ],
)
async def test_forwarded_scheme_middleware_scope_contract(
    client: tuple[str, int],
    headers: list[tuple[bytes, bytes]],
    expected_scheme: str,
) -> None:
    scope = await _run_middleware(client, headers)
    assert scope["scheme"] == expected_scheme
    assert scope["client"] == client
