#!/usr/bin/env python3
"""Fail when the v1 Compose profile wires an application to the wrong DB login.

The tenancy guarantee depends on every application service connecting with its
least-privilege capability login, never the RLS-bypassing owner ``ibex``. The
Compose file is the place that wiring is declared, so this guard compares each
service's DSN environment variable against the expected capability login and
credential variable. ``migrate`` and ``provision`` are deliberately allowed to use
the owner DSN (``POSTGRES_MIGRATE_DSN``); they are not checked here.

Diagnostics name the service, the environment variable, and what was expected.
They never print the DSN value, so a committed secret or a rendered credential
cannot leak through this check. Every printed line is rendered from constant
fields (the static ``EXPECTED`` table and a fixed set of violation codes), never
from text read out of the compose document.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_COMPOSE = REPO_ROOT / "infra/compose/v1-single-node/compose.yml"

# service -> (DSN env var, expected login, expected credential env var)
EXPECTED: dict[str, tuple[str, str, str]] = {
    "bootstrap": ("POSTGRES_DSN", "ibex_bootstrap", "IBEX_BOOTSTRAP_DB_PASSWORD"),
    "auth": ("POSTGRES_DSN", "ibex_auth", "IBEX_AUTH_DB_PASSWORD"),
    "proxy": ("POSTGRES_DSN", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "api": ("IBEX_API_DATABASE_URL", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "memory": ("IBEX_MEMORY_DATABASE_URL", "ibex_runtime", "IBEX_RUNTIME_DB_PASSWORD"),
    "worker": ("POSTGRES_DSN", "ibex_worker", "IBEX_WORKER_DB_PASSWORD"),
    "context": ("IBEX_CONTEXT_DATABASE_URL", "ibex_context", "IBEX_CONTEXT_DB_PASSWORD"),
}

# Stable violation codes mapped to constant message templates. Every field
# interpolated here is either a static table value or a code from this mapping.
VIOLATION_MESSAGES: dict[str, str] = {
    "compose_root": "compose root must be a mapping",
    "compose_services": "compose file has no 'services' mapping",
    "missing_service": "{service}: service is missing from the compose file",
    "missing_environment": "{service}: environment is missing or is not a mapping",
    "missing_dsn": "{service}: {env_var} is missing or empty",
    "invalid_dsn": "{service}: {env_var} is not a valid DSN",
    "embedded_userinfo": (
        "{service}: {env_var} must not embed userinfo or extra '@' in the DSN"
    ),
    "owner_login": (
        "{service}: {env_var} must not use the owner login 'ibex' or POSTGRES_USER"
    ),
    "wrong_login": (
        "{service}: {env_var} must connect as the {expected_login!r} login "
        "(expected '://{expected_login}:')"
    ),
    "credential_env": (
        "{service}: {env_var} must use credential environment variable {credential_env}"
    ),
}


@dataclass(frozen=True)
class ExpectedDsn:
    service: str
    env_var: str
    login: str
    credential_env: str


@dataclass(frozen=True)
class Violation:
    service: str
    env_var: str
    code: str
    expected_login: str
    credential_env: str


def render_violation(violation: Violation) -> str:
    """Render a violation from constant fields only."""
    template = VIOLATION_MESSAGES[violation.code]
    return template.format(
        service=violation.service,
        env_var=violation.env_var,
        expected_login=violation.expected_login,
        credential_env=violation.credential_env,
    )


def _violation(expected: ExpectedDsn, code: str) -> Violation:
    return Violation(
        service=expected.service,
        env_var=expected.env_var,
        code=code,
        expected_login=expected.login,
        credential_env=expected.credential_env,
    )


def _split_authority(dsn: str) -> str | None:
    """Return the authority between ``://`` and the first ``/`` (or end)."""
    if "://" not in dsn:
        return None
    _scheme, rest = dsn.split("://", 1)
    if not rest:
        return None
    return rest.split("/", 1)[0]


def _authority_error(dsn: str, authority: str) -> str | None:
    """Reject DSNs with a missing or embedded ``@`` userinfo separator."""
    total_at = dsn.count("@")
    authority_at = authority.count("@")
    if total_at == 0 or authority_at == 0:
        return "invalid_dsn"
    if total_at != 1 or authority_at != 1:
        return "embedded_userinfo"
    return None


def _parse_userinfo(authority: str) -> tuple[str, str] | None:
    """Split ``login:credential@host`` into its login and credential fields."""
    userinfo, _host = authority.split("@", 1)
    if ":" not in userinfo:
        return None
    login, credential_value = userinfo.split(":", 1)
    return login, credential_value


def _credential_matches(credential_value: str, credential_env: str) -> bool:
    return (
        credential_value == f"${{{credential_env}}}"
        or credential_value.startswith(f"${{{credential_env}:")
        or credential_value.startswith(f"${{{credential_env}-")
    )


def _login_violations(
    login: str, authority: str, expected: ExpectedDsn
) -> list[Violation]:
    if login == "ibex" or "${POSTGRES_USER" in authority:
        return [_violation(expected, "owner_login")]
    if login != expected.login:
        return [_violation(expected, "wrong_login")]
    return []


def _dsn_violations(dsn: str, expected: ExpectedDsn) -> list[Violation]:
    authority = _split_authority(dsn)
    if authority is None:
        return [_violation(expected, "invalid_dsn")]
    error = _authority_error(dsn, authority)
    if error is not None:
        return [_violation(expected, error)]
    userinfo = _parse_userinfo(authority)
    if userinfo is None:
        return [_violation(expected, "invalid_dsn")]
    login, credential_value = userinfo
    violations = _login_violations(login, authority, expected)
    if not _credential_matches(credential_value, expected.credential_env):
        violations.append(_violation(expected, "credential_env"))
    return violations


def _check_service(services: dict[str, Any], expected: ExpectedDsn) -> list[Violation]:
    raw_service = services.get(expected.service)
    if not isinstance(raw_service, dict):
        return [_violation(expected, "missing_service")]

    environment = raw_service.get("environment")
    if not isinstance(environment, dict):
        return [_violation(expected, "missing_environment")]

    dsn = environment.get(expected.env_var)
    if not isinstance(dsn, str) or not dsn.strip():
        return [_violation(expected, "missing_dsn")]

    return _dsn_violations(dsn, expected)


def check_compose(compose: Any) -> list[Violation]:
    """Return one violation per capability-DSN guard failure."""
    if not isinstance(compose, dict):
        return [Violation("", "", "compose_root", "", "")]
    services = compose.get("services")
    if not isinstance(services, dict):
        return [Violation("", "", "compose_services", "", "")]

    violations: list[Violation] = []
    for service, (env_var, expected_login, credential_env) in EXPECTED.items():
        expected = ExpectedDsn(service, env_var, expected_login, credential_env)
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
        # which may contain a DSN or credential placeholder value.
        print(
            f"cannot parse compose file {path}: invalid YAML ({type(exc).__name__})",
            file=sys.stderr,
        )
        return 1

    violations = check_compose(compose)
    if violations:
        for violation in violations:
            print(
                f"compose capability DSN guard: {render_violation(violation)}",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
