"""Config and transport gating tests."""

from __future__ import annotations

import logging
import pathlib

import pytest

from app.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _clear_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    # A protected profile requires the AuthService client CA (ADR-0097 §4).
    # Provide it by default so unrelated assertions reach their own checks;
    # the CA-specific test deletes it explicitly.
    monkeypatch.setenv("IBEX_AUTH_GRPC_CA_FILE", "/etc/ibex/auth-grpc-ca.pem")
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


def test_default_transport_http() -> None:
    s = Settings()
    assert s.transport == "streamable_http"
    s.validate_transport_policy()


def test_stdio_requires_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("IBEX_MCP_ALLOW_STDIO", "false")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="ALLOW_STDIO"):
        get_settings()


def test_stdio_forbidden_in_production() -> None:
    # Build a production-valid profile first, then exercise the transport policy
    # itself: through get_settings() an earlier rule (HTTPS discovery URL, Redis)
    # raises first and a loose `match=` would pass for the wrong reason.
    settings = Settings(
        env="production",
        transport="stdio",
        allow_stdio=True,
        resource_url="https://mcp.example.com/mcp",
        auth_server_url="https://auth.example.com",
        redis_url="redis://redis.example.com:6379/0",
    )
    with pytest.raises(ValueError, match="stdio MCP transport is forbidden"):
        settings.validate_transport_policy()


def test_stdio_allowed_in_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "development")
    monkeypatch.setenv("IBEX_MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("IBEX_MCP_ALLOW_STDIO", "true")
    get_settings.cache_clear()
    s = get_settings()
    assert s.transport == "stdio"


def test_production_rejects_loopback_resource_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "http://127.0.0.1:8090/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://auth.example.com")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="https"):
        get_settings()


def test_production_rejects_loopback_auth_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "https://mcp.example.com/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://localhost:8080")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "redis://redis.example.com:6379/0")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="loopback"):
        get_settings()


def test_production_accepts_public_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "https://mcp.example.com/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://auth.example.com")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "redis://redis.example.com:6379/0")
    get_settings.cache_clear()
    s = get_settings()
    assert s.resource_url.startswith("https://")
    assert s.auth_server_url.startswith("https://")
    assert s.memory_http_url == ""


def test_production_allows_empty_memory_http_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "https://mcp.example.com/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://auth.example.com")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "redis://redis.example.com:6379/0")
    monkeypatch.setenv("IBEX_MEMORY_HTTP_URL", "")
    get_settings.cache_clear()
    assert get_settings().memory_http_url == ""


def test_production_rejects_insecure_memory_http_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "https://mcp.example.com/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://auth.example.com")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "redis://redis.example.com:6379/0")
    monkeypatch.setenv("IBEX_MEMORY_HTTP_URL", "http://memory.example.com")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="IBEX_MEMORY_HTTP_URL"):
        get_settings()


def test_production_rejects_loopback_memory_http_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "https://mcp.example.com/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://auth.example.com")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "redis://redis.example.com:6379/0")
    monkeypatch.setenv("IBEX_MEMORY_HTTP_URL", "https://127.0.0.1:8080")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="loopback"):
        get_settings()


def test_production_accepts_public_memory_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "https://mcp.example.com/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://auth.example.com")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "redis://redis.example.com:6379/0")
    monkeypatch.setenv("IBEX_MEMORY_HTTP_URL", "https://memory.example.com")
    get_settings.cache_clear()
    assert get_settings().memory_http_url == "https://memory.example.com"


def test_protected_profile_requires_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "staging")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="REDIS_URL"):
        get_settings()


def test_production_rejects_loopback_ipv4_range(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "https://127.0.0.2/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://auth.example.com")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "redis://redis.example.com:6379/0")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="loopback"):
        get_settings()


def test_production_rejects_localhost_trailing_dot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_ENV", "production")
    monkeypatch.setenv("IBEX_MCP_RESOURCE_URL", "https://mcp.example.com/mcp")
    monkeypatch.setenv("IBEX_MCP_AUTH_SERVER_URL", "https://localhost./")
    monkeypatch.setenv("IBEX_MCP_REDIS_URL", "redis://redis.example.com:6379/0")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="loopback"):
        get_settings()


