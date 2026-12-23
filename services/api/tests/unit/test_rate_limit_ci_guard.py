"""Commitment tests for the real-Redis rate-limit CI skip guards."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.integration.test_rate_limit_redis import redis_url


def test_fixture_requires_dedicated_redis_url_in_ci(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CI", "true")
    monkeypatch.delenv("IBEX_API_TEST_REDIS_URL", raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    with pytest.raises(pytest.fail.Exception, match="IBEX_API_TEST_REDIS_URL is required"):
        redis_url.__wrapped__()


def test_integration_script_requires_redis_url_in_ci() -> None:
    repo_root = Path(__file__).resolve().parents[4]
    script = repo_root / "infra/scripts/api-integration-test-ci.sh"
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"IBEX_API_TEST_REDIS_URL", "REDIS_URL"}
    }
    env.update(
        {
            "CI": "true",
            "REDIS_URL": "redis://127.0.0.1:6379/0",
            "POSTGRES_TEST_DSN": "postgres://dummy:dummy@127.0.0.1:1/dummy",
        }
    )
    result = subprocess.run(
        ["bash", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "IBEX_API_TEST_REDIS_URL is required in CI" in result.stderr
