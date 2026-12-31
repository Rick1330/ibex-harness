#!/usr/bin/env python3
"""Tests for infra/scripts/check-compose-capability-dsns.py."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SCRIPT = Path(__file__).resolve().with_name("check-compose-capability-dsns.py")
DEFAULT_COMPOSE = (
    Path(__file__).resolve().parents[1] / "compose" / "v1-single-node" / "compose.yml"
)

EXPECTED = {
    "bootstrap": ("POSTGRES_DSN", "ibex_bootstrap", "IBEX_BOOTSTRAP_DB_PASSWORD"),
    "auth": ("POSTGRES_DSN", "ibex_auth", "IBEX_AUTH_DB_PASSWORD"),
    "proxy": ("POSTGRES_DSN", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "api": ("IBEX_API_DATABASE_URL", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "memory": ("IBEX_MEMORY_DATABASE_URL", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "worker": ("POSTGRES_DSN", "ibex_worker", "IBEX_WORKER_DB_PASSWORD"),
}


def _load_guard():
    spec = importlib.util.spec_from_file_location(
        "check_compose_capability_dsns", SCRIPT
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GUARD = _load_guard()


def _valid_service(env_var: str, login: str, password_env: str) -> dict[str, object]:
    scheme = "postgresql+asyncpg" if env_var != "POSTGRES_DSN" else "postgres"
    dsn = (
        f"{scheme}://{login}:${{{password_env}:?required}}@postgres:5432/"
        "${POSTGRES_DB:-ibex}"
    )
    return {"environment": {env_var: dsn}}


def _valid_compose() -> dict[str, object]:
    return {
        "services": {
            service: _valid_service(env_var, login, password_env)
            for service, (env_var, login, password_env) in EXPECTED.items()
        }
    }


def _violations(compose: dict[str, object]) -> list[str]:
    return GUARD.check_compose(compose)


class ComposeCapabilityDsnGuardTests(unittest.TestCase):
    def test_expected_table_matches_the_spec(self) -> None:
        self.assertEqual(GUARD.EXPECTED, EXPECTED)

    def test_valid_compose_passes(self) -> None:
        self.assertEqual(_violations(_valid_compose()), [])

    def test_wrong_login_is_rejected_per_service(self) -> None:
        for service, (env_var, login, _password_env) in EXPECTED.items():
            with self.subTest(service=service):
                compose = _valid_compose()
                environment = compose["services"][service]["environment"]  # type: ignore[index]
                environment[env_var] = environment[env_var].replace(
                    f"://{login}:", "://ibex_app:", 1
                )
                violations = _violations(compose)
                self.assertTrue(
                    any(service in v and env_var in v for v in violations),
                    violations,
                )

    def test_missing_dsn_env_var_is_rejected_per_service(self) -> None:
        for service, (env_var, _login, _password_env) in EXPECTED.items():
            with self.subTest(service=service):
                compose = _valid_compose()
                environment = compose["services"][service]["environment"]  # type: ignore[index]
                del environment[env_var]
                violations = _violations(compose)
                self.assertTrue(
                    any(
                        service in v and env_var in v and "missing" in v
                        for v in violations
                    ),
                    violations,
                )

    def test_owner_login_app_dsn_is_rejected(self) -> None:
        owner_dsns = (
            "postgres://ibex:${POSTGRES_PASSWORD:?required}@postgres:5432/ibex",
            "postgres://${POSTGRES_USER:-ibex}:${POSTGRES_PASSWORD:?required}"
            "@postgres:5432/ibex",
        )
        for owner_dsn in owner_dsns:
            with self.subTest(dsn=owner_dsn):
                compose = _valid_compose()
                compose["services"]["api"]["environment"][  # type: ignore[index]
                    "IBEX_API_DATABASE_URL"
                ] = owner_dsn
                violations = _violations(compose)
                self.assertTrue(
                    any(
                        "api" in v and "owner login" in v and "POSTGRES_USER" in v
                        for v in violations
                    ),
                    violations,
                )

    def test_wrong_password_env_var_is_rejected(self) -> None:
        compose = _valid_compose()
        environment = compose["services"]["worker"]["environment"]  # type: ignore[index]
        environment["POSTGRES_DSN"] = environment["POSTGRES_DSN"].replace(
            "IBEX_WORKER_DB_PASSWORD", "IBEX_RUNTIME_DB_PASSWORD", 1
        )
        violations = _violations(compose)
        self.assertTrue(
            any(
                "worker" in v
                and "POSTGRES_DSN" in v
                and "IBEX_WORKER_DB_PASSWORD" in v
                for v in violations
            ),
            violations,
        )

    def test_repo_compose_passes_via_subprocess(self) -> None:
        result = subprocess.run(  # nosec B603 - fixed argv, no shell, no user input  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit -- test helper invokes the local guard script with a fixed argv list, no shell and no untrusted input.
            [sys.executable, str(SCRIPT), str(DEFAULT_COMPOSE)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_invalid_compose_exits_nonzero_without_echoing_dsn(self) -> None:
        sentinel = "SECRET-SENTINEL-VALUE"
        compose = _valid_compose()
        compose["services"]["api"]["environment"][  # type: ignore[index]
            "IBEX_API_DATABASE_URL"
        ] = f"postgres://ibex:{sentinel}@postgres:5432/ibex"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "compose.yml"
            path.write_text(yaml.safe_dump(compose), encoding="utf-8")
            result = subprocess.run(  # nosec B603 - fixed argv, no shell, no user input  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit -- test helper invokes the local guard script with a fixed argv list, no shell and no untrusted input.
                [sys.executable, str(SCRIPT), str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("api", result.stderr)
        self.assertNotIn(sentinel, result.stdout)
        self.assertNotIn(sentinel, result.stderr)


if __name__ == "__main__":
    unittest.main()
