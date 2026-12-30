"""Settings tests for the ADR-0096/ADR-0102 configuration fields."""

from __future__ import annotations

import pytest
from pydantic import SecretStr, ValidationError

from app.config import (
    MAX_ASSEMBLY_OPTION_MEMORIES,
    ContextSettings,
    load_process_settings,
    require_explicit_environment,
)

TOKEN = "context-test-service-token-0123456789abcdef"
_ALIASES = (
    "IBEX_ENV",
    "IBEX_CONTEXT_GRPC_SERVICE_TOKEN",
    "IBEX_CONTEXT_MEMORY_API_TOKEN",
    "MEMORY_API_TOKEN",
    "IBEX_CONTEXT_POLICY_PUBLIC_KEYS",
    "IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE",
    "IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS",
    "IBEX_CONTEXT_POLICY_MIN_EPOCH",
    "IBEX_CONTEXT_SERVED_SCOPES",
)
_UNPREFIXED = (
    "ENVIRONMENT",
    "TIMEOUT_MS",
    "MAX_MEMORIES",
    "GRPC_ADDR",
    "POLICY_PUBLIC_KEYS",
    "POLICY_MIN_EPOCH",
)


def _clear(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _ALIASES:
        monkeypatch.delenv(name, raising=False)


def _development(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("IBEX_ENV", "development")


def test_grpc_service_token_reads_the_explicit_env_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _development(monkeypatch)
    monkeypatch.setenv("IBEX_CONTEXT_GRPC_SERVICE_TOKEN", TOKEN)
    settings = ContextSettings()
    assert isinstance(settings.grpc_service_token, SecretStr)
    assert settings.grpc_service_token.get_secret_value() == TOKEN
    assert TOKEN not in repr(settings)


def test_memory_api_token_is_a_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    _development(monkeypatch)
    monkeypatch.setenv("IBEX_CONTEXT_MEMORY_API_TOKEN", "memory-token")
    settings = ContextSettings()
    assert isinstance(settings.memory_api_token, SecretStr)
    assert settings.memory_api_token.get_secret_value() == "memory-token"
    assert "memory-token" not in repr(settings)


def test_memory_api_token_falls_back_to_the_legacy_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _development(monkeypatch)
    monkeypatch.setenv("MEMORY_API_TOKEN", "legacy-token")
    assert ContextSettings().memory_api_token.get_secret_value() == "legacy-token"


def test_secret_tokens_default_to_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    _development(monkeypatch)
    settings = ContextSettings()
    assert settings.grpc_service_token.get_secret_value() == ""
    assert settings.memory_api_token.get_secret_value() == ""


def test_grpc_addr_defaults_to_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    _development(monkeypatch)
    monkeypatch.delenv("IBEX_CONTEXT_GRPC_ADDR", raising=False)
    assert ContextSettings().grpc_addr == "127.0.0.1:9092"


def test_max_memories_reads_the_env_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    _development(monkeypatch)
    monkeypatch.delenv("IBEX_CONTEXT_MAX_MEMORIES", raising=False)
    assert ContextSettings().max_memories == 20
    monkeypatch.setenv("IBEX_CONTEXT_MAX_MEMORIES", "7")
    assert ContextSettings().max_memories == 7


def test_max_memories_rejects_a_value_above_the_option_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _development(monkeypatch)
    monkeypatch.setenv("IBEX_CONTEXT_MAX_MEMORIES", str(MAX_ASSEMBLY_OPTION_MEMORIES + 1))
    with pytest.raises(ValidationError):
        ContextSettings()


def test_environment_requires_explicit_ibex_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    with pytest.raises(ValidationError, match="IBEX_ENV"):
        ContextSettings()


@pytest.mark.parametrize("value", ["development", "staging", "production"])
def test_environment_reads_the_explicit_ibex_env(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("IBEX_ENV", value)
    assert ContextSettings().environment == value


@pytest.mark.parametrize("value", ["", " ", "prod", "DEVELOPMENT", " development "])
def test_environment_rejects_unknown_values(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("IBEX_ENV", value)
    with pytest.raises(ValidationError, match="IBEX_ENV"):
        ContextSettings()


def test_unprefixed_environment_variables_are_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Generic ambient env vars must not override documented aliases."""
    _development(monkeypatch)
    for name in _UNPREFIXED:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("TIMEOUT_MS", "1")
    monkeypatch.setenv("MAX_MEMORIES", "0")
    monkeypatch.setenv("GRPC_ADDR", "0.0.0.0:1")
    monkeypatch.setenv("POLICY_PUBLIC_KEYS", '{"k":"pem"}')
    monkeypatch.setenv("POLICY_MIN_EPOCH", "7")
    settings = ContextSettings()
    assert settings.environment == "development"
    assert settings.timeout_ms == 45.0
    assert settings.max_memories == 20
    assert settings.grpc_addr == "127.0.0.1:9092"
    assert settings.policy_public_keys == ""
    assert settings.policy_min_epoch == 0


def test_policy_settings_default_to_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    _development(monkeypatch)
    settings = ContextSettings()
    assert settings.policy_public_keys == ""
    assert settings.policy_public_keys_file == ""
    assert settings.policy_revoked_key_ids == ""
    assert settings.policy_min_epoch == 0


def test_policy_settings_read_explicit_env_aliases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _development(monkeypatch)
    monkeypatch.setenv("IBEX_CONTEXT_POLICY_PUBLIC_KEYS", '{"k":"pem"}')
    monkeypatch.setenv("IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE", "/tmp/keys.json")
    monkeypatch.setenv("IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS", " old , new ")
    monkeypatch.setenv("IBEX_CONTEXT_POLICY_MIN_EPOCH", "4")
    settings = ContextSettings()
    assert settings.policy_public_keys == '{"k":"pem"}'
    assert settings.policy_public_keys_file == "/tmp/keys.json"
    assert settings.policy_revoked_key_ids == " old , new "
    assert settings.policy_min_epoch == 4


@pytest.mark.parametrize("value", ["-1", "true", "nan"])
def test_policy_min_epoch_rejects_invalid_env_values(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    _development(monkeypatch)
    monkeypatch.setenv("IBEX_CONTEXT_POLICY_MIN_EPOCH", value)
    with pytest.raises(ValidationError):
        ContextSettings()


def test_policy_min_epoch_rejects_bool_direct_value() -> None:
    with pytest.raises(ValidationError):
        ContextSettings.model_validate(
            {"IBEX_ENV": "development", "IBEX_CONTEXT_POLICY_MIN_EPOCH": True}
        )


def test_secret_fields_stay_redacted_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    _development(monkeypatch)
    monkeypatch.setenv("IBEX_CONTEXT_GRPC_SERVICE_TOKEN", TOKEN)
    monkeypatch.setenv("IBEX_CONTEXT_MEMORY_API_TOKEN", "memory-secret")
    rendered = repr(ContextSettings())
    assert TOKEN not in rendered
    assert "memory-secret" not in rendered


def test_load_process_settings_requires_explicit_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear(monkeypatch)
    with pytest.raises(ValueError, match="IBEX_ENV"):
        require_explicit_environment()
    with pytest.raises(ValueError, match="IBEX_ENV"):
        load_process_settings()
    monkeypatch.setenv("IBEX_ENV", "development")
    assert require_explicit_environment() == "development"
    assert load_process_settings().environment == "development"
    monkeypatch.setenv("IBEX_ENV", "production")
    assert load_process_settings().environment == "production"
    monkeypatch.setenv("IBEX_ENV", " ")
    with pytest.raises(ValueError, match="IBEX_ENV"):
        require_explicit_environment()
