"""create_app wiring: the transport posture must reach the MCP server."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import CreateAppDeps, create_app
from tests.fixtures import (
    AppOptions,
    CapturingAuditSink,
    StaticRateLimiter,
    make_app,
    make_settings,
    static_validator,
    stub_executor,
)
from tests.policy_snapshot_support import public_keys_json


def _capture_wiring(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Patch build_mcp_server so a test can inspect the wiring create_app builds."""
    captured: dict[str, Any] = {}
    real_build = main.build_mcp_server

    def spy(wiring: Any, **kwargs: Any) -> Any:
        captured["wiring"] = wiring
        return real_build(wiring, **kwargs)

    monkeypatch.setattr(main, "build_mcp_server", spy)
    return captured


def test_staging_keeps_dns_rebinding_protection_on(monkeypatch: pytest.MonkeyPatch) -> None:
    # Staging requires Redis and the AuthService CA, so it is a protected
    # profile. Accepting the SDK's test hosts there turned DNS-rebinding
    # protection off in exactly the environment it exists to cover.
    captured = _capture_wiring(monkeypatch)
    client, _ = make_app(
        AppOptions(
            settings=make_settings(
                env="staging",
                redis_url="redis://redis:6379/0",
                auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
            )
        )
    )
    with client:
        assert client.get("/health").status_code == 200
    assert captured["wiring"].allow_test_hosts is False


def test_development_accepts_the_sdk_test_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture_wiring(monkeypatch)
    client, _ = make_app(AppOptions(settings=make_settings(env="development")))
    with client:
        assert client.get("/health").status_code == 200
    assert captured["wiring"].allow_test_hosts is True


def test_lifespan_prepares_the_policy_snapshot_channel(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"prepare": 0, "closed": 0}

    class _SpyFetcher:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            del args, kwargs

        def prepare(self) -> None:
            calls["prepare"] += 1

        async def issue(self, bearer: str, agent_id: str) -> Any:
            del bearer, agent_id
            raise AssertionError("no tool call expected")

        async def aclose(self) -> None:
            calls["closed"] += 1

    monkeypatch.setattr(main, "GRPCPolicySnapshotFetcher", _SpyFetcher)
    application = create_app(
        settings=make_settings(policy_public_keys=public_keys_json()),
        deps=CreateAppDeps(
            validator=static_validator(),
            rate_limiter=StaticRateLimiter(),
            audit_sink=CapturingAuditSink(),
            executor=stub_executor(),
        ),
    )
    with TestClient(application) as client:
        assert client.get("/health").status_code == 200
        assert calls["prepare"] == 1
    assert calls["closed"] == 1


def test_lifespan_closes_resources_when_snapshot_prepare_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"closed": 0}

    class _FailingFetcher:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            del args, kwargs

        def prepare(self) -> None:
            raise ValueError("bad policy CA")

        async def issue(self, bearer: str, agent_id: str) -> Any:
            del bearer, agent_id
            raise AssertionError("no tool call expected")

        async def aclose(self) -> None:
            calls["closed"] += 1

    monkeypatch.setattr(main, "GRPCPolicySnapshotFetcher", _FailingFetcher)
    sink = CapturingAuditSink()
    application = create_app(
        settings=make_settings(policy_public_keys=public_keys_json()),
        deps=CreateAppDeps(
            validator=static_validator(),
            rate_limiter=StaticRateLimiter(),
            audit_sink=sink,
            executor=stub_executor(),
        ),
    )
    with pytest.raises(ValueError, match="bad policy CA"), TestClient(application):
        pass
    assert calls["closed"] == 1
    assert sink.closed is True