def test_protected_profile_requires_auth_ca(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IBEX_AUTH_GRPC_CA_FILE", raising=False)
    with pytest.raises(ValueError, match="IBEX_AUTH_GRPC_CA_FILE"):
        Settings(env="staging", redis_url="redis://redis:6379/0")
    with pytest.raises(ValueError, match="IBEX_AUTH_GRPC_CA_FILE"):
        Settings(env="staging", redis_url="redis://redis:6379/0", auth_grpc_ca_file="   ")
    Settings(env="development")
    Settings(
        env="staging",
        redis_url="redis://redis:6379/0",
        auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
    )


def test_unset_env_warns_about_the_relaxed_posture(monkeypatch: pytest.MonkeyPatch) -> None:
    # P1-14/S11: an unset IBEX_ENV silently selects development. The default
    # stays, but the relaxation has to be visible in the first log lines.
    monkeypatch.delenv("IBEX_ENV", raising=False)
    monkeypatch.delenv("IBEX_MCP_ENV", raising=False)
    settings = Settings()
    assert settings.env == "development"
    assert settings.env_was_explicit is False
    records = _warn_records(settings)
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    message = records[0].getMessage()
    assert "IBEX_ENV is not set" in message
    assert "DNS-rebinding" in message


def test_explicit_env_does_not_warn() -> None:
    settings = Settings(env="development")
    assert settings.env_was_explicit is True
    assert _warn_records(settings) == []


@pytest.mark.parametrize("raw", ["", " ", "\t\n "])
def test_blank_env_is_treated_as_unset(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    # A blank IBEX_ENV counted as explicit: it was coerced to development and
    # suppressed the relaxed-posture warning, so the operator saw a
    # protected-looking setting that did nothing.
    monkeypatch.delenv("IBEX_ENV", raising=False)
    monkeypatch.delenv("IBEX_MCP_ENV", raising=False)
    supplied = Settings(env=raw)
    assert supplied.env == "development"
    assert supplied.env_was_explicit is False
    assert len(_warn_records(supplied)) == 1

    monkeypatch.setenv("IBEX_ENV", raw)
    from_env = Settings()
    assert from_env.env == "development"
    assert from_env.env_was_explicit is False
    assert len(_warn_records(from_env)) == 1


def test_allowed_hosts_parse_as_a_comma_separated_list() -> None:
    settings = Settings(allowed_hosts=" mcp.example.com , mcp.example.com:8443 ,")
    assert settings.allowed_host_list == ("mcp.example.com", "mcp.example.com:8443")
    assert Settings().allowed_host_list == ()
    assert Settings(allowed_origins="https://console.example.com").allowed_origin_list == (
        "https://console.example.com",
    )


def _clear_allowlist_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove all allow-list env names so a canonical value cannot mask a CSV alias."""
    for name in (
        "IBEX_MCP_ALLOWED_HOSTS",
        "IBEX_MCP_ALLOWED_HOSTS_CSV",
        "IBEX_MCP_ALLOWED_ORIGINS",
        "IBEX_MCP_ALLOWED_ORIGINS_CSV",
    ):
        monkeypatch.delenv(name, raising=False)


def test_allowed_hosts_canonical_and_origins_csv_read_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_allowlist_env(monkeypatch)
    monkeypatch.setenv("IBEX_MCP_ALLOWED_HOSTS", " mcp.example.com , mcp.example.com:8443 ,")
    monkeypatch.setenv(
        "IBEX_MCP_ALLOWED_ORIGINS_CSV",
        "https://console.example.com, https://console.example.com:8443 ",
    )
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.allowed_host_list == ("mcp.example.com", "mcp.example.com:8443")
    assert settings.allowed_origin_list == (
        "https://console.example.com",
        "https://console.example.com:8443",
    )


def test_allowed_hosts_csv_and_origins_canonical_read_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_allowlist_env(monkeypatch)
    monkeypatch.setenv("IBEX_MCP_ALLOWED_HOSTS_CSV", " mcp.internal , mcp.internal:9443 ")
    monkeypatch.setenv("IBEX_MCP_ALLOWED_ORIGINS", "https://admin.example.com")
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.allowed_host_list == ("mcp.internal", "mcp.internal:9443")
    assert settings.allowed_origin_list == ("https://admin.example.com",)


def _unset_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every name IBEX_ENV can arrive under, so the default applies."""
    monkeypatch.delenv("IBEX_ENV", raising=False)
    monkeypatch.delenv("IBEX_MCP_ENV", raising=False)


def test_development_cannot_bind_wildcard_when_env_is_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # S11: the default stays development for loopback, but it must not decide the
    # posture for a bind another host can reach. The Dockerfile sets exactly this
    # host, so a bare container without IBEX_ENV now refuses to start.
    _unset_env(monkeypatch)
    with pytest.raises(ValueError, match="IBEX_MCP_HOST") as exc:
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
    with pytest.raises(ValueError, match="IBEX_MCP_HOST"):
        Settings(env="development", host=host)


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "localhost", "localhost.", "::1"])
def test_development_still_binds_loopback(host: str) -> None:
    settings = Settings(env="development", host=host)
    assert settings.env == "development"
    # A validator that quietly rewrote the host would still pass without this.
    assert settings.host == host


