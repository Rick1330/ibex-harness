"""Environment-backed management API configuration (IBEX_API_* + shared operator vars)."""

from __future__ import annotations

import hmac
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.auth.credentials import (
    MAX_SERVICE_CREDENTIAL_BYTES,
    MIN_SERVICE_CREDENTIAL_BYTES,
    OrgAuthCredentials,
    parse_auth_credentials,
)
from app.auth.served_orgs import resolve_served_orgs

CookieSameSite = Literal["lax", "strict", "none"]
_MIN_HMAC_SECRET_BYTES = 32

logger = logging.getLogger(__name__)


def secret_or_none(value: SecretStr | None) -> str | None:
    """Return an optional secret field's plaintext, or None when unset.

    `SecretStr` implements `__len__`, so an empty secret is falsy while a
    whitespace-only one is truthy. That matches the pre-`SecretStr` `str` field,
    where "" meant unconfigured. This helper unwraps the plaintext and maps an
    empty value to None so "unset or empty means unconfigured" is explicit at
    every call site instead of depending on object truthiness.
    """
    if value is None:
        return None
    plain = value.get_secret_value()
    return plain or None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="IBEX_API_",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
        # Never echo the original environment input in a ValidationError: the
        # per-org credential map and other secrets arrive as raw strings here.
        hide_input_in_errors=True,
    )

    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8010, description="Bind port")

    database_url: str | None = Field(
        default=None,
        description="Async Postgres DSN (postgresql+asyncpg://...)",
    )

    auth_grpc_addr: str = Field(
        default="127.0.0.1:9091",
        validation_alias=AliasChoices("IBEX_AUTH_GRPC_ADDR", "IBEX_API_AUTH_GRPC_ADDR"),
        description="Auth service gRPC target for ValidateToken",
    )
    auth_grpc_ca_file: str | None = Field(
        default=None,
        validation_alias="IBEX_AUTH_GRPC_CA_FILE",
        description="CA bundle PEM used to verify AuthService gRPC TLS (ADR-0097 §4); "
        "unset keeps the trust-gated plaintext dial",
    )
    auth_timeout_ms: int = Field(default=50, ge=1)
    auth_lifecycle_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "IBEX_AUTH_LIFECYCLE_TOKEN", "IBEX_API_AUTH_LIFECYCLE_TOKEN"
        ),
        description="Dedicated API-to-AuthService credential for validate, revoke and "
        "consume-step-up. It cannot issue sessions (finding S04).",
    )
    auth_issue_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_AUTH_ISSUE_TOKEN", "IBEX_API_AUTH_ISSUE_TOKEN"),
        description="Dedicated API-to-AuthService credential for IssueOperatorSession. "
        "It cannot validate, revoke, or consume a step-up proof (finding S04).",
    )
    auth_credentials_raw: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_API_AUTH_CREDENTIALS"),
        description="Optional JSON list of per-org AuthService credential pairs "
        "(org_id, lifecycle_token, issue_token). Selected by exact org id; a "
        "non-empty map ignores the legacy pair and never falls back to it; "
        "never logged or echoed in an error (ADR-0103).",
    )
    auth_served_orgs_raw: str | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_API_SERVED_ORGS"),
        description="Optional JSON list of canonical lowercase org UUIDs this API "
        "process serves. Defaults to the exact keys of IBEX_API_AUTH_CREDENTIALS "
        "when configured; unset in legacy single-token mode allows the legacy "
        "pair for any org, while an explicit list restricts legacy and mapped "
        "selection. An explicit empty list is refused (fail-closed).",
    )

    # Set by the operator-session boundary validator; a private attribute, so
    # it never appears in the model repr or dump.
    _auth_credentials: dict[str, OrgAuthCredentials]
    _auth_served_orgs: frozenset[str] | None

    redis_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_API_REDIS_URL", "REDIS_URL"),
        description="Redis URL for org_suspend + rate-limit config pub/sub, operator SSE "
        "fan-in, and shared login/management rate limiting. Required outside development "
        "for login and management rate limiting (requests fail closed with 503 when the "
        "store is absent or unavailable; readiness fails). Development uses a per-process "
        "in-memory limiter when unset. The URL may contain a password and is never logged. "
        "IBEX_API_REDIS_URL is the API-specific name; REDIS_URL is the shared alias.",
    )
    rate_limit_default_rpm: int = Field(
        default=60,
        ge=1,
        le=1_000_000,
        description="Platform default org/agent RPM when no override row exists",
    )
    rate_limit_login_per_minute: int = Field(
        default=30,
        ge=1,
        le=1_000_000,
        description="Per-peer login attempts per fixed 60-second window (POST /v1/operator/session/login)",
    )
    rate_limit_management_per_minute: int = Field(
        default=600,
        ge=1,
        le=1_000_000,
        description="Per-organization authenticated management requests per fixed 60-second window",
    )
    rate_limit_redis_timeout_ms: int = Field(
        default=250,
        ge=10,
        le=5000,
        description="Deadline in milliseconds for each Redis rate-limit script call",
    )
    celery_broker_url: str | None = Field(
        default=None,
        description="Celery broker URL for org deletion enqueue (optional)",
    )

    docs_base_url: str = Field(
        default="https://docs.ibexharness.com",
        description="Base URL for error docs_url links",
    )
    max_request_body_bytes: int = Field(
        default=131_072,
        ge=1,
        description="Default maximum accepted request body size in bytes",
    )
    max_rate_card_version_request_body_bytes: int = Field(
        default=2_097_152,
        ge=1,
        description="Maximum accepted body size in bytes for rate-card version publishes",
    )

    # --- 4.P.0 operator topology (shared env names; see ENVIRONMENT_VARIABLES.md) ---
    allowed_origins: str = Field(
        default="http://localhost:3100",
        validation_alias=AliasChoices("IBEX_ALLOWED_ORIGINS", "IBEX_API_ALLOWED_ORIGINS"),
        description="Comma-separated CORS allow-list for the operator UI origin(s)",
    )
    shutdown_timeout_seconds: int = Field(
        default=30,
        ge=1,
        le=300,
        validation_alias=AliasChoices("IBEX_SHUTDOWN_TIMEOUT", "IBEX_API_SHUTDOWN_TIMEOUT"),
        description="SIGTERM drain budget for in-flight SSE (seconds)",
    )
    jwt_issuer: str = Field(
        default="ibex-harness",
        validation_alias=AliasChoices("JWT_ISSUER", "IBEX_API_JWT_ISSUER"),
    )
    jwt_audience: str = Field(
        default="ibex-dashboard",
        validation_alias=AliasChoices("JWT_AUDIENCE", "IBEX_API_JWT_AUDIENCE"),
    )
    jwt_access_token_ttl_seconds: int = Field(
        default=3600,
        ge=60,
        le=86_400,
        validation_alias=AliasChoices(
            "JWT_ACCESS_TOKEN_TTL_SECONDS", "IBEX_API_JWT_ACCESS_TOKEN_TTL_SECONDS"
        ),
    )
    jwt_refresh_token_ttl_seconds: int = Field(
        default=2_592_000,
        ge=60,
        le=31_536_000,
        validation_alias=AliasChoices(
            "JWT_REFRESH_TOKEN_TTL_SECONDS", "IBEX_API_JWT_REFRESH_TOKEN_TTL_SECONDS"
        ),
    )
    # Provisional HS256 secret for 4.P.0 stub only. 4.P.1 moves issuance to auth (RS256).
    # Do not alias JWT_PRIVATE_KEY_PEM — PEM must never be used as HMAC material.
    jwt_hmac_secret: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("JWT_HMAC_SECRET", "IBEX_API_JWT_HMAC_SECRET"),
        description="Provisional HMAC secret for operator session JWTs (≥32 bytes when set)",
    )
    jwt_public_keys_pem: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "DASHBOARD_JWT_PUBLIC_KEYS_PEM", "IBEX_API_JWT_PUBLIC_KEYS_PEM"
        ),
        description="PEM public key(s) for Auth-issued RS256 session JWTs (4.P.1 dual-verify)",
    )
    jwt_public_keys_file: str | None = Field(
        default=None,
        validation_alias="DASHBOARD_JWT_PUBLIC_KEYS_FILE",
        description="Path to a PEM public key file loaded into jwt_public_keys_pem at startup",
    )
    jwt_key_id: str = Field(
        default="v1",
        validation_alias=AliasChoices("JWT_KEY_ID", "IBEX_API_JWT_KEY_ID"),
        min_length=1,
    )
    dashboard_session_cookie_name: str = Field(
        default="ibex_session",
        validation_alias=AliasChoices(
            "DASHBOARD_SESSION_COOKIE_NAME", "IBEX_API_DASHBOARD_SESSION_COOKIE_NAME"
        ),
    )
    dashboard_refresh_cookie_name: str = Field(
        default="ibex_refresh",
        validation_alias=AliasChoices(
            "DASHBOARD_REFRESH_COOKIE_NAME", "IBEX_API_DASHBOARD_REFRESH_COOKIE_NAME"
        ),
    )
    dashboard_csrf_secret: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("DASHBOARD_CSRF_SECRET", "IBEX_API_DASHBOARD_CSRF_SECRET"),
        description="HMAC key material for CSRF double-submit tokens",
    )
    dashboard_csrf_cookie_name: str = Field(
        default="ibex_csrf",
        validation_alias=AliasChoices(
            "DASHBOARD_CSRF_COOKIE_NAME", "IBEX_API_DASHBOARD_CSRF_COOKIE_NAME"
        ),
    )
    cookie_secure: bool = Field(
        default=False,
        validation_alias=AliasChoices("DASHBOARD_COOKIE_SECURE", "IBEX_API_COOKIE_SECURE"),
        description="Set Secure on session cookies (required true in staging/prod)",
    )
    cookie_samesite: CookieSameSite = Field(
        default="lax",
        validation_alias=AliasChoices("DASHBOARD_COOKIE_SAMESITE", "IBEX_API_COOKIE_SAMESITE"),
        description="lax|strict|none — none requires Secure; use for true cross-site only",
    )
    cookie_domain: str | None = Field(
        default=None,
        validation_alias=AliasChoices("DASHBOARD_COOKIE_DOMAIN", "IBEX_API_COOKIE_DOMAIN"),
        description="Optional shared cookie domain (e.g. .ibexharness.com)",
    )
    environment: Literal["development", "staging", "production"] = Field(
        default="development",
        validation_alias=AliasChoices("IBEX_ENV", "IBEX_API_ENV"),
        description="Deployment profile; HMAC operator sessions are local-development only",
    )
    sse_write_deadline_seconds: float = Field(
        default=15.0,
        ge=1.0,
        le=120.0,
        validation_alias=AliasChoices(
            "IBEX_API_SSE_WRITE_DEADLINE_SECONDS", "IBEX_SSE_WRITE_DEADLINE_SECONDS"
        ),
        description="Finite operator-event SSE write deadline (F4-033; stricter than provider)",
    )
    sse_slow_write_ms: int = Field(
        default=50,
        ge=1,
        validation_alias=AliasChoices("IBEX_API_SSE_SLOW_WRITE_MS", "IBEX_SSE_SLOW_WRITE_MS"),
    )
    operator_events_channel: str = Field(
        default="ibex:operator:events",
        validation_alias=AliasChoices(
            "IBEX_API_OPERATOR_EVENTS_CHANNEL", "IBEX_OPERATOR_EVENTS_CHANNEL"
        ),
        description="Redis pub/sub channel for operator-event fan-in",
    )
    operator_cursor_secret: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "IBEX_API_OPERATOR_CURSOR_SECRET", "IBEX_OPERATOR_CURSOR_SECRET"
        ),
        description="Server-only HMAC key for tenant-bound operator read cursors",
    )
    # Default off until 4.P.1 RS256 issuer/verifier; enable explicitly for local smoke.
    operator_feature_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "IBEX_API_OPERATOR_FEATURE_ENABLED", "IBEX_OPERATOR_FEATURE_ENABLED"
        ),
        description="Kill switch: when false, operator session/SSE routes return 503",
    )
    operator_allow_raw_read: bool = Field(
        default=False,
        validation_alias=AliasChoices("IBEX_OPERATOR_ALLOW_RAW_READ"),
        description="Per-action kill switch for operator raw-read (default off)",
    )
    operator_allow_export: bool = Field(
        default=False,
        validation_alias=AliasChoices("IBEX_OPERATOR_ALLOW_EXPORT"),
    )
    operator_allow_delete: bool = Field(
        default=False,
        validation_alias=AliasChoices("IBEX_OPERATOR_ALLOW_DELETE"),
    )
    operator_allow_replay: bool = Field(
        default=False,
        validation_alias=AliasChoices("IBEX_OPERATOR_ALLOW_REPLAY"),
    )
    operator_allow_secret_use: bool = Field(
        default=False,
        validation_alias=AliasChoices("IBEX_OPERATOR_ALLOW_SECRET_USE"),
    )

    @field_validator("database_url", mode="before")
    @classmethod
    def _empty_dsn_to_none(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("jwt_hmac_secret", mode="after")
    @classmethod
    def _require_hmac_length(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        if len(value.get_secret_value().encode("utf-8")) < _MIN_HMAC_SECRET_BYTES:
            raise ValueError(
                f"JWT_HMAC_SECRET must be at least {_MIN_HMAC_SECRET_BYTES} bytes when set"
            )
        return value

    @field_validator("operator_cursor_secret", mode="after")
    @classmethod
    def _require_cursor_hmac_length(cls, value: str | None) -> str | None:
        if value is not None and len(value.encode("utf-8")) < _MIN_HMAC_SECRET_BYTES:
            raise ValueError(
                f"IBEX_OPERATOR_CURSOR_SECRET must be at least {_MIN_HMAC_SECRET_BYTES} bytes when set"
            )
        return value

    @field_validator("cookie_samesite", mode="before")
    @classmethod
    def _normalize_samesite(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("cookie_samesite", mode="after")
    @classmethod
    def _validate_samesite(cls, value: str) -> CookieSameSite:
        if value not in ("lax", "strict", "none"):
            raise ValueError("DASHBOARD_COOKIE_SAMESITE must be lax, strict, or none")
        return value  # type: ignore[return-value]

    @field_validator("shutdown_timeout_seconds", mode="before")
    @classmethod
    def _parse_shutdown_timeout(cls, value: object) -> object:
        """Accept int seconds or Go-style durations like ``30s`` (ADR-0018 name reuse)."""
        if isinstance(value, str):
            raw = value.strip().lower()
            if raw.endswith("s") and raw[:-1].isdigit():
                return int(raw[:-1])
            if raw.isdigit():
                return int(raw)
        return value

    @model_validator(mode="after")
    def _reject_wildcard_origins(self) -> Settings:
        for part in self.allowed_origins.split(","):
            origin = part.strip()
            if origin == "*":
                raise ValueError(
                    "IBEX_ALLOWED_ORIGINS must not contain '*' when credentials are used"
                )
        return self

    @model_validator(mode="after")
    def _cookie_names_distinct(self) -> Settings:
        names = (
            self.dashboard_session_cookie_name.strip(),
            self.dashboard_refresh_cookie_name.strip(),
            self.dashboard_csrf_cookie_name.strip(),
        )
        if any(not n for n in names):
            raise ValueError("dashboard cookie names must be non-empty")
        if len(set(names)) != 3:
            raise ValueError("dashboard session, refresh, and CSRF cookie names must be distinct")
        if names != (
            self.dashboard_session_cookie_name,
            self.dashboard_refresh_cookie_name,
            self.dashboard_csrf_cookie_name,
        ):
            raise ValueError("dashboard cookie names must not include leading/trailing whitespace")
        return self

    @model_validator(mode="after")
    def _load_jwt_public_keys_file(self) -> Settings:
        """Load ``DASHBOARD_JWT_PUBLIC_KEYS_FILE`` when no inline PEM is set.

        A configured but unreadable or empty file is a startup failure, not a
        request-time failure. The inline PEM always wins when both are set.
        """
        if (self.jwt_public_keys_pem or "").strip():
            return self
        path = (self.jwt_public_keys_file or "").strip()
        if path:
            self.jwt_public_keys_pem = _read_pem_file(path, "DASHBOARD_JWT_PUBLIC_KEYS_FILE")
        return self

    def __init__(self, **data: Any) -> None:
        """Validate, then parse the per-org credential map outside pydantic.

        A validator failure would attach the raw environment input to the
        ValidationError, and ``error.json()`` would print the credential
        values. Parsing after ``super().__init__`` keeps a malformed map a
        plain ValueError with the sanitized parser message.
        """
        super().__init__(**data)
        self._auth_credentials = parse_auth_credentials(
            secret_or_none(self.auth_credentials_raw) or ""
        )
        self._auth_served_orgs = resolve_served_orgs(
            self.auth_served_orgs_raw or "", self._auth_credentials
        )
        _warn_mixed_auth_credentials(self, self._auth_credentials)

    @model_validator(mode="after")
    def _operator_session_boundary(self) -> Settings:
        _validate_operator_session_boundary(self)
        _validate_auth_ca_boundary(self)
        return self

    @property
    def auth_credentials(self) -> dict[str, OrgAuthCredentials]:
        """Per-org AuthService credentials parsed from the environment.

        Normal construction fills the private attribute in the boundary
        validator. An instance built with ``model_construct`` (tests) skips
        validators, so the lookup is empty unless the private attribute was
        supplied explicitly.
        """
        return getattr(self, "_auth_credentials", {})

    @property
    def auth_served_orgs(self) -> frozenset[str] | None:
        """Effective served org set; ``None`` means unrestricted legacy mode."""
        return getattr(self, "_auth_served_orgs", None)

    def cors_origin_list(self) -> list[str]:
        return [part.strip() for part in self.allowed_origins.split(",") if part.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def _read_pem_file(path: str, env_name: str) -> str:
    """Read a PEM file or fail startup naming the responsible env var."""
    try:
        pem = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{env_name} is set but could not be read: {path}") from exc
    if not pem.strip():
        raise ValueError(f"{env_name} is set but the file is empty: {path}")
    return pem


def _validate_auth_ca_boundary(settings: Settings) -> None:
    """Outside development the AuthService TLS CA is mandatory (ADR-0097 §4).

    The API sends bearer tokens and a service credential on this hop; a
    plaintext fallback in a protected profile would expose them. Development
    keeps the existing trust-gated plaintext path for a host-run AuthService.
    """
    if settings.environment == "development":
        return
    if not (settings.auth_grpc_ca_file or "").strip():
        raise ValueError(
            "IBEX_AUTH_GRPC_CA_FILE is required outside development; "
            "plaintext AuthService connections are not allowed"
        )


def _validate_operator_session_boundary(settings: Settings) -> None:
    if settings.operator_feature_enabled and "environment" not in settings.model_fields_set:
        raise ValueError("IBEX_ENV must be explicitly set when operator sessions are enabled")
    if settings.environment == "development":
        return
    _reject_hmac_outside_development(settings)
    if not settings.operator_feature_enabled:
        return
    _require_non_dev_operator_material(settings)


def _reject_hmac_outside_development(settings: Settings) -> None:
    if settings.jwt_hmac_secret is not None:
        raise ValueError("JWT_HMAC_SECRET is permitted only in development")


def _require_non_dev_operator_material(settings: Settings) -> None:
    required = (
        (
            settings.operator_cursor_secret,
            "IBEX_OPERATOR_CURSOR_SECRET is required outside development when operator sessions are enabled",
        ),
        (
            settings.jwt_public_keys_pem,
            "DASHBOARD_JWT_PUBLIC_KEYS_PEM is required outside development",
        ),
        (settings.redis_url, "REDIS_URL is required for non-development operator sessions"),
        (
            secret_or_none(settings.dashboard_csrf_secret),
            "DASHBOARD_CSRF_SECRET is required outside development",
        ),
    )
    for value, message in required:
        if not value:
            raise ValueError(message)
    _validate_auth_service_credentials(settings)
    if not settings.cookie_secure:
        raise ValueError("DASHBOARD_COOKIE_SECURE must be true outside development")


def _warn_mixed_auth_credentials(
    settings: Settings, credentials: dict[str, OrgAuthCredentials]
) -> None:
    """Warn on a non-empty map plus any legacy token, in every environment."""
    if not credentials:
        return
    if not _has_legacy_auth_token(settings):
        return
    logger.warning(
        "IBEX_API_AUTH_CREDENTIALS is non-empty; per-org map is "
        "exact-org-only and legacy IBEX_AUTH_LIFECYCLE_TOKEN/"
        "IBEX_AUTH_ISSUE_TOKEN are ignored"
    )


def _has_legacy_auth_token(settings: Settings) -> bool:
    if secret_or_none(settings.auth_lifecycle_token) is not None:
        return True
    return secret_or_none(settings.auth_issue_token) is not None


def _validate_auth_service_credentials(settings: Settings) -> None:
    """Require the per-org credential map, or a complete legacy pair when it is empty.

    The per-org map is the stage-2 lookup (ADR-0103) and is exact-org-only: a
    non-empty map ignores the legacy env pair, which remains the bootstrap-org
    compatibility path only when the map is empty. When the map is non-empty,
    legacy values that are present are still validated for size (and
    distinctness when both are present) but ignored. The single env pair is
    bound to one org by the auth service's credential row.
    """
    lifecycle = secret_or_none(settings.auth_lifecycle_token)
    issue = secret_or_none(settings.auth_issue_token)
    map_configured = _auth_credential_map_configured(
        secret_or_none(settings.auth_credentials_raw)
    )
    if not map_configured:
        _require_legacy_auth_credentials(lifecycle, issue)
    _validate_service_credential_pair(lifecycle, issue)


def _auth_credential_map_configured(raw: str | None) -> bool:
    """Whether the raw map carries at least one usable org entry.

    An empty list is not a configured map: without this, ``IBEX_API_AUTH_CREDENTIALS=[]``
    would skip the legacy-pair requirement and the API would start with no
    credential at all. Malformed JSON counts as configured here; the post-init
    parser reports it as a plain, input-free ValueError.
    """
    if raw is None:
        return False
    try:
        return bool(parse_auth_credentials(raw))
    except ValueError:
        return True


def _require_legacy_auth_credentials(lifecycle: str | None, issue: str | None) -> None:
    if not lifecycle:
        raise ValueError(
            "IBEX_AUTH_LIFECYCLE_TOKEN is required outside development when operator sessions are enabled"
        )
    if not issue:
        raise ValueError(
            "IBEX_AUTH_ISSUE_TOKEN is required outside development when operator sessions are enabled"
        )


def _validate_service_credential_pair(lifecycle: str | None, issue: str | None) -> None:
    for label, value in (
        ("IBEX_AUTH_LIFECYCLE_TOKEN", lifecycle),
        ("IBEX_AUTH_ISSUE_TOKEN", issue),
    ):
        if value is not None:
            _validate_service_credential_size(label, value)
    if lifecycle is None:
        return
    if issue is None:
        return
    if hmac.compare_digest(lifecycle.encode("utf-8"), issue.encode("utf-8")):
        raise ValueError(
            "IBEX_AUTH_LIFECYCLE_TOKEN and IBEX_AUTH_ISSUE_TOKEN must differ; one value cannot hold both authorities"
        )


def _validate_service_credential_size(label: str, value: str) -> None:
    size = len(value.encode("utf-8"))
    if size < MIN_SERVICE_CREDENTIAL_BYTES or size > MAX_SERVICE_CREDENTIAL_BYTES:
        raise ValueError(
            f"{label} must be {MIN_SERVICE_CREDENTIAL_BYTES}-{MAX_SERVICE_CREDENTIAL_BYTES} bytes"
        )
