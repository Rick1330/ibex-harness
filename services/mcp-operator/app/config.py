"""Environment-backed configuration for the read-only MCP operator gateway.

``IBEX_ENV`` defaults to ``development`` for loopback local runs; a
non-loopback bind refuses development. The gateway is default-off and serves
only probes and metrics until ``IBEX_MCP_OPERATOR_ENABLED=true``, with no
database, Redis, or public-URL dependency.
"""

from __future__ import annotations

import ipaddress
import logging
from functools import lru_cache
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.policy_jcs import MAX_SAFE_INTEGER
from app.policy_snapshot import build_policy_snapshot_verifier
from app.ratelimit import parse_org_rpm_overrides

_LOOPBACK_DNS = frozenset({"localhost"})
_PROTECTED_ENVS = frozenset({"staging", "production"})
_ALLOWED_ENVS = _PROTECTED_ENVS | {"development"}

# Same reasoning as services/mcp-memory/app/config.py: the default is kept
# because every local run and the unit suite start without IBEX_ENV, and what
# was missing is the signal that the posture relaxed.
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
_ENV_INPUT_KEYS = frozenset({"env", "IBEX_ENV", "IBEX_MCP_OPERATOR_ENV"})


def parse_name_list(raw: str) -> tuple[str, ...]:
    """Split a comma-separated allow-list, dropping blanks and keeping order."""
    return tuple(part.strip() for part in raw.split(",") if part.strip())


