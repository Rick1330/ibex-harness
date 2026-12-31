"""Settings validation for the operator gateway (default-off, fail-closed)."""

from __future__ import annotations

import json
import logging
import pathlib
from uuid import UUID

import pytest

from app.config import Settings, get_settings
from tests.policy_snapshot_support import other_public_key_pem, public_keys_json

ORG = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class _CaptureHandler(logging.Handler):
    """Collect records on the logger itself, without relying on propagation."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _warn_records(settings: Settings) -> list[logging.LogRecord]:
    """Run warn_if_env_defaulted with a handler on app.config, propagation off.

    ``configure_logging`` sets ``app.propagate = False``. ``caplog`` attaches its
    handler to the root logger, so these assertions would silently depend on
    whether another test had reconfigured logging first. The handler sits on the
    logger the code is given, and propagation is forced off for the call, so the
    result is the same in any test order.
    """
    log = logging.getLogger("app.config")
    handler = _CaptureHandler()
    previous_propagate = log.propagate
    log.addHandler(handler)
    log.propagate = False
    try:
        settings.warn_if_env_defaulted(log)
    finally:
        log.removeHandler(handler)
        log.propagate = previous_propagate
    return handler.records


def test_disabled_requires_no_dependencies() -> None:
    settings = Settings(enabled=False)
    assert settings.enabled is False
    assert settings.database_url == ""
    assert settings.protected_profile is False


def test_enabled_requires_database_url() -> None:
    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        Settings(enabled=True)


def test_defaults_are_loopback_and_http() -> None:
    settings = Settings(enabled=False)
    assert settings.host == "127.0.0.1"
    assert settings.port == 8091
    assert settings.resource_url == "http://127.0.0.1:8091/mcp"


def test_protected_profile_requires_redis() -> None:
    with pytest.raises(ValueError, match="REDIS_URL is required"):
        Settings(
            enabled=True,
            env="staging",
            database_url="postgresql+asyncpg://u:p@db/ibex",
            auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
        )


def _production_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "enabled": True,
        "env": "production",
        "database_url": "postgresql+asyncpg://u:p@db/ibex",
        "redis_url": "redis://db:6379/0",
        "resource_url": "https://mcp.example.com/mcp",
        "auth_server_url": "https://auth.example.com",
        # Present so the URL-validation cases reach the URL checks instead of
        # failing on the ADR-0097 §4 client CA requirement.
        "auth_grpc_ca_file": "/etc/ibex/auth-grpc-ca.pem",
        # Protected profiles require PolicySnapshot verification keys (GAP-009).
        "policy_public_keys": public_keys_json(),
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_production_requires_https_public_urls() -> None:
    with pytest.raises(ValueError, match="must use https"):
        _production_settings(resource_url="http://mcp.example.com/mcp")


def test_production_rejects_loopback_host() -> None:
    with pytest.raises(ValueError, match="loopback host"):
        _production_settings(resource_url="https://127.0.0.1/mcp")


def test_production_accepts_public_https() -> None:
    settings = _production_settings(clickhouse_url="http://clickhouse.internal:8123")
    assert settings.protected_profile is True


def test_unknown_transport_setting_is_not_a_config_surface() -> None:
    settings = Settings(enabled=False, transport="stdio", allow_stdio=True)  # type: ignore[call-arg]
    assert not hasattr(settings, "transport")
    assert not hasattr(settings, "allow_stdio")


def test_org_override_map_parses() -> None:
    settings = Settings(enabled=False, rate_limit_org_overrides=f"{ORG}=42")
    assert settings.rate_limit_org_override_map == {ORG: 42}


def test_bad_org_override_rejected_at_construction() -> None:
    with pytest.raises(ValueError, match="expected uuid=rpm"):
        Settings(enabled=False, rate_limit_org_overrides="broken")


def test_enabled_protected_profile_requires_auth_ca() -> None:
    kwargs = {
        "enabled": True,
        "env": "staging",
        "database_url": "postgresql://ibex@postgres/ibex",
        "redis_url": "redis://redis:6379/0",
        "policy_public_keys": public_keys_json(),
    }
    with pytest.raises(ValueError, match="IBEX_AUTH_GRPC_CA_FILE"):
        Settings(**kwargs)
    with pytest.raises(ValueError, match="IBEX_AUTH_GRPC_CA_FILE"):
        Settings(**kwargs, auth_grpc_ca_file="   ")
    Settings(**kwargs, auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem")


def test_unset_env_warns_about_the_relaxed_posture(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IBEX_ENV", raising=False)
    monkeypatch.delenv("IBEX_MCP_OPERATOR_ENV", raising=False)
    settings = Settings(enabled=False)
    assert settings.env == "development"
    assert settings.env_was_explicit is False
    records = _warn_records(settings)
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    assert "IBEX_ENV is not set" in records[0].getMessage()


def test_explicit_env_does_not_warn() -> None:
    settings = Settings(enabled=False, env="development")
    assert settings.env_was_explicit is True
    assert _warn_records(settings) == []


@pytest.mark.parametrize("raw", ["", " ", "\t\n "])
def test_blank_env_is_treated_as_unset(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    # A blank IBEX_ENV counted as explicit: it was coerced to development and
    # suppressed the relaxed-posture warning.
    monkeypatch.delenv("IBEX_ENV", raising=False)
    monkeypatch.delenv("IBEX_MCP_OPERATOR_ENV", raising=False)
    supplied = Settings(enabled=False, env=raw)
    assert supplied.env == "development"
    assert supplied.env_was_explicit is False
    assert len(_warn_records(supplied)) == 1

    monkeypatch.setenv("IBEX_ENV", raw)
    from_env = Settings(enabled=False)
    assert from_env.env == "development"
    assert from_env.env_was_explicit is False
    assert len(_warn_records(from_env)) == 1


def test_allowed_hosts_parse_as_a_comma_separated_list() -> None:
    settings = Settings(enabled=False, allowed_hosts=" a.example , b.example ,")
    assert settings.allowed_host_list == ("a.example", "b.example")
    assert Settings(enabled=False).allowed_origin_list == ()


def _unset_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every name IBEX_ENV can arrive under, so the default applies."""
    monkeypatch.delenv("IBEX_ENV", raising=False)
    monkeypatch.delenv("IBEX_MCP_OPERATOR_ENV", raising=False)


