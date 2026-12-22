"""Unit tests for the worker integration dedicated-Redis guard and runner script."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import tests.integration.conftest as worker_conftest
from app.config import Settings

_REPO_ROOT = Path(__file__).resolve().parents[4]
_RUNNER_SCRIPT = _REPO_ROOT / "infra" / "scripts" / "worker-integration-test-ci.sh"
_BASH = shutil.which("bash") or "/bin/bash"

_CLEAN_ENV_KEYS = (
    "CI",
    "IBEX_WORKER_INTEGRATION_TESTS",
    "IBEX_TEST_REDIS_PORT",
    "REDIS_URL",
    "IBEX_EXTRACTION_REDIS_URL",
    "IBEX_WORKER_REDIS_URL",
    "REDIS_DB_QUEUE",
    "REDIS_DB_RESULTS",
    "IBEX_WORKER_BROKER_URL",
    "IBEX_WORKER_RESULT_BACKEND",
    "IBEX_WORKER_REDIS_DB_QUEUE",
    "IBEX_WORKER_REDIS_DB_RESULTS",
    "IBEX_ENV",
)


@pytest.fixture(autouse=True)
def _clear_redis_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _CLEAN_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "env": "development",
        "redis_url": "redis://127.0.0.1:6380/0",
        "redis_db_queue": 1,
        "redis_db_results": 3,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _run_runner_guard(extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/nonexistent"}
    env.update(extra_env or {})
    return subprocess.run(
        [_BASH, str(_RUNNER_SCRIPT), "--check-redis-env"],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_supported_dedicated_test_endpoint_is_accepted() -> None:
    settings = _settings()
    assert worker_conftest._dedicated_worker_redis_errors(settings) == []
    worker_conftest._assert_dedicated_worker_redis_endpoints(settings)


def test_fixed_6380_port_and_explicit_overrides_are_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IBEX_TEST_REDIS_PORT", "6380")
    settings = _settings(
        redis_url="redis://127.0.0.1:6380/0",
        broker_url="redis://127.0.0.1:6380/1",
        result_backend="redis://127.0.0.1:6380/3",
    )
    assert worker_conftest._dedicated_worker_redis_errors(settings) == []


@pytest.mark.parametrize("port", ["6379", "6381"])
def test_test_redis_port_override_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    port: str,
) -> None:
    monkeypatch.setenv("IBEX_TEST_REDIS_PORT", port)
    settings = _settings()
    errors = worker_conftest._dedicated_worker_redis_errors(settings)
    message = "; ".join(errors)
    assert errors
    assert "IBEX_TEST_REDIS_PORT" in message
    assert "fixed at 6380" in message
    assert "not supported" in message
    with pytest.raises(pytest.fail.Exception, match="fixed at 6380"):
        worker_conftest._assert_dedicated_worker_redis_endpoints(settings)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"redis_url": "redis://production.example:6380/0"}, "loopback"),
        ({"redis_url": "redis://127.0.0.1:6379/0"}, "port 6380"),
        ({"redis_url": "redis://127.0.0.1:6380/1"}, "DB 0"),
        ({"redis_url": "http://127.0.0.1:6380/0"}, "redis://"),
        ({"redis_url": "redis://127.0.0.1:6380/0?db=0"}, "query or fragment"),
        ({"redis_url": "redis://127.0.0.1:6380/0#frag"}, "query or fragment"),
        (
            {"redis_url": "redis://127.0.0.1:6380/0?password=secret"},
            "query or fragment",
        ),
        (
            {"redis_url": "redis://user:secret@127.0.0.1:6380/0"},
            "credentials",
        ),
        (
            {"broker_url": "redis://production.example:6380/1"},
            "IBEX_WORKER_BROKER_URL",
        ),
        (
            {"broker_url": "redis://127.0.0.1:6380/1?db=0"},
            "query or fragment",
        ),
        (
            {"broker_url": "redis://127.0.0.1:6380/1?password=secret"},
            "query or fragment",
        ),
        (
            {"broker_url": "redis://127.0.0.1:6380/1#frag"},
            "query or fragment",
        ),
        ({"broker_url": "redis://127.0.0.1:6380/2"}, "IBEX_WORKER_BROKER_URL"),
        (
            {"result_backend": "redis://production.example:6380/3"},
            "IBEX_WORKER_RESULT_BACKEND",
        ),
        ({"result_backend": "redis://127.0.0.1:6380/0"}, "IBEX_WORKER_RESULT_BACKEND"),
        (
            {"result_backend": "redis://127.0.0.1:6380/3?db=0"},
            "query or fragment",
        ),
        (
            {"result_backend": "redis://127.0.0.1:6380/3?password=secret"},
            "query or fragment",
        ),
        (
            {"result_backend": "redis://127.0.0.1:6380/3#frag"},
            "query or fragment",
        ),
        ({"redis_db_queue": 0}, "REDIS_DB_QUEUE"),
        ({"redis_db_results": 0}, "REDIS_DB_RESULTS"),
        (
            {"redis_db_queue": 1, "redis_db_results": 1},
            "distinct",
        ),
        (
            {
                "redis_db_queue": 1,
                "redis_db_results": 1,
                "result_backend": "redis://127.0.0.1:6380/1",
            },
            "distinct",
        ),
    ],
)
def test_invalid_redis_settings_are_rejected(
    overrides: dict[str, object],
    expected: str,
) -> None:
    settings = _settings(**overrides)
    errors = worker_conftest._dedicated_worker_redis_errors(settings)
    assert errors
    assert expected in "; ".join(errors)


def test_opt_in_does_not_bypass_endpoint_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_WORKER_INTEGRATION_TESTS", "1")
    monkeypatch.setenv("CI", "true")
    settings = _settings(redis_url="redis://127.0.0.1:6379/0")
    with pytest.raises(pytest.fail.Exception, match="port 6380"):
        worker_conftest._assert_dedicated_worker_redis_urls(settings)


def test_supported_settings_still_require_explicit_opt_in() -> None:
    settings = _settings()
    with pytest.raises(pytest.fail.Exception, match="IBEX_WORKER_INTEGRATION_TESTS"):
        worker_conftest._assert_dedicated_worker_redis_urls(settings)


@pytest.mark.parametrize(
    ("env_overrides", "expected"),
    [
        (
            {"IBEX_EXTRACTION_REDIS_URL": "redis://production.example:6380/0"},
            "loopback",
        ),
        (
            {"IBEX_EXTRACTION_REDIS_URL": "redis://127.0.0.1:6380/1"},
            "DB 0",
        ),
        ({"IBEX_WORKER_REDIS_URL": "redis://127.0.0.1:6379/0"}, "port 6380"),
        ({"IBEX_WORKER_REDIS_URL": "redis://production.example:6380/0"}, "loopback"),
        (
            {
                "REDIS_URL": "redis://127.0.0.1:6380/0",
                "IBEX_WORKER_REDIS_DB_QUEUE": "0",
            },
            "REDIS_DB_QUEUE",
        ),
        (
            {
                "REDIS_URL": "redis://127.0.0.1:6380/0",
                "IBEX_WORKER_REDIS_DB_RESULTS": "1",
            },
            "distinct",
        ),
    ],
)
def test_invalid_redis_alias_env_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    env_overrides: dict[str, str],
    expected: str,
) -> None:
    for key, value in env_overrides.items():
        monkeypatch.setenv(key, value)
    settings = Settings(_env_file=None)
    errors = worker_conftest._dedicated_worker_redis_errors(settings)
    assert errors
    assert expected in "; ".join(errors)


def test_supported_redis_alias_env_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_EXTRACTION_REDIS_URL", "redis://127.0.0.1:6380/0")
    monkeypatch.setenv("IBEX_WORKER_REDIS_DB_QUEUE", "1")
    monkeypatch.setenv("IBEX_WORKER_REDIS_DB_RESULTS", "3")
    settings = Settings(_env_file=None)
    assert settings.redis_url == "redis://127.0.0.1:6380/0"
    assert settings.redis_db_queue == 1
    assert settings.redis_db_results == 3
    assert worker_conftest._dedicated_worker_redis_errors(settings) == []
    worker_conftest._assert_dedicated_worker_redis_endpoints(settings)


def _assert_rejected_before_redis_client(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    expected_error: str,
) -> None:
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class _NoRedis:
        @classmethod
        def from_url(cls, *args: object, **kwargs: object) -> object:
            calls.append((args, kwargs))
            raise AssertionError("redis client creation must not be reached")

    monkeypatch.setattr(worker_conftest.redis_sync, "Redis", _NoRedis)
    with (
        pytest.raises(pytest.fail.Exception, match=expected_error),
        worker_conftest._flushed_worker_redis_dbs(settings),
    ):
        raise AssertionError("flush context must not be entered")
    assert calls == []


def test_invalid_redis_alias_env_rejected_before_redis_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IBEX_EXTRACTION_REDIS_URL", "redis://127.0.0.1:6379/0")
    settings = Settings(_env_file=None)
    _assert_rejected_before_redis_client(monkeypatch, settings, "port 6380")


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        (
            {"result_backend": "redis://127.0.0.1:6380/0"},
            "IBEX_WORKER_RESULT_BACKEND",
        ),
        (
            {"redis_url": "redis://127.0.0.1:6380/0?db=0"},
            "query or fragment",
        ),
        (
            {"broker_url": "redis://127.0.0.1:6380/1?password=secret"},
            "query or fragment",
        ),
        (
            {"result_backend": "redis://127.0.0.1:6380/3#frag"},
            "query or fragment",
        ),
    ],
)
def test_flush_rejection_happens_before_redis_client_creation(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, object],
    expected_error: str,
) -> None:
    settings = _settings(**overrides)
    _assert_rejected_before_redis_client(
        monkeypatch,
        settings,
        expected_error,
    )


def test_supported_flush_uses_broker_and_result_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IBEX_WORKER_INTEGRATION_TESTS", "1")
    seen_urls: list[str] = []
    clients: list[object] = []

    class _FakeClient:
        def __init__(self) -> None:
            self.flushes = 0
            self.closed = False

        def flushdb(self) -> None:
            self.flushes += 1

        def close(self) -> None:
            self.closed = True

    class _FakeRedis:
        @classmethod
        def from_url(cls, url: str) -> _FakeClient:
            seen_urls.append(url)
            client = _FakeClient()
            clients.append(client)
            return client

    monkeypatch.setattr(worker_conftest.redis_sync, "Redis", _FakeRedis)
    with worker_conftest._flushed_worker_redis_dbs(_settings()):
        pass

    assert seen_urls == [
        "redis://127.0.0.1:6380/1",
        "redis://127.0.0.1:6380/3",
    ]
    assert all(
        isinstance(client, _FakeClient) and client.flushes == 2 and client.closed
        for client in clients
    )


@pytest.mark.parametrize(
    ("extra_env", "needle"),
    [
        ({"REDIS_URL": "redis://127.0.0.1:6379/0"}, "REDIS_URL"),
        ({"REDIS_URL": "redis://production.example:6380/0"}, "REDIS_URL"),
        (
            {"IBEX_WORKER_BROKER_URL": "redis://127.0.0.1:6380/2"},
            "IBEX_WORKER_BROKER_URL",
        ),
        (
            {"IBEX_WORKER_BROKER_URL": "redis://production.example:6380/1"},
            "IBEX_WORKER_BROKER_URL",
        ),
        (
            {"IBEX_WORKER_RESULT_BACKEND": "redis://127.0.0.1:6380/0"},
            "IBEX_WORKER_RESULT_BACKEND",
        ),
        (
            {"IBEX_WORKER_RESULT_BACKEND": "redis://production.example:6380/3"},
            "IBEX_WORKER_RESULT_BACKEND",
        ),
        ({"REDIS_DB_QUEUE": "0"}, "REDIS_DB_QUEUE"),
        ({"REDIS_DB_RESULTS": "0"}, "REDIS_DB_RESULTS"),
        ({"REDIS_DB_QUEUE": "1", "REDIS_DB_RESULTS": "1"}, "distinct"),
        ({"REDIS_DB_QUEUE": "not-a-db"}, "REDIS_DB_QUEUE"),
        (
            {"IBEX_EXTRACTION_REDIS_URL": "redis://127.0.0.1:6379/0"},
            "IBEX_EXTRACTION_REDIS_URL",
        ),
        (
            {"IBEX_EXTRACTION_REDIS_URL": "redis://production.example:6380/0"},
            "IBEX_EXTRACTION_REDIS_URL",
        ),
        (
            {"IBEX_WORKER_REDIS_URL": "redis://127.0.0.1:6379/0"},
            "IBEX_WORKER_REDIS_URL",
        ),
        (
            {"IBEX_WORKER_REDIS_URL": "redis://production.example:6380/0"},
            "IBEX_WORKER_REDIS_URL",
        ),
        ({"IBEX_WORKER_REDIS_DB_QUEUE": "2"}, "IBEX_WORKER_REDIS_DB_QUEUE"),
        ({"IBEX_WORKER_REDIS_DB_RESULTS": "2"}, "IBEX_WORKER_REDIS_DB_RESULTS"),
        ({"IBEX_TEST_REDIS_PORT": "6379"}, "fixed at 6380"),
        ({"IBEX_TEST_REDIS_PORT": "6381"}, "fixed at 6380"),
        ({"IBEX_TEST_REDIS_PORT": ""}, "IBEX_TEST_REDIS_PORT"),
        ({"REDIS_URL": ""}, "REDIS_URL"),
        ({"IBEX_EXTRACTION_REDIS_URL": ""}, "IBEX_EXTRACTION_REDIS_URL"),
        ({"IBEX_WORKER_REDIS_URL": ""}, "IBEX_WORKER_REDIS_URL"),
        ({"IBEX_WORKER_BROKER_URL": ""}, "IBEX_WORKER_BROKER_URL"),
        ({"IBEX_WORKER_RESULT_BACKEND": ""}, "IBEX_WORKER_RESULT_BACKEND"),
        ({"REDIS_DB_QUEUE": ""}, "REDIS_DB_QUEUE"),
        ({"REDIS_DB_RESULTS": ""}, "REDIS_DB_RESULTS"),
        ({"IBEX_WORKER_REDIS_DB_QUEUE": ""}, "IBEX_WORKER_REDIS_DB_QUEUE"),
        ({"IBEX_WORKER_REDIS_DB_RESULTS": ""}, "IBEX_WORKER_REDIS_DB_RESULTS"),
        ({"REDIS_DB_QUEUE": "01"}, "REDIS_DB_QUEUE"),
        ({"REDIS_DB_QUEUE": "18446744073709551617"}, "REDIS_DB_QUEUE"),
        ({"REDIS_DB_RESULTS": "18446744073709551617"}, "REDIS_DB_RESULTS"),
        ({"REDIS_URL": "redis://127.0.0.1:6380/0?db=0"}, "REDIS_URL"),
        (
            {"IBEX_WORKER_BROKER_URL": "redis://127.0.0.1:6380/1?password=secret"},
            "IBEX_WORKER_BROKER_URL",
        ),
        (
            {"IBEX_WORKER_RESULT_BACKEND": "redis://127.0.0.1:6380/3#frag"},
            "IBEX_WORKER_RESULT_BACKEND",
        ),
    ],
)
def test_runner_rejects_invalid_redis_overrides_before_external_commands(
    extra_env: dict[str, str],
    needle: str,
) -> None:
    result = _run_runner_guard(extra_env)
    assert result.returncode != 0
    assert "worker integration Redis guard" in result.stderr
    assert needle in result.stderr


@pytest.mark.parametrize(
    "extra_env",
    [
        {},
        {
            "REDIS_URL": "redis://127.0.0.1:6380/0",
            "REDIS_DB_QUEUE": "1",
            "REDIS_DB_RESULTS": "3",
        },
        {
            "IBEX_TEST_REDIS_PORT": "6380",
            "REDIS_URL": "redis://127.0.0.1:6380/0",
            "REDIS_DB_QUEUE": "1",
            "REDIS_DB_RESULTS": "3",
            "IBEX_WORKER_BROKER_URL": "redis://127.0.0.1:6380/1",
            "IBEX_WORKER_RESULT_BACKEND": "redis://127.0.0.1:6380/3",
        },
        {
            "REDIS_URL": "redis://127.0.0.1:6380/0",
            "IBEX_EXTRACTION_REDIS_URL": "redis://127.0.0.1:6380/0",
            "IBEX_WORKER_REDIS_URL": "redis://127.0.0.1:6380/0",
            "REDIS_DB_QUEUE": "1",
            "REDIS_DB_RESULTS": "3",
            "IBEX_WORKER_REDIS_DB_QUEUE": "1",
            "IBEX_WORKER_REDIS_DB_RESULTS": "3",
        },
        {
            "REDIS_URL": "redis://127.0.0.1:6380/0",
            "REDIS_DB_QUEUE": "15",
            "REDIS_DB_RESULTS": "1",
        },
    ],
)
def test_runner_guard_accepts_supported_canonical_configs(
    extra_env: dict[str, str],
) -> None:
    result = _run_runner_guard(extra_env)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


def test_runner_does_not_default_local_opt_in() -> None:
    text = _RUNNER_SCRIPT.read_text()
    assert "export IBEX_WORKER_INTEGRATION_TESTS=" not in text
    assert "IBEX_WORKER_INTEGRATION_TESTS:-1" not in text
