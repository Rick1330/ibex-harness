"""DB-source memory credential config and startup validation tests."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from memory_credentials_db_support import (
    DSN,
    KEY_B64,
    SERVICE_TOKEN,
    clear_env,
    db_settings,
    pair,
    pat,
)
from pydantic import SecretStr, ValidationError

from app.config import ContextSettings
from app.server import _startup_service_token


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    monkeypatch.setenv("IBEX_ENV", "development")


def test_config_defaults_and_env_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    settings = ContextSettings()
    assert settings.memory_credential_source == "env"
    assert settings.database_url.get_secret_value() == ""
    assert settings.memory_credential_key.get_secret_value() == ""
    assert settings.memory_credential_key_id == "v1"
    assert settings.memory_credential_lookup_timeout_ms == 250.0

    monkeypatch.setenv("IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE", "db")
    monkeypatch.setenv("IBEX_CONTEXT_DATABASE_URL", DSN)
    monkeypatch.setenv("IBEX_MEMORY_CREDENTIAL_KEY", KEY_B64)
    monkeypatch.setenv("IBEX_MEMORY_CREDENTIAL_KEY_ID", "v2")
    monkeypatch.setenv("IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS", "500ms")
    settings = ContextSettings()
    assert settings.memory_credential_source == "db"
    assert settings.database_url.get_secret_value() == DSN
    assert settings.memory_credential_key.get_secret_value() == KEY_B64
    assert settings.memory_credential_key_id == "v2"
    assert settings.memory_credential_lookup_timeout_ms == 500.0
    rendered = repr(settings)
    assert DSN not in rendered
    assert "db-secret-password" not in rendered
    assert KEY_B64 not in rendered


@pytest.mark.parametrize("value", ["", "ENV", "database", " env", "db "])
def test_config_rejects_unknown_credential_source(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE", value)
    with pytest.raises(ValidationError, match="IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE"):
        ContextSettings()


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "true"])
def test_config_rejects_bad_lookup_timeout(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS", value)
    with pytest.raises(ValidationError):
        ContextSettings()


# --------------------------------------------------------------------------- #
# Startup validation tests
# --------------------------------------------------------------------------- #


def test_db_startup_accepts_minimal_config_and_unset_scope() -> None:
    assert _startup_service_token(db_settings()) == SERVICE_TOKEN


def test_db_startup_accepts_explicit_scope() -> None:
    pair_value = pair(uuid4(), uuid4())
    settings = db_settings(served_scopes=json.dumps([pair_value]))
    assert _startup_service_token(settings) == SERVICE_TOKEN


@pytest.mark.parametrize(
    "database_url",
    [
        DSN,
        DSN.replace("postgresql://", "postgres://", 1),
        DSN.replace("postgresql://", "postgresql+asyncpg://", 1),
        f"{DSN}?sslmode=require",
    ],
)
def test_db_startup_accepts_supported_dsn_forms(database_url: str) -> None:
    settings = db_settings(database_url=SecretStr(database_url))
    assert _startup_service_token(settings) == SERVICE_TOKEN


@pytest.mark.parametrize(
    "overrides",
    [
        {"database_url": SecretStr("")},
        {"database_url": SecretStr("   ")},
        {"database_url": SecretStr("mysql://user:secret@host/db")},
        {"database_url": SecretStr("postgresql:///no-host")},
        {"database_url": SecretStr("postgresql+asyncpg:///no-host")},
        {"database_url": SecretStr(f"{DSN}?sslmode=weird")},
        {"database_url": SecretStr(f"{DSN}?sslmode=prefer")},
        {"database_url": SecretStr(f"{DSN}?sslcrl=/tmp/crl")},
    ],
)
def test_db_startup_requires_valid_database_url_without_echo(
    overrides: dict[str, object],
) -> None:
    settings = db_settings(**overrides)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_DATABASE_URL") as exc_info:
        _startup_service_token(settings)
    if "secret" in str(overrides["database_url"].get_secret_value()):
        assert "secret" not in str(exc_info.value)


def test_db_startup_rejects_missing_tls_material_without_echo() -> None:
    missing = "/nonexistent/ibex-context-sslrootcert-internal-ca.pem"
    settings = db_settings(
        database_url=SecretStr(f"{DSN}?sslmode=verify-full&sslrootcert={missing}")
    )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_DATABASE_URL") as exc_info:
        _startup_service_token(settings)
    message = str(exc_info.value)
    assert missing not in message
    assert "secret" not in message


def test_db_startup_requires_valid_key_and_key_id_without_echo() -> None:
    bad_key = "not-a-valid-key"
    with pytest.raises(ValueError, match="IBEX_MEMORY_CREDENTIAL_KEY") as exc_info:
        _startup_service_token(db_settings(memory_credential_key=SecretStr(bad_key)))
    assert bad_key not in str(exc_info.value)

    with pytest.raises(ValueError, match="IBEX_MEMORY_CREDENTIAL_KEY_ID") as exc_info:
        _startup_service_token(db_settings(memory_credential_key_id="BAD"))
    assert "BAD" not in str(exc_info.value)


def test_db_startup_refuses_env_credentials_and_legacy_token() -> None:
    token = pat("e")
    raw = json.dumps(
        [{"org_id": str(uuid4()), "agent_id": str(uuid4()), "token": token}]
    )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_MEMORY_CREDENTIALS") as exc_info:
        _startup_service_token(
            db_settings(memory_credentials=SecretStr(raw))
        )
    assert token not in str(exc_info.value)
    assert raw not in str(exc_info.value)

    with pytest.raises(ValueError, match="IBEX_CONTEXT_MEMORY_API_TOKEN") as exc_info:
        _startup_service_token(db_settings(memory_api_token=SecretStr(token)))
    assert token not in str(exc_info.value)


@pytest.mark.parametrize("raw", ["[]", "not json"])
def test_db_startup_scope_parse_fails_closed(raw: str) -> None:
    with pytest.raises(ValueError, match="IBEX_CONTEXT_SERVED_SCOPES"):
        _startup_service_token(db_settings(served_scopes=raw))


def test_startup_rejects_invalid_source_from_constructed_settings() -> None:
    settings = db_settings(memory_credential_source="database")
    with pytest.raises(ValueError, match="IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE"):
        _startup_service_token(settings)


def test_env_source_still_unchanged_when_db_fields_present() -> None:
    org, agent = uuid4(), uuid4()
    token = pat("e")
    raw = json.dumps(
        [{"org_id": str(org), "agent_id": str(agent), "token": token}]
    )
    settings = db_settings(
        memory_credential_source="env",
        memory_credentials=SecretStr(raw),
        database_url=SecretStr(""),
        memory_credential_key=SecretStr(""),
    )
    assert _startup_service_token(settings) == SERVICE_TOKEN


def test_db_lookup_timeout_rejects_invalid_values() -> None:
    from app.db_memory_config import _db_lookup_timeout_s

    for value in (True, "250", -1.0, float("nan")):
        with pytest.raises(ValueError, match="TIMEOUT"):
            _db_lookup_timeout_s(db_settings(memory_credential_lookup_timeout_ms=value))