def test_development_cannot_bind_wildcard_when_env_is_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # S11: the default stays development for loopback, but it must not decide the
    # posture for a bind another host can reach. The Dockerfile sets exactly this
    # host, so a bare container without IBEX_ENV now refuses to start.
    _unset_env(monkeypatch)
    with pytest.raises(ValueError, match="IBEX_MCP_OPERATOR_HOST") as exc:
        Settings(host="0.0.0.0")
    assert "IBEX_ENV=staging or production" in str(exc.value)


@pytest.mark.parametrize(
    "host",
    [
        "0.0.0.0",  # the image default: a wildcard bind
        "::",  # IPv6 wildcard
        "[::1]",  # URL form, not a bindable host; uvicorn cannot open it
        "10.0.0.5",
        "2001:db8::1",
        "mcp.internal",
        "mcp.svc.cluster.local",
        "127.example.com",  # lookalike, not a loopback literal
        "localhost.example.com",
        "127.0.0.1.nip.io",
        "",  # empty expands to a wildcard bind in the shell CMD
    ],
)
def test_explicit_development_cannot_bind_an_external_address(host: str) -> None:
    with pytest.raises(ValueError, match="IBEX_MCP_OPERATOR_HOST"):
        Settings(env="development", host=host, enabled=False)


def test_enabled_development_cannot_bind_an_external_address() -> None:
    with pytest.raises(ValueError, match="IBEX_MCP_OPERATOR_HOST"):
        Settings(
            env="development",
            host="0.0.0.0",
            enabled=True,
            database_url="postgresql+asyncpg://u:p@db/ibex",
        )


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "localhost", "localhost.", "::1"])
def test_development_still_binds_loopback(host: str) -> None:
    settings = Settings(env="development", host=host, enabled=False)
    assert settings.env == "development"
    # A validator that quietly rewrote the host would still pass without this.
    assert settings.host == host


