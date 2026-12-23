"""Executable contract: every non-public mounted route is behind a limiter guard."""

from __future__ import annotations

from pathlib import Path

from app.deps import require_token
from app.main import create_app
from app.middleware.login_rate_limit import LOGIN_PATH, LoginRateLimitMiddleware
from app.operator_session_auth import require_operator_session
from app.route_policy import ROUTE_POLICY, _dependency_calls, _mounted_routes

PUBLIC_ROUTES = frozenset(
    {
        ("GET", "/docs"),
        ("GET", "/docs/oauth2-redirect"),
        ("GET", "/openapi.json"),
        ("GET", "/health"),
        ("GET", "/ready"),
        ("GET", "/metrics"),
        ("GET", "/redoc"),
    }
)
# Login is guarded by the exact-path ASGI middleware; the three session routes
# derive a verified org and call enforce_management_rate_limit in their handlers.
SESSION_EXCEPTIONS = frozenset(
    {
        ("POST", "/v1/operator/session/login"),
        ("GET", "/v1/operator/session/me"),
        ("POST", "/v1/operator/session/refresh"),
        ("POST", "/v1/operator/session/logout"),
    }
)
_COMPOSE_RATE_LIMIT_ENV = (
    ("IBEX_API_RATE_LIMIT_LOGIN_PER_MINUTE", "30"),
    ("IBEX_API_RATE_LIMIT_MANAGEMENT_PER_MINUTE", "600"),
    ("IBEX_API_RATE_LIMIT_REDIS_TIMEOUT_MS", "250"),
)
_LAUNCH_CHECKS = (
    ("services/api/Dockerfile", "CMD ", ("uvicorn", "app.main:app")),
    (
        "infra/compose/v1-single-node/compose.yml",
        "command:",
        ("uvicorn", "app.main:app"),
    ),
    (
        "services/api/README.md",
        ".venv/bin/uvicorn",
        ("app.main:app", "--port 8010"),
    ),
)


def _limiter_guard_calls() -> set[object]:
    from app.routers.operator_events import require_operator_event_session
    from app.routers.platform import _require_operator_session

    return {
        require_token,
        require_operator_session,
        require_operator_event_session,
        _require_operator_session,
    }


def _route_method_keys(route: object) -> set[tuple[str, str]]:
    path = getattr(route, "path", None)
    if path is None:
        return set()
    methods = (getattr(route, "methods", None) or set()) - {"HEAD", "OPTIONS"}
    return {(str(method), str(path)) for method in methods}


def _route_is_guarded(route: object, guards: set[object]) -> bool:
    calls = _dependency_calls(getattr(route, "dependant", None))
    return any(call in guards for call in calls)


def _guarded_route_keys(
    app: object,
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    mounted: set[tuple[str, str]] = set()
    guarded: set[tuple[str, str]] = set()
    guards = _limiter_guard_calls()
    for route in _mounted_routes(app):
        keys = _route_method_keys(route)
        mounted.update(keys)
        if _route_is_guarded(route, guards):
            guarded.update(keys)
    return mounted, guarded


def test_public_exemptions_are_exact() -> None:
    mounted, _guarded = _guarded_route_keys(create_app())
    policy_public = {
        (str(row["method"]), str(row["path"]))
        for row in ROUTE_POLICY
        if row["auth_source"] == "public"
    }
    assert mounted >= PUBLIC_ROUTES
    assert policy_public == PUBLIC_ROUTES
    assert PUBLIC_ROUTES.isdisjoint(SESSION_EXCEPTIONS)
    assert SESSION_EXCEPTIONS <= mounted
    assert LOGIN_PATH == "/v1/operator/session/login"
    assert ("POST", "/v1/operator/session/login") in SESSION_EXCEPTIONS
    assert isinstance(LoginRateLimitMiddleware, type)


def test_non_public_routes_have_limiter_guards() -> None:
    mounted, guarded = _guarded_route_keys(create_app())
    expected = mounted - PUBLIC_ROUTES - SESSION_EXCEPTIONS
    assert expected <= guarded


def test_login_middleware_is_mounted_inside_outer_middleware_stack() -> None:
    app = create_app()
    names = [middleware.cls.__name__ for middleware in app.user_middleware]
    assert "LoginRateLimitMiddleware" in names
    expected_order = [
        "CORSMiddleware",
        "RequestIdMiddleware",
        "CSRFMiddleware",
        "HTTPMetricsMiddleware",
        "SecurityHeadersMiddleware",
        "LoginRateLimitMiddleware",
        "BodyLimitMiddleware",
    ]
    indexes = [names.index(name) for name in expected_order]
    assert indexes == sorted(indexes)


def _matching_launch_lines(
    path: str, prefix: str, contains: tuple[str, ...]
) -> list[str]:
    repo_root = Path(__file__).resolve().parents[4]
    text = (repo_root / path).read_text(encoding="utf-8")
    lines = (line.strip() for line in text.splitlines())
    return [
        line
        for line in lines
        if line.startswith(prefix) and all(needle in line for needle in contains)
    ]


def _assert_launch_disables_proxy_headers(
    path: str, prefix: str, contains: tuple[str, ...]
) -> None:
    lines = _matching_launch_lines(path, prefix, contains)
    assert lines, f"no launch command found in {path}"
    assert all("--no-proxy-headers" in line for line in lines), lines


def test_api_launch_commands_disable_uvicorn_proxy_headers() -> None:
    for path, prefix, contains in _LAUNCH_CHECKS:
        _assert_launch_disables_proxy_headers(path, prefix, contains)


def test_single_node_compose_passes_rate_limit_env_defaults() -> None:
    repo_root = Path(__file__).resolve().parents[4]
    compose = (
        repo_root / "infra/compose/v1-single-node/compose.yml"
    ).read_text(encoding="utf-8")
    for name, default in _COMPOSE_RATE_LIMIT_ENV:
        expected = f'{name}: "${{{name}:-{default}}}"'
        assert expected in compose
