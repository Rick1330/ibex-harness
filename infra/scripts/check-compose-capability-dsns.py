#!/usr/bin/env python3
"""Fail when the v1 Compose profile wires an application to the wrong DB login.

The tenancy guarantee depends on every application service connecting with its
least-privilege capability login, never the RLS-bypassing owner ``ibex``. The
Compose file is the place that wiring is declared, so this guard compares each
service's DSN environment variable against the expected capability login and
password variable. ``migrate`` and ``provision`` are deliberately allowed to use
the owner DSN (``POSTGRES_MIGRATE_DSN``); they are not checked here.

Diagnostics name the service, the environment variable, and what was expected.
They never print the DSN value, so a committed secret or a rendered password
cannot leak through this check.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_COMPOSE = REPO_ROOT / "infra/compose/v1-single-node/compose.yml"

# service -> (DSN env var, expected login, expected password env var)
EXPECTED: dict[str, tuple[str, str, str]] = {
    "bootstrap": ("POSTGRES_DSN", "ibex_bootstrap", "IBEX_BOOTSTRAP_DB_PASSWORD"),
    "auth": ("POSTGRES_DSN", "ibex_auth", "IBEX_AUTH_DB_PASSWORD"),
    "proxy": ("POSTGRES_DSN", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "api": ("IBEX_API_DATABASE_URL", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "memory": ("IBEX_MEMORY_DATABASE_URL", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "worker": ("POSTGRES_DSN", "ibex_worker", "IBEX_WORKER_DB_PASSWORD"),
}

_OWNER_LOGIN_PATTERN = re.compile(r"://ibex(?:[:@/]|$)")


@dataclass(frozen=True)
class ExpectedDsn:
    service: str
    env_var: str
    login: str
    password_env: str


def _uses_owner_login(dsn: str) -> bool:
    return "${POSTGRES_USER" in dsn or _OWNER_LOGIN_PATTERN.search(dsn) is not None


def _owner_login_violation(expected: ExpectedDsn) -> list[str]:
    return [
        f"{expected.service}: {expected.env_var} must not use the owner login 'ibex' or POSTGRES_USER"
    ]


def _login_violation(dsn: str, expected: ExpectedDsn) -> list[str]:
    if f"://{expected.login}:" in dsn:
        return []
    return [
        f"{expected.service}: {expected.env_var} must connect as the {expected.login!r} login "
        f"(expected '://{expected.login}:')"
    ]


def _password_violation(dsn: str, expected: ExpectedDsn) -> list[str]:
    password_placeholders = tuple(
        f"${{{expected.password_env}{suffix}" for suffix in (":", "}", "-")
    )
    if any(placeholder in dsn for placeholder in password_placeholders):
        return []
    return [
        f"{expected.service}: {expected.env_var} must use password environment variable {expected.password_env}"
    ]


def _check_service(services: dict[str, Any], expected: ExpectedDsn) -> list[str]:
    raw_service = services.get(expected.service)
    if not isinstance(raw_service, dict):
        return [f"{expected.service}: service is missing from the compose file"]

    environment = raw_service.get("environment")
    if not isinstance(environment, dict):
        return [f"{expected.service}: environment is missing or is not a mapping"]

    dsn = environment.get(expected.env_var)
    if not isinstance(dsn, str) or not dsn.strip():
        return [f"{expected.service}: {expected.env_var} is missing or empty"]

    violations: list[str] = []
    if _uses_owner_login(dsn):
        violations.extend(_owner_login_violation(expected))
    else:
        violations.extend(_login_violation(dsn, expected))
    violations.extend(_password_violation(dsn, expected))
    return violations


def check_compose(compose: Any) -> list[str]:
    """Return one violation message per capability-DSN guard failure."""
    if not isinstance(compose, dict):
        return ["compose root must be a mapping"]
    services = compose.get("services")
    if not isinstance(services, dict):
        return ["compose file has no 'services' mapping"]

    violations: list[str] = []
    for service, (env_var, expected_login, password_env) in EXPECTED.items():
        expected = ExpectedDsn(service, env_var, expected_login, password_env)
        violations.extend(_check_service(services, expected))
    return violations


def load_compose(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    path = Path(args[0]) if args else DEFAULT_COMPOSE
    resolved = path.resolve()
    if not resolved.is_relative_to(REPO_ROOT):
        print(
            f"compose capability DSN guard: path {path} is outside the repository {REPO_ROOT}",
            file=sys.stderr,
        )
        return 1
    try:
        compose = load_compose(resolved)
    except OSError as exc:
        print(f"cannot read compose file {path}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    except yaml.YAMLError as exc:
        # Do not render the YAML error text: it can quote the offending line,
        # which may contain a DSN or password placeholder value.
        print(
            f"cannot parse compose file {path}: invalid YAML ({type(exc).__name__})",
            file=sys.stderr,
        )
        return 1

    violations = check_compose(compose)
    if violations:
        for violation in violations:
            print(f"compose capability DSN guard: {violation}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