def test_loopback_development_keeps_the_relaxation_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The binding rule must not remove the signal the default relies on.
    _unset_env(monkeypatch)
    settings = Settings(host="localhost", enabled=False)
    assert settings.env == "development"
    records = _warn_records(settings)
    assert [record.levelno for record in records] == [logging.WARNING]
    assert "IBEX_ENV is not set" in records[0].getMessage()


def test_staging_enabled_external_bind_requires_dependencies() -> None:
    base: dict[str, object] = {
        "env": "staging",
        "host": "0.0.0.0",
        "enabled": True,
        "database_url": "postgresql+asyncpg://u:p@db/ibex",
        "redis_url": "redis://redis:6379/0",
        "auth_grpc_ca_file": "/etc/ibex/auth-grpc-ca.pem",
        "policy_public_keys": public_keys_json(),
    }
    for field, message in (
        ("database_url", "IBEX_MCP_OPERATOR_DATABASE_URL"),
        ("redis_url", "IBEX_MCP_OPERATOR_REDIS_URL"),
        ("policy_public_keys", "IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS"),
        ("auth_grpc_ca_file", "IBEX_AUTH_GRPC_CA_FILE"),
    ):
        with pytest.raises(ValueError, match=message):
            Settings(**(base | {field: ""}))  # type: ignore[arg-type]
    settings = Settings(**base)  # type: ignore[arg-type]
    assert settings.host == "0.0.0.0"


def test_protected_profile_requires_policy_snapshot_keys() -> None:
    base: dict[str, object] = {
        "enabled": True,
        "env": "staging",
        "host": "127.0.0.1",
        "database_url": "postgresql+asyncpg://u:p@db/ibex",
        "redis_url": "redis://redis:6379/0",
        "auth_grpc_ca_file": "/etc/ibex/auth-grpc-ca.pem",
    }
    with pytest.raises(ValueError, match="POLICY_PUBLIC_KEYS is required in protected"):
        Settings(**base)  # type: ignore[arg-type]
    settings = Settings(**base, policy_public_keys=public_keys_json())
    assert settings.protected_profile is True


def test_policy_key_configuration_is_validated_at_construction() -> None:
    with pytest.raises(ValueError, match="key set is not valid JSON"):
        Settings(enabled=False, policy_public_keys="{not json")
    with pytest.raises(ValueError, match="must be a JSON object"):
        Settings(enabled=False, policy_public_keys="[]")
    with pytest.raises(ValueError, match="is invalid"):
        Settings(enabled=False, policy_public_keys='{"v1": "not-a-pem"}')
    with pytest.raises(ValueError, match="REVOKED_KEY_IDS requires"):
        Settings(enabled=False, policy_revoked_key_ids="v1")
    with pytest.raises(
        ValueError,
        match="IBEX_MCP_OPERATOR_POLICY_MIN_EPOCH requires IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS",
    ):
        Settings(enabled=False, policy_min_epoch=1)
    with pytest.raises(ValueError):
        Settings(enabled=False, policy_min_epoch=-1)
    with pytest.raises(ValueError, match="integer"):
        Settings(enabled=False, policy_min_epoch=True)
    with pytest.raises(ValueError, match="out of range"):
        Settings(enabled=False, policy_min_epoch=1 << 60)
    valid = Settings(
        enabled=False,
        policy_public_keys=public_keys_json(),
        policy_revoked_key_ids=" v1 , v1 , ",
        policy_min_epoch=3,
    )
    assert valid.policy_revoked_key_id_list == ("v1",)
    assert valid.policy_min_epoch == 3


def test_policy_min_epoch_requires_keys_even_when_enabled_and_keeps_revoked_precedence() -> None:
    # Revoked-without-keys keeps precedence over min-epoch-without-keys.
    with pytest.raises(ValueError, match="REVOKED_KEY_IDS requires"):
        Settings(enabled=False, policy_revoked_key_ids="v1", policy_min_epoch=2)
    # An enabled development gateway must not accept min_epoch>0 without keys.
    with pytest.raises(
        ValueError,
        match="IBEX_MCP_OPERATOR_POLICY_MIN_EPOCH requires IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS",
    ):
        Settings(
            enabled=True,
            env="development",
            host="127.0.0.1",
            database_url="postgresql+asyncpg://u:p@db/ibex",
            policy_min_epoch=1,
        )


