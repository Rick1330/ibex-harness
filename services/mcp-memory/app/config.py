"""Environment-backed MCP service configuration (IBEX_MCP_* + IBEX_AUTH_GRPC_ADDR)."""

from __future__ import annotations

import ipaddress
import logging
from functools import lru_cache
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.ratelimit import parse_org_rpm_overrides

TRANSPORT_HTTP = "streamable_http"
TRANSPORT_STDIO = "stdio"
_ALLOWED_TRANSPORTS = frozenset({TRANSPORT_HTTP, TRANSPORT_STDIO})
_LOOPBACK_DNS = frozenset({"localhost"})
_ALLOWED_ENVS = frozenset({"development", "staging", "production"})

# An unset IBEX_ENV is a silent posture decision: `env` falls back to
# development, which disables DNS-rebinding protection for the test hosts,
# accepts loopback discovery URLs, and drops the AuthService CA requirement. The
# fallback is kept (every local run and the whole unit suite start without the
# variable, and a refusal would turn a documented default into an outage); what
# was missing is the signal, so startup logs it once at WARNING.
_ENV_FALLBACK_WARNING = (
    "IBEX_ENV is not set; falling back to 'development'. This relaxes three "
    "controls: DNS-rebinding protection is disabled (test hosts are accepted), "
    "loopback discovery URLs are allowed, and no AuthService CA is required, so "
    "the gRPC connection may be plaintext. Set IBEX_ENV=staging or production "
    "for anything another host can reach."
)


# Every name a blank IBEX_ENV can arrive under: the field name through
# ``populate_by_name``, and the two aliases. A blank value used to be coerced to
# ``development`` by ``_check_env`` while still counting as explicit, so the
# relaxed-posture warning never fired.
_ENV_INPUT_KEYS = frozenset({"env", "IBEX_ENV", "IBEX_MCP_ENV"})


def parse_name_list(raw: str) -> tuple[str, ...]:
    """Split a comma-separated allow-list, dropping blanks and keeping order."""
    return tuple(part.strip() for part in raw.split(",") if part.strip())


