"""Integration tests — Celery beat triggers the scheduled maintenance retention sweep."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.celery_app import create_celery_app
from app.task_names import TASK_MAINTENANCE_RETENTION_SWEEP

pytestmark = pytest.mark.integration

_WORKER_DIR = Path(__file__).resolve().parents[2]
_POLL_INTERVAL_SECONDS = 0.5
_EXCLUDED_ENV_KEYS = frozenset({"CLICKHOUSE_DSN", "IBEX_WORKER_CLICKHOUSE_DSN"})


def _beat_env(integration_settings) -> dict[str, str]:
    inherited = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in _EXCLUDED_ENV_KEYS
    }
    return {
        **inherited,
        "REDIS_URL": integration_settings.redis_url,
        "REDIS_DB_QUEUE": str(integration_settings.redis_db_queue),
        "REDIS_DB_RESULTS": str(integration_settings.redis_db_results),
        "IBEX_WORKER_MAINTENANCE_BEAT_SECONDS": "1",
    }


def _worker_command() -> list[str]:
    return [
        sys.executable,
        "-m",
        "celery",
        "-A",
        "app.celery_app:celery_app",
        "worker",
        "-Q",
        "maintenance",
        "--pool=solo",
        "--concurrency=1",
        "--loglevel=warning",
    ]


def _beat_command() -> list[str]:
    return [
        sys.executable,
        "-m",
        "celery",
        "-A",
        "app.celery_app:celery_app",
        "beat",
        "--loglevel=warning",
    ]


def _is_pinged(monitor_app) -> bool:
    return bool(monitor_app.control.ping(timeout=1.0))


def _task_stat_present(monitor_app, task_name: str) -> bool:
    stats = monitor_app.control.inspect(timeout=2.0).stats()
    totals = (
        node.get("total", {})
        for node in (stats or {}).values()
    )
    return any(total.get(task_name, 0) >= 1 for total in totals)


def _wait_for_task_stat(monitor_app, task_name: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _is_pinged(monitor_app) and _task_stat_present(monitor_app, task_name):
            return True
        time.sleep(_POLL_INTERVAL_SECONDS)
    return False


def test_beat_env_excludes_clickhouse_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLICKHOUSE_DSN", "http://127.0.0.1:8123/ibex")
    monkeypatch.setenv("IBEX_WORKER_CLICKHOUSE_DSN", "http://127.0.0.1:8123/ibex")
    monkeypatch.setenv("IBEX_WORKER_KEEP_ME", "kept")
    settings = SimpleNamespace(
        redis_url="redis://127.0.0.1:6380/0",
        redis_db_queue=1,
        redis_db_results=3,
    )
    env = _beat_env(settings)
    assert "CLICKHOUSE_DSN" not in env
    assert "IBEX_WORKER_CLICKHOUSE_DSN" not in env
    assert env["IBEX_WORKER_KEEP_ME"] == "kept"
    assert env["PATH"] == os.environ["PATH"]
    assert env["REDIS_URL"] == "redis://127.0.0.1:6380/0"
    assert env["REDIS_DB_QUEUE"] == "1"
    assert env["REDIS_DB_RESULTS"] == "3"
    assert env["IBEX_WORKER_MAINTENANCE_BEAT_SECONDS"] == "1"


def test_beat_triggers_maintenance_retention_sweep(integration_settings) -> None:
    monitor_app = create_celery_app(integration_settings)
    env = _beat_env(integration_settings)
    worker_proc = subprocess.Popen(
        _worker_command(),
        cwd=_WORKER_DIR,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    beat_proc = subprocess.Popen(
        _beat_command(),
        cwd=_WORKER_DIR,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        observed = _wait_for_task_stat(
            monitor_app,
            TASK_MAINTENANCE_RETENTION_SWEEP,
            timeout=20.0,
        )
        assert observed, "beat did not trigger maintenance retention sweep within deadline"
    finally:
        beat_proc.terminate()
        worker_proc.terminate()
        beat_proc.wait(timeout=5)
        worker_proc.wait(timeout=5)
