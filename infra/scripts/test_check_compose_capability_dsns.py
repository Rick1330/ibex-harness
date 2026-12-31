#!/usr/bin/env python3
"""Tests for infra/scripts/check-compose-capability-dsns.py."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SCRIPT = Path(__file__).resolve().with_name("check-compose-capability-dsns.py")
REPO_ROOT = Path(__file__).resolve().parents[2]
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
    "context": ("IBEX_CONTEXT_DATABASE_URL", "ibex_context", "IBEX_CONTEXT_DB_PASSWORD"),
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


def _valid_service(env_var: str, login: str, credential_env: str) -> dict[str, object]:
    scheme = "postgresql+asyncpg" if env_var != "POSTGRES_DSN" else "postgres"
    dsn = (
        f"{scheme}://{login}:${{{credential_env}:?required}}@postgres:5432/"
        "${POSTGRES_DB:-ibex}"
    )
    return {"environment": {env_var: dsn}}


def _valid_compose() -> dict[str, object]:
    return {
        "services": {
            service: _valid_service(env_var, login, credential_env)
            for service, (env_var, login, credential_env) in EXPECTED.items()
        }
    }


def _violations(compose: dict[str, object]) -> list[str]:
    return [
        GUARD.render_violation(violation)
        for violation in GUARD.check_compose(compose)
    ]


def _violation_codes(compose: dict[str, object]) -> set[str]:
    return {violation.code for violation in GUARD.check_compose(compose)}


def _run_main(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = GUARD.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


def _run_compose_file(
    compose: dict[str, object], *, directory: Path | None = None
) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp) / "compose.yml"
        path.write_text(yaml.safe_dump(compose), encoding="utf-8")
        return _run_main([str(path)])


class ComposeCapabilityDsnGuardTests(unittest.TestCase):
    def test_expected_table_matches_the_spec(self) -> None:
        self.assertEqual(GUARD.EXPECTED, EXPECTED)

    def test_valid_compose_passes(self) -> None:
        self.assertEqual(_violations(_valid_compose()), [])

    def test_wrong_login_is_rejected_per_service(self) -> None:
        for service, (env_var, login, _credential_env) in EXPECTED.items():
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
        for service, (env_var, _login, _credential_env) in EXPECTED.items():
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

    def test_wrong_credential_env_var_is_rejected(self) -> None:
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

    def test_malicious_dsn_forms_are_rejected(self) -> None:
        sentinel = "placeholder-value"
        cases = (
            (
                "wrong_authority_login_with_runtime_in_query",
                "postgres://ibex_app:${IBEX_RUNTIME_DB_PASSWORD:?required}"
                "@postgres:5432/${POSTGRES_DB:-ibex}?options=://ibex_runtime:",
                "wrong_login",
                ("api", "IBEX_API_DATABASE_URL", "ibex_runtime"),
                "options=",
            ),
            (
                "literal_password_not_in_password_field",
                f"postgres://ibex_runtime:{sentinel}@postgres:5432/ibex"
                "?x=${IBEX_RUNTIME_DB_PASSWORD}",
                "credential_env",
                ("api", "IBEX_RUNTIME_DB_PASSWORD"),
                sentinel,
            ),
            (
                "embedded_extra_userinfo",
                "postgres://ibex_runtime:${IBEX_RUNTIME_DB_PASSWORD:?x}"
                "@evil@postgres:5432/ibex",
                "embedded_userinfo",
                ("api", "IBEX_API_DATABASE_URL"),
                "evil",
            ),
        )
        for name, dsn, expected_code, required_fragments, forbidden in cases:
            with self.subTest(case=name):
                compose = _valid_compose()
                compose["services"]["api"]["environment"][  # type: ignore[index]
                    "IBEX_API_DATABASE_URL"
                ] = dsn
                self.assertIn(expected_code, _violation_codes(compose))
                violations = _violations(compose)
                self.assertTrue(
                    any(
                        all(fragment in v for fragment in required_fragments)
                        for v in violations
                    ),
                    violations,
                )
                self.assertFalse(any(forbidden in v for v in violations), violations)

    def test_repo_compose_passes_via_main(self) -> None:
        code, stdout, stderr = _run_main([str(DEFAULT_COMPOSE)])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")

    def test_invalid_compose_files_are_rejected_without_echoing_dsn(self) -> None:
        sentinel = "SECRET-SENTINEL-VALUE"
        base_compose = _valid_compose()
        base_compose["services"]["api"]["environment"][  # type: ignore[index]
            "IBEX_API_DATABASE_URL"
        ] = f"postgres://ibex:{sentinel}@postgres:5432/ibex"
        cases = (
            ("repo_invalid_dsn", REPO_ROOT, "api"),
            ("outside_repository", None, "outside the repository"),
        )
        for name, directory, expected_fragment in cases:
            with self.subTest(case=name):
                code, stdout, stderr = _run_compose_file(
                    base_compose, directory=directory
                )
                self.assertNotEqual(code, 0)
                self.assertIn(expected_fragment, stderr)
                self.assertNotIn(sentinel, stdout)
                self.assertNotIn(sentinel, stderr)


if __name__ == "__main__":
    unittest.main()