class Settings(BaseSettings):
    """MCP skeleton settings. Secrets are never logged by callers."""

    model_config = SettingsConfigDict(
        env_prefix="IBEX_MCP_",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    env: str = Field(
        default="development",
        validation_alias=AliasChoices("IBEX_ENV", "IBEX_MCP_ENV"),
    )
    transport: str = Field(default=TRANSPORT_HTTP)
    allow_stdio: bool = Field(default=False)
    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8090, ge=1, le=65535)
    max_request_body_bytes: int = Field(
        default=131_072,
        ge=1,
        description="Maximum whole HTTP request body size in bytes (IBEX_MCP_MAX_REQUEST_BODY_BYTES)",
    )
    docs_base_url: str = Field(
        default="https://docs.ibexharness.com",
        description="Base URL used for error docs_url links (IBEX_MCP_DOCS_BASE_URL)",
    )
    resource_url: str = Field(default="http://127.0.0.1:8090/mcp")
    auth_server_url: str = Field(default="http://127.0.0.1:8080")
    auth_grpc_addr: str = Field(
        default="127.0.0.1:9091",
        validation_alias=AliasChoices("IBEX_AUTH_GRPC_ADDR", "IBEX_MCP_AUTH_GRPC_ADDR"),
    )
    auth_grpc_ca_file: str | None = Field(
        default=None,
        validation_alias="IBEX_AUTH_GRPC_CA_FILE",
        description="CA bundle PEM used to verify AuthService gRPC TLS (ADR-0097 §4); "
        "unset keeps the trust-gated plaintext dial",
    )
    auth_timeout_ms: int = Field(default=50, ge=1, le=5000)
    clickhouse_url: str = Field(default="")
    audit_queue_size: int = Field(default=1024, ge=1, le=100_000)
    # Memory HTTP for 3.5.E.2 tools (search/write). Empty → tool calls fail closed.
    memory_http_url: str = Field(
        default="",
        validation_alias=AliasChoices("IBEX_MEMORY_HTTP_URL", "IBEX_MCP_MEMORY_HTTP_URL"),
    )
    memory_timeout_ms: int = Field(
        default=5000,
        ge=1,
        le=60_000,
        validation_alias=AliasChoices("IBEX_MCP_MEMORY_TIMEOUT_MS", "IBEX_MEMORY_TIMEOUT_MS"),
    )
    redis_url: str = Field(
        default="",
        validation_alias=AliasChoices("IBEX_MCP_REDIS_URL", "REDIS_URL"),
    )
    rate_limit_rpm: int = Field(default=120, ge=1, le=1_000_000)
    rate_limit_org_overrides: str = Field(default="")
    # P1-14: with DNS-rebinding protection on and an empty allow-list the SDK
    # rejects every request with 421. Outside development the profile needs an
    # explicit list, so there is a supported way to run protected without
    # opening the check. Entries are Host-header values: `mcp.example.com` for
    # the default port, `mcp.example.com:8443` for an explicit one (the SDK also
    # accepts a `host:*` wildcard-port form).
    #
    # The default stays empty outside development on purpose: an unconfigured
    # protected deployment rejects every request, which is the fail-closed
    # posture this service had before. It is undeployable by design until the
    # operator lists a host, and that is recorded, not a bug.
    allowed_hosts: str = Field(
        default="",
        validation_alias=AliasChoices("IBEX_MCP_ALLOWED_HOSTS", "IBEX_MCP_ALLOWED_HOSTS_CSV"),
        description="Comma-separated Host allow-list for DNS-rebinding protection",
    )
    allowed_origins: str = Field(
        default="",
        validation_alias=AliasChoices("IBEX_MCP_ALLOWED_ORIGINS", "IBEX_MCP_ALLOWED_ORIGINS_CSV"),
        description="Comma-separated Origin allow-list for DNS-rebinding protection",
    )

    @property
    def rate_limit_org_override_map(self) -> dict[UUID, int]:
        return parse_org_rpm_overrides(self.rate_limit_org_overrides)

    @property
    def allowed_host_list(self) -> tuple[str, ...]:
        return parse_name_list(self.allowed_hosts)

    @property
    def allowed_origin_list(self) -> tuple[str, ...]:
        return parse_name_list(self.allowed_origins)

    @property
    def env_was_explicit(self) -> bool:
        """True when IBEX_ENV was supplied rather than defaulted."""
        return "env" in self.model_fields_set

    def warn_if_env_defaulted(self, log: logging.Logger) -> None:
        """Log the relaxed posture once when IBEX_ENV was not supplied."""
        if not self.env_was_explicit:
            log.warning(_ENV_FALLBACK_WARNING)

    @field_validator("transport")
    @classmethod
    def _check_transport(cls, value: str) -> str:
        stripped = value.strip().lower()
        if stripped not in _ALLOWED_TRANSPORTS:
            raise ValueError("IBEX_MCP_TRANSPORT must be streamable_http or stdio")
        return stripped

    @model_validator(mode="before")
    @classmethod
    def _drop_blank_env(cls, data: object) -> object:
        """Treat a blank IBEX_ENV as unset, so the default and its warning apply."""
        if not isinstance(data, dict):
            return data
        blank = {
            key
            for key in _ENV_INPUT_KEYS
            if isinstance(data.get(key), str) and not data[key].strip()
        }
        if not blank:
            return data
        return {key: value for key, value in data.items() if key not in blank}

    @field_validator("env")
    @classmethod
    def _check_env(cls, value: str) -> str:
        normalized = value.strip().lower() or "development"
        if normalized not in _ALLOWED_ENVS:
            raise ValueError(
                "IBEX_ENV (or IBEX_MCP_ENV) must be development, staging, or production"
            )
        return normalized

    @field_validator("rate_limit_org_overrides")
    @classmethod
    def _check_org_overrides(cls, value: str) -> str:
        parse_org_rpm_overrides(value)
        return value

    @model_validator(mode="after")
    def _check_discovery_urls(self) -> Settings:
        """Production must advertise non-loopback HTTPS discovery URLs."""
        self._check_protected_dependencies()
        self._reject_development_on_external_bind()
        if self.env != "production":
            return self
        self._require_public_https("IBEX_MCP_RESOURCE_URL", self.resource_url)
        self._require_public_https("IBEX_MCP_AUTH_SERVER_URL", self.auth_server_url)
        # Empty memory URL remains allowed (tools fail closed); non-empty must be public HTTPS.
        if self.memory_http_url.strip():
            self._require_public_https("IBEX_MEMORY_HTTP_URL", self.memory_http_url)
        return self

    def _check_protected_dependencies(self) -> None:
        if self.env in {"staging", "production"} and not self.redis_url.strip():
            raise ValueError("IBEX_MCP_REDIS_URL is required in protected profiles")
        _require_auth_ca_outside_development(self.env, self.auth_grpc_ca_file)

    @staticmethod
    def _require_public_https(name: str, value: str) -> None:
        parts = urlsplit(value.strip())
        host = (parts.hostname or "").lower().rstrip(".")
        if parts.scheme.lower() != "https":
            raise ValueError(f"{name} must use https in production")
        if not host or _is_loopback_host(host):
            raise ValueError(f"{name} must not use a loopback host in production")

    def _reject_development_on_external_bind(self) -> None:
        """Refuse a development posture on a bind another host can reach (S11).

        The default IBEX_ENV keeps local runs and the unit suite working, but the
        HTTP bind is the one setting that decides whether the relaxed controls
        are reachable from off-host: test hosts, loopback discovery URLs and an
        unverified AuthService channel. Loopback stays allowed in development;
        anything else must name a protected profile.
        """
        if self.transport != TRANSPORT_HTTP or self.env != "development":
            return
        if _is_loopback_host(self.host):
            return
        raise ValueError(
            f"IBEX_MCP_HOST={self.host!r} is reachable beyond loopback, so "
            "streamable HTTP cannot run with IBEX_ENV=development; set "
            "IBEX_ENV=staging or production (with IBEX_MCP_REDIS_URL and "
            "IBEX_AUTH_GRPC_CA_FILE), or bind 127.0.0.1, ::1 or localhost"
        )

    def validate_transport_policy(self) -> None:
        """Refuse stdio unless explicitly enabled and not production."""
        if self.transport != TRANSPORT_STDIO:
            return
        if self.env == "production":
            raise ValueError("stdio MCP transport is forbidden when IBEX_ENV=production")
        if not self.allow_stdio:
            raise ValueError("stdio MCP transport requires IBEX_MCP_ALLOW_STDIO=true")


def _require_auth_ca_outside_development(environment: str, ca_file: str | None) -> None:
    """Outside development the AuthService CA is mandatory (ADR-0097 §4)."""
    if environment == "development":
        return
    if not (ca_file or "").strip():
        raise ValueError(
            "IBEX_AUTH_GRPC_CA_FILE is required outside development; "
            "plaintext AuthService connections are not allowed"
        )


def _is_loopback_host(host: str) -> bool:
    """True for localhost DNS and any loopback IPv4/IPv6 literal (incl. 127.0.0.2)."""
    normalized = host.lower().rstrip(".")
    if normalized in _LOOPBACK_DNS:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_transport_policy()
    return settings
