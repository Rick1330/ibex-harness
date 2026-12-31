from __future__ import annotations

from types import SimpleNamespace

import pytest
from _enqueue_http_test_helpers import (
    _client,
    _ledger,
    _outbox,
    _patch_redis,
    _settings,
    reset_enqueue_state,
)
from pydantic import SecretStr
from starlette.testclient import TestClient

from app.enqueue_http import create_enqueue_app


@pytest.fixture(autouse=True)
def _reset_enqueue_state() -> None:
    reset_enqueue_state()


def _ready_response(
    settings: object | None = None,
    *,
    ledger: object | None = _ledger,
    outbox: object | None = _outbox,
):
    app = create_enqueue_app(
        settings if settings is not None else _settings(redis_url="redis://redis"),
        ledger=ledger,
        outbox=outbox,
    )
    return TestClient(app).get("/ready")


def test_health() -> None:
    assert _client().get("/health").status_code == 200


def test_ready_requires_enqueue_token_and_redis_url() -> None:
    assert _client().get("/ready").status_code == 503
    assert (
        TestClient(create_enqueue_app(_settings(token=None, redis_url="redis://redis")))
        .get("/ready")
        .status_code
        == 503
    )
    assert TestClient(create_enqueue_app(_settings(redis_url=""))).get("/ready").status_code == 503


def test_broker_url_falls_back_to_redis_url_when_resolved_missing() -> None:
    from app.enqueue_http import _broker_url

    settings = SimpleNamespace(redis_url="redis://fallback:6379/1")
    assert _broker_url(settings) == "redis://fallback:6379/1"
    assert (
        _broker_url(SimpleNamespace(resolved_broker_url="  ", redis_url="redis://x")) == "redis://x"
    )
    assert _broker_url(SimpleNamespace(resolved_broker_url=None, redis_url=None)) is None


def test_ready_uses_redis_url_fallback_when_resolved_broker_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_redis(monkeypatch)
    settings = SimpleNamespace(
        enqueue_api_token=SecretStr("sekrit"),
        enqueue_claim_key=SecretStr("claim-sekrit"),
        enqueue_host="127.0.0.1",
        enqueue_port=18007,
        redis_url="redis://fallback",
    )
    response = _ready_response(settings)
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_ready_returns_ready_after_redis_ping(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = _patch_redis(monkeypatch)
    response = _ready_response()
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "service": "worker"}
    assert redis.closed is True


@pytest.mark.parametrize(
    ("ledger_error", "outbox_error", "redis_error"),
    [
        pytest.param(OSError("connection refused"), None, None, id="database"),
        pytest.param(None, None, OSError("connection refused"), id="redis"),
        pytest.param(None, None, TimeoutError("slow"), id="redis-timeout"),
        pytest.param(None, RuntimeError("outbox unavailable"), None, id="outbox"),
    ],
)
def test_ready_returns_not_ready_when_dependency_fails(
    monkeypatch: pytest.MonkeyPatch,
    ledger_error: Exception | None,
    outbox_error: Exception | None,
    redis_error: Exception | None,
) -> None:
    _ledger.ping_error = ledger_error
    _outbox.ping_error = outbox_error
    _patch_redis(monkeypatch, redis_error)
    response = _ready_response()
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_ready_is_not_ready_without_database_ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_redis(monkeypatch)
    response = _ready_response(ledger=None)
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_ready_is_not_ready_without_outbox(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_redis(monkeypatch)
    response = _ready_response(outbox=None)
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


@pytest.mark.parametrize("claim_key", [None, "", "   ", "sekrit", "  sekrit  "])
def test_ready_not_ready_without_distinct_claim_key(
    monkeypatch: pytest.MonkeyPatch, claim_key: str | None
) -> None:
    _patch_redis(monkeypatch)
    settings = _settings(redis_url="redis://redis", claim_key=claim_key)
    response = _ready_response(settings)
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