class Settings(BaseSettings):
    """MCP operator gateway settings. Secrets are never logged by callers."""

    model_config = SettingsConfigDict(
        env_prefix="IBEX_MCP_OPERATOR_",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    env: str = Field(
        default="development",
        validation_alias=AliasChoices("IBEX_ENV", "IBEX_MCP_OPERATOR_ENV"),
    )
    enabled: bool = Field(default=False)
    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8091, ge=1, le=65535)
    max_request_body_bytes: int = Field(
        default=16_384,
        ge=1,
        description=(
            "Maximum whole HTTP request body size in bytes "
            "(IBEX_MCP_OPERATOR_MAX_REQUEST_BODY_BYTES)"
        ),
    )
    docs_base_url: str = Field(
        default="https://docs.ibexharness.com",
        description="Base URL used for error docs_url links (IBEX_MCP_OPERATOR_DOCS_BASE_URL)",
    )
    resource_url: str = Field(default="http://127.0.0.1:8091/mcp")
    auth_server_url: str = Field(default="http://127.0.0.1:8080")
    auth_grpc_addr: str = Field(
        default="127.0.0.1:9091",
        validation_alias=AliasChoices("IBEX_AUTH_GRPC_ADDR", "IBEX_MCP_OPERATOR_AUTH_GRPC_ADDR"),
    )
    auth_grpc_ca_file: str | None = Field(
        default=None,
        validation_alias="IBEX_AUTH_GRPC_CA_FILE",
        description="CA bundle PEM used to verify AuthService gRPC TLS (ADR-0097 §4); "
        "unset keeps the trust-gated plaintext dial",
    )
    auth_timeout_ms: int = Field(default=50, ge=1, le=5000)
    database_url: str = Field(
        default="",
        validation_alias=AliasChoices("IBEX_MCP_OPERATOR_DATABASE_URL", "IBEX_DATABASE_URL"),
    )
    redis_url: str = Field(
        default="",
        validation_alias=AliasChoices("IBEX_MCP_OPERATOR_REDIS_URL", "REDIS_URL"),
    )
    rate_limit_rpm: int = Field(default=120, ge=1, le=1_000_000)
    rate_limit_org_overrides: str = Field(default="")
    # P1-14: extra Host/Origin values for DNS-rebinding protection. The gateway
    # already derives its own host from resource_url; this list adds aliases an
    # operator reaches it by (a second DNS name, an IPv6 literal, a port the
    # proxy preserves). It defaults to empty, and the derived host is what makes
    # a configured deployment work.
    allowed_hosts: str = Field(
        default="",
        validation_alias=AliasChoices("IBEX_MCP_ALLOWED_HOSTS", "IBEX_MCP_OPERATOR_ALLOWED_HOSTS"),
        description="Comma-separated extra Host values for DNS-rebinding protection",
    )
    allowed_origins: str = Field(
        default="",
        validation_alias=AliasChoices(
            "IBEX_MCP_ALLOWED_ORIGINS", "IBEX_MCP_OPERATOR_ALLOWED_ORIGINS"
        ),
        description="Comma-separated Origin values for DNS-rebinding protection",
    )
    clickhouse_url: str = Field(default="")
    audit_queue_size: int = Field(default=1024, ge=1, le=100_000)
    # GAP-009 PolicySnapshot evaluation. Empty keys keep the development bitmap
    # fallback; protected profiles require the key set when enabled.
    policy_public_keys: str = Field(
        default="",
        description="JSON object mapping policy-signing key ids to PEM RSA public keys "
        "from AuthService (IBEX_AUTH_POLICY_SIGNING_KEY_PEM)",
    )
    policy_revoked_key_ids: str = Field(
        default="",
        description="Comma-separated policy-signing key ids rejected even while present "
        "in policy_public_keys; requires policy_public_keys",
    )
    policy_min_epoch: int = Field(default=0, ge=0)
    otel_endpoint: str = Field(
        default="",
        validation_alias=AliasChoices(
            "IBEX_OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_ENDPOINT"
        ),
    )

    @property
    def rate_limit_org_override_map(self) -> dict[UUID, int]:
        return parse_org_rpm_overrides(self.rate_limit_org_overrides)

    @property
    def policy_revoked_key_id_list(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(parse_name_list(self.policy_revoked_key_ids)))

    @property
    def protected_profile(self) -> bool:
        return self.env in _PROTECTED_ENVS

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
                "IBEX_ENV (or IBEX_MCP_OPERATOR_ENV) must be development, staging, or production"
            )
        return normalized

    @field_validator("rate_limit_org_overrides")
    @classmethod
    def _check_org_overrides(cls, value: str) -> str:
        parse_org_rpm_overrides(value)
        return value

    @field_validator("policy_min_epoch", mode="before")
    @classmethod
    def _reject_bool_policy_min_epoch(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("IBEX_MCP_OPERATOR_POLICY_MIN_EPOCH must be an integer >= 0")
        return value

    @field_validator("policy_min_epoch")
    @classmethod
    def _check_policy_min_epoch_range(cls, value: int) -> int:
        if value > MAX_SAFE_INTEGER:
            raise ValueError("IBEX_MCP_OPERATOR_POLICY_MIN_EPOCH is out of range")
        return value

    @model_validator(mode="after")
    def _check_requirements(self) -> Settings:
        self._validate_policy_snapshot_config()
        self._reject_development_on_external_bind()
        if not self.enabled:
            # A disabled gateway exposes no surface, so no dependency is required.
            return self
        _require_auth_ca_outside_development(self.env, self.auth_grpc_ca_file)
        self._require_dependencies()
        if self.env != "production":
            return self
        self._require_public_https("IBEX_MCP_OPERATOR_RESOURCE_URL", self.resource_url)
        self._require_public_https("IBEX_MCP_OPERATOR_AUTH_SERVER_URL", self.auth_server_url)
        return self

    def _validate_policy_snapshot_config(self) -> None:
        raw_keys = self.policy_public_keys.strip()
        revoked = self.policy_revoked_key_id_list
        if not raw_keys:
            if revoked:
                raise ValueError(
                    "IBEX_MCP_OPERATOR_POLICY_REVOKED_KEY_IDS requires "
                    "IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS"
                )
            if self.policy_min_epoch > 0:
                raise ValueError(
                    "IBEX_MCP_OPERATOR_POLICY_MIN_EPOCH requires "
                    "IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS"
                )
            return
        try:
            build_policy_snapshot_verifier(
                raw_keys,
                revoked_key_ids=revoked,
                min_epoch=self.policy_min_epoch,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(f"IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS: {exc}") from exc

    def _require_dependencies(self) -> None:
        if not self.database_url.strip():
            raise ValueError("IBEX_MCP_OPERATOR_DATABASE_URL is required when enabled")
        if self.protected_profile:
            self._require_protected_dependencies()

    def _require_protected_dependencies(self) -> None:
        if not self.redis_url.strip():
            raise ValueError("IBEX_MCP_OPERATOR_REDIS_URL is required in protected profiles")
        if not self.policy_public_keys.strip():
            raise ValueError(
                "IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS is required in protected profiles"
            )

    def _reject_development_on_external_bind(self) -> None:
        """Refuse a development posture on a bind another host can reach (S11).

        The default IBEX_ENV keeps local runs and the unit suite working, but the
        HTTP bind is the one setting that decides whether the relaxed controls
        are reachable from off-host: test hosts, loopback discovery URLs and an
        unverified AuthService channel. Loopback stays allowed in development;
        anything else must name a protected profile.
        """
        if self.env != "development":
            return
        if _is_loopback_host(self.host):
            return
        raise ValueError(
            f"IBEX_MCP_OPERATOR_HOST={self.host!r} is reachable beyond loopback, so "
            "streamable HTTP cannot run with IBEX_ENV=development; set "
            "IBEX_ENV=staging or production (with IBEX_MCP_OPERATOR_DATABASE_URL, "
            "IBEX_MCP_OPERATOR_REDIS_URL and IBEX_AUTH_GRPC_CA_FILE), or bind "
            "127.0.0.1, ::1 or localhost"
        )

    @staticmethod
    def _require_public_https(name: str, value: str) -> None:
        parts = urlsplit(value.strip())
        host = (parts.hostname or "").lower().rstrip(".")
        if parts.scheme.lower() != "https":
            raise ValueError(f"{name} must use https in production")
        if not host or _is_loopback_host(host):
            raise ValueError(f"{name} must not use a loopback host in production")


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
    """True for localhost DNS and any loopback IPv4/IPv6 literal."""
    normalized = host.lower().rstrip(".")
    if normalized in _LOOPBACK_DNS:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