def test_policy_key_set_accepts_a_second_key_and_rejects_duplicate_ids() -> None:
    keys = json.dumps({"v1": other_public_key_pem(), "v2": other_public_key_pem()})
    settings = Settings(enabled=False, policy_public_keys=keys)
    assert settings.policy_public_keys == keys
    duplicate = json.dumps(
        {"v1": other_public_key_pem(), " v1 ": other_public_key_pem()}
    )
    with pytest.raises(ValueError, match="duplicate policy snapshot key id"):
        Settings(enabled=False, policy_public_keys=duplicate)


def test_development_enabled_keeps_the_bitmap_fallback_without_policy_keys() -> None:
    settings = Settings(
        enabled=True,
        env="development",
        database_url="postgresql+asyncpg://u:p@db/ibex",
        host="127.0.0.1",
    )
    assert settings.policy_public_keys == ""
    assert settings.protected_profile is False


def test_disabled_staging_external_bind_allows_no_dependencies() -> None:
    settings = Settings(env="staging", host="0.0.0.0", enabled=False)
    assert settings.host == "0.0.0.0"
    assert settings.database_url == ""
    assert settings.redis_url == ""


def test_image_cmd_requires_the_bind_host_to_be_set() -> None:
    # Unset must fail in the launcher: an empty --host expands to a wildcard
    # bind, which would bypass the posture rule the settings object enforces.
    service = pathlib.Path(__file__).resolve().parents[1]
    dockerfile = (service / "Dockerfile").read_text(encoding="utf-8")
    assert "${IBEX_MCP_OPERATOR_HOST:?" in dockerfile
    assert "IBEX_MCP_OPERATOR_HOST=0.0.0.0" in dockerfile


def test_startup_refuses_wildcard_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _unset_env(monkeypatch)
    monkeypatch.setenv("IBEX_MCP_OPERATOR_HOST", "0.0.0.0")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="IBEX_MCP_OPERATOR_HOST"):
        get_settings()


@pytest.mark.parametrize("raw", ["dev", "prod", "stg", "productionn", "test", "qa"])
def test_invalid_env_is_rejected_at_construction(raw: str) -> None:
    with pytest.raises(ValueError, match="must be development, staging, or production"):
        Settings(enabled=False, env=raw)


def test_invalid_env_cannot_bypass_the_bind_guard() -> None:
    with pytest.raises(ValueError, match="must be development, staging, or production"):
        Settings(
            env="prod",
            host="0.0.0.0",
            enabled=True,
            database_url="postgresql+asyncpg://u:p@db/ibex",
            redis_url="redis://redis:6379/0",
            auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
        )


@pytest.mark.parametrize("name", ["IBEX_ENV", "IBEX_MCP_OPERATOR_ENV"])
def test_startup_rejects_invalid_env_alias(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    _unset_env(monkeypatch)
    monkeypatch.setenv(name, "prod")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="must be development, staging, or production"):
        get_settings()


def test_env_normalization_still_applies_the_bind_guard_and_profile() -> None:
    with pytest.raises(ValueError, match="IBEX_MCP_OPERATOR_HOST"):
        Settings(env=" DEVELOPMENT ", host="0.0.0.0", enabled=False)
    settings = Settings(enabled=False, env=" Production ", host="127.0.0.1")
    assert settings.env == "production"
    assert settings.protected_profile is True


def test_body_cap_and_docs_url_defaults() -> None:
    settings = Settings(enabled=False)
    assert settings.max_request_body_bytes == 16_384
    assert settings.docs_base_url == "https://docs.ibexharness.com"


def test_body_cap_and_docs_url_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_MCP_OPERATOR_MAX_REQUEST_BODY_BYTES", "2048")
    monkeypatch.setenv("IBEX_MCP_OPERATOR_DOCS_BASE_URL", "https://docs.example.test")
    settings = Settings(enabled=False)
    assert settings.max_request_body_bytes == 2048
    assert settings.docs_base_url == "https://docs.example.test"


@pytest.mark.parametrize("raw", ["0", "-1", "not-an-int"])
def test_body_cap_must_be_a_positive_integer(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv("IBEX_MCP_OPERATOR_MAX_REQUEST_BODY_BYTES", raw)
    with pytest.raises(ValueError):
        Settings(enabled=False)