def test_loopback_development_keeps_the_relaxation_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The binding rule must not remove the signal the default relies on.
    _unset_env(monkeypatch)
    settings = Settings(host="localhost")
    assert settings.env == "development"
    records = _warn_records(settings)
    assert [record.levelno for record in records] == [logging.WARNING]
    assert "IBEX_ENV is not set" in records[0].getMessage()


def test_staging_binds_externally_with_its_dependencies() -> None:
    settings = Settings(
        env="staging",
        host="0.0.0.0",
        redis_url="redis://redis:6379/0",
        auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
    )
    assert settings.env == "staging"
    assert settings.host == "0.0.0.0"


def test_staging_external_bind_still_requires_its_dependencies() -> None:
    # Pin the dependency empty: the check reads redis_url, so an ambient
    # IBEX_MCP_REDIS_URL in the environment (as CI exports) would satisfy it and
    # the test would pass for the wrong reason.
    with pytest.raises(ValueError, match="IBEX_MCP_REDIS_URL"):
        Settings(
            env="staging",
            host="0.0.0.0",
            redis_url="",
            auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
        )


def test_stdio_ignores_the_http_bind_host() -> None:
    # stdio has no HTTP bind, so the host field cannot make it reachable.
    settings = Settings(env="development", transport="stdio", allow_stdio=True, host="0.0.0.0")
    assert settings.transport == "stdio"
    settings.validate_transport_policy()


def test_image_entrypoint_requires_the_bind_host_to_be_set() -> None:
    # Unset must fail in the launcher: an empty --host expands to a wildcard
    # bind, which would bypass the posture rule the settings object enforces.
    service = pathlib.Path(__file__).resolve().parents[1]
    entrypoint = (service / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "${IBEX_MCP_HOST:?" in entrypoint
    assert "exec uvicorn" in entrypoint
    dockerfile = (service / "Dockerfile").read_text(encoding="utf-8")
    assert "IBEX_MCP_HOST=0.0.0.0" in dockerfile
    assert 'CMD ["/usr/local/bin/mcp-memory-entrypoint"]' in dockerfile


def test_startup_refuses_wildcard_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _unset_env(monkeypatch)
    monkeypatch.setenv("IBEX_MCP_HOST", "0.0.0.0")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="IBEX_MCP_HOST"):
        get_settings()


@pytest.mark.parametrize("raw", ["dev", "prod", "stg", "productionn", "test", "qa"])
def test_invalid_env_is_rejected_at_construction(raw: str) -> None:
    with pytest.raises(ValueError, match="must be development, staging, or production"):
        Settings(env=raw)


def test_invalid_env_cannot_bypass_the_bind_guard() -> None:
    with pytest.raises(ValueError, match="must be development, staging, or production"):
        Settings(
            env="prod",
            host="0.0.0.0",
            redis_url="redis://redis:6379/0",
            auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
        )


@pytest.mark.parametrize("name", ["IBEX_ENV", "IBEX_MCP_ENV"])
def test_startup_rejects_invalid_env_alias(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    _unset_env(monkeypatch)
    monkeypatch.setenv(name, "prod")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="must be development, staging, or production"):
        get_settings()


def test_env_normalization_still_applies_the_bind_guard_and_profiles() -> None:
    with pytest.raises(ValueError, match="IBEX_MCP_HOST"):
        Settings(env=" DEVELOPMENT ", host="0.0.0.0")
    settings = Settings(
        env=" Staging ",
        redis_url="redis://redis:6379/0",
        auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
    )
    assert settings.env == "staging"


def test_body_cap_and_docs_url_defaults() -> None:
    settings = Settings()
    assert settings.max_request_body_bytes == 131_072
    assert settings.docs_base_url == "https://docs.ibexharness.com"


def test_body_cap_and_docs_url_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_MCP_MAX_REQUEST_BODY_BYTES", "4096")
    monkeypatch.setenv("IBEX_MCP_DOCS_BASE_URL", "https://docs.example.test")
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.max_request_body_bytes == 4096
    assert settings.docs_base_url == "https://docs.example.test"


@pytest.mark.parametrize("raw", ["0", "-1", "not-an-int"])
def test_body_cap_must_be_a_positive_integer(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv("IBEX_MCP_MAX_REQUEST_BODY_BYTES", raw)
    get_settings.cache_clear()
    with pytest.raises(ValueError):
        Settings()
