"""Environment-backed worker configuration (IBEX_WORKER_* + shared Redis knobs)."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from ibex_async_db import parse_async_database_url
from ibex_credentials import parse_credential_key, validate_key_id
from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.credentials.memory_credentials import (
    MemoryCredentialLookup,
    parse_memory_credentials,
    resolve_served_scope,
)

DEFAULT_REDIS_URL = "redis://127.0.0.1:6379/0"

ALLOWED_MEMORY_CREDENTIAL_SOURCES = frozenset({"env", "db"})
MEMORY_CREDENTIAL_SOURCE_ERROR = (
    "IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE must be one of env, db"
)
_MEMORY_DB_REQUIRES_DATABASE_URL = (
    "IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE=db requires a non-empty "
    "POSTGRES_DSN or IBEX_WORKER_DATABASE_URL"
)
_MEMORY_DB_INVALID_DSN = (
    "POSTGRES_DSN or IBEX_WORKER_DATABASE_URL must be a postgres://, "
    "postgresql://, or postgresql+asyncpg:// URL"
)
_ACCEPTED_DSN_SCHEMES = frozenset({"postgres", "postgresql", "postgresql+asyncpg"})
_MEMORY_DB_REFUSES_CREDENTIALS = (
    "IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE=db refuses "
    "IBEX_WORKER_MEMORY_CREDENTIALS"
)
_MEMORY_DB_REFUSES_LEGACY_ENV = (
    "IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE=db refuses IBEX_WORKER_MEMORY_API_TOKEN"
)


def validate_memory_credential_source(value: object) -> str:
    """Accept only the explicit memory credential source modes (fail closed)."""
    if not isinstance(value, str) or value not in ALLOWED_MEMORY_CREDENTIAL_SOURCES:
        raise ValueError(MEMORY_CREDENTIAL_SOURCE_ERROR)
    return value


def _validate_database_dsn(raw: str) -> None:
    """Validate the worker DB credential-source DSN without echoing it."""
    text = raw.strip()
    try:
        parsed = urlparse(text)
    except ValueError:
        raise ValueError(_MEMORY_DB_INVALID_DSN) from None
    if parsed.scheme not in _ACCEPTED_DSN_SCHEMES or not parsed.hostname:
        raise ValueError(_MEMORY_DB_INVALID_DSN)
    try:
        parse_async_database_url(text)
    except (ValueError, OSError):
        raise ValueError(_MEMORY_DB_INVALID_DSN) from None


def _secret_text(value: SecretStr | None) -> str:
    return value.get_secret_value() if value is not None else ""


logger = logging.getLogger(__name__)

_QUEUE_NAMES: tuple[str, ...] = ("extraction", "embedding", "maintenance", "mcp_audit")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def require_https_or_loopback(url: str | None) -> str | None:
    """Remote URLs must be HTTPS; HTTP is allowed only on loopback."""
    if url is None:
        return None
    trimmed = url.strip()
    parsed = urlparse(trimmed)
    host = parsed.hostname
    if host is None:
        raise ValueError(
            "URL must include a hostname (https:// or http:// on loopback)"
        )
    host = host.lower()
    if parsed.scheme == "https":
        return trimmed
    if parsed.scheme == "http" and host in _LOOPBACK_HOSTS:
        return trimmed
    raise ValueError(
        "URL must use https:// or http:// on loopback "
        "(127.0.0.1, localhost, ::1); set S3_ALLOW_INSECURE_HTTP=1 for other HTTP S3"
    )


def _s3_insecure_http_allowed() -> bool:
    raw = os.environ.get("S3_ALLOW_INSECURE_HTTP", "")
    return raw == "1" or raw.lower() == "true"


def redis_url_with_db(base_url: str, db_index: int) -> str:
    """Return Redis URL with logical DB *db_index* applied.

    - ``redis://`` / ``rediss://`` — replace path ``/{db}``
    - ``unix://`` — convert to Celery ``redis+socket://`` with ``virtual_host``
    """
    parsed = urlparse(base_url.strip())
    if parsed.scheme == "unix":
        socket_path = parsed.path
        query = parse_qs(parsed.query)
        query["virtual_host"] = [str(db_index)]
        return f"redis+socket://{socket_path}?{urlencode(query, doseq=True)}"
    if parsed.scheme not in {"redis", "rediss"}:
        msg = f"unsupported Redis URL scheme: {parsed.scheme!r}"
        raise ValueError(msg)
    return urlunparse(parsed._replace(path=f"/{db_index}"))


class Settings(BaseSettings):
    """Celery worker settings."""

    model_config = SettingsConfigDict(
        env_prefix="IBEX_WORKER_",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    def __init__(self, **data: Any) -> None:
        """Validate the credential map at startup, outside ValidationError.

        A field validator's error would serialize the raw secret map; a plain
        ValueError from here names only the entry index and field.
        """
        super().__init__(**data)
        self._validate_retention_windows()
        source = validate_memory_credential_source(self.memory_credential_source)
        if source == "db":
            self._validate_db_credential_source()
            return
        raw = self.memory_credentials.get_secret_value() if self.memory_credentials else ""
        credentials = parse_memory_credentials(raw)
        resolve_served_scope(self.served_scopes or "", credentials)
        legacy = (
            self.memory_api_token.get_secret_value().strip()
            if self.memory_api_token is not None
            else ""
        )
        if credentials and legacy:
            logger.warning(
                "IBEX_WORKER_MEMORY_CREDENTIALS is non-empty; per-org map is "
                "exact-key-only and legacy IBEX_WORKER_MEMORY_API_TOKEN is ignored"
            )

    def _validate_db_credential_source(self) -> None:
        """Validate the db credential source startup contract (ADR-0108).

        Error messages name only environment variables; the map, legacy token,
        DSN, key, and key id are never echoed. An unset served scope means
        unrestricted over active DB rows (the lookup function returns at most
        one active row per exact pair).
        """
        self._validate_db_source_refuses_env_credentials()
        self._validate_db_source_connection()

    def _validate_db_source_refuses_env_credentials(self) -> None:
        if _secret_text(self.memory_credentials).strip():
            raise ValueError(_MEMORY_DB_REFUSES_CREDENTIALS)
        if _secret_text(self.memory_api_token).strip():
            raise ValueError(_MEMORY_DB_REFUSES_LEGACY_ENV)

    def _validate_db_source_connection(self) -> None:
        if not self.database_url or not self.database_url.strip():
            raise ValueError(_MEMORY_DB_REQUIRES_DATABASE_URL)
        _validate_database_dsn(self.database_url)
        parse_credential_key(_secret_text(self.memory_credential_key))
        validate_key_id(self.memory_credential_key_id)
        resolve_served_scope(
            self.served_scopes or "", MemoryCredentialLookup.empty()
        )

    env: str = Field(
        default="development",
        validation_alias=AliasChoices("IBEX_ENV", "IBEX_WORKER_ENV"),
        description="Runtime environment (production enforces broker URL)",
    )

    broker_url: str | None = Field(
        default=None,
        description="Full Celery broker URL override",
    )
    result_backend: str | None = Field(
        default=None,
        description="Full Celery result-backend URL override",
    )

    redis_url: str = Field(
        default=DEFAULT_REDIS_URL,
        validation_alias=AliasChoices(
            "IBEX_EXTRACTION_REDIS_URL",
            "REDIS_URL",
            "IBEX_WORKER_REDIS_URL",
        ),
        description="Shared Redis base URL used to derive broker/result URLs",
    )
    redis_db_queue: int = Field(
        default=1,
        ge=0,
        le=15,
        validation_alias=AliasChoices("REDIS_DB_QUEUE", "IBEX_WORKER_REDIS_DB_QUEUE"),
        description="Redis logical DB for Celery broker lists",
    )
    redis_db_results: int = Field(
        default=3,
        ge=0,
        le=15,
        validation_alias=AliasChoices("REDIS_DB_RESULTS", "IBEX_WORKER_REDIS_DB_RESULTS"),
        description="Redis logical DB for Celery result backend keys",
    )

    maintenance_beat_seconds: float = Field(
        default=300.0,
        gt=0,
        description="Interval for scheduled maintenance and billing sweeps",
    )
    failed_tasks_scrub_days: int = Field(
        default=7,
        ge=1,
        le=365,
        validation_alias=AliasChoices("IBEX_WORKER_FAILED_TASKS_SCRUB_DAYS"),
        description=(
            "Dead-letter age at which args/kwargs/exception_message/traceback "
            "are overwritten (P1-21); the row keeps its forensic shape"
        ),
    )
    failed_tasks_retention_days: int = Field(
        default=30,
        ge=1,
        le=3650,
        validation_alias=AliasChoices("IBEX_WORKER_FAILED_TASKS_RETENTION_DAYS"),
        description="Dead-letter age at which the row is deleted (P1-21)",
    )
    idempotency_ledger_retention_hours: int = Field(
        default=24,
        ge=1,
        le=8760,
        validation_alias=AliasChoices("IBEX_WORKER_IDEMPOTENCY_LEDGER_RETENTION_HOURS"),
        description=(
            "Age after finalize at which a replay record is deleted (P2-12); a "
            "live claim is never removed"
        ),
    )
    idempotency_terminal_retention_hours: int = Field(
        default=720,
        ge=1,
        le=8760,
        validation_alias=AliasChoices("IBEX_WORKER_IDEMPOTENCY_TERMINAL_RETENTION_HOURS"),
        description=(
            "Age after terminal failure at which a failed_terminal idempotency "
            "row is deleted; legal holds defer deletion"
        ),
    )
    usage_facts_retention_months: int = Field(
        default=13,
        ge=1,
        le=120,
        validation_alias=AliasChoices("IBEX_WORKER_USAGE_FACTS_RETENTION_MONTHS"),
        description=(
            "Whole calendar months of ibex.usage_facts and ibex.usage_fact_events "
            "kept before each partition is dropped (P2-15, ADR-0101)"
        ),
    )
    lifecycle_erasure_job_timeout_seconds: float = Field(
        default=900.0,
        gt=0,
        le=3600,
        validation_alias=AliasChoices(
            "IBEX_WORKER_LIFECYCLE_ERASURE_JOB_TIMEOUT_SECONDS",
        ),
        description=(
            "Wall-clock budget for one memory erasure, and the lease a claimed "
            "outbox row holds; a row still unproven at its deadline is terminal"
        ),
    )
    lifecycle_erasure_store_timeout_seconds: float = Field(
        default=120.0,
        gt=0,
        le=600,
        validation_alias=AliasChoices(
            "IBEX_WORKER_LIFECYCLE_ERASURE_STORE_TIMEOUT_SECONDS",
        ),
        description="Per-store budget inside one memory erasure",
    )
    result_expires_seconds: int = Field(
        default=3600,
        ge=60,
        description="TTL for stored task results when ignore_result=False",
    )
    worker_concurrency: int = Field(default=4, ge=1)
    worker_prefetch_multiplier: int = Field(default=4, ge=1)
    worker_max_tasks_per_child: int = Field(default=1000, ge=1)
    worker_hostname: str = Field(
        default="ibex-worker@%h",
        description="Stable Celery nodename (%h expands to hostname)",
    )
    beat_schedule_file: str = Field(
        default="/var/lib/ibex/celerybeat/celerybeat-schedule",
        description="Path for Celery beat schedule persistence",
    )
    database_url: str | None = Field(
        default=None,
        repr=False,
        validation_alias=AliasChoices(
            "POSTGRES_DSN",
            "IBEX_WORKER_DATABASE_URL",
        ),
        description="Postgres DSN for dead-letter persistence (asyncpg SQLAlchemy URL); "
        "secret, excluded from repr and errors",
    )
    metrics_port: int = Field(
        default=8006,
        ge=1024,
        le=65535,
        validation_alias=AliasChoices("IBEX_WORKER_METRICS_PORT"),
        description="Prometheus /metrics HTTP port for worker process",
    )
    enqueue_port: int = Field(
        default=8007,
        ge=1024,
        le=65535,
        validation_alias=AliasChoices("IBEX_WORKER_ENQUEUE_PORT"),
        description="Internal Starlette port for POST /internal/extraction/enqueue",
    )
    enqueue_host: str = Field(
        default="127.0.0.1",
        validation_alias=AliasChoices("IBEX_WORKER_ENQUEUE_HOST"),
        description="Bind host for enqueue HTTP (containers set 0.0.0.0 explicitly)",
    )
    enqueue_api_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_WORKER_ENQUEUE_API_TOKEN"),
        description="Static Bearer token for proxy→worker extraction enqueue",
    )
    enqueue_claim_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_WORKER_ENQUEUE_CLAIM_KEY"),
        description="HMAC key for proxy→worker x-ibex-claim; must differ from bearer",
    )
    extraction_provider: str = Field(
        default="openai",
        validation_alias=AliasChoices(
            "IBEX_WORKER_EXTRACTION_PROVIDER",
            "EXTRACTION_PROVIDER",
        ),
        description="Extraction LLM backend: openai | vllm (startup-once)",
    )
    openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "OPENAI_API_KEY",
            "IBEX_WORKER_OPENAI_API_KEY",
        ),
        description="Bearer token for hosted OpenAI extraction",
    )
    extraction_openai_model: str = Field(
        default="gpt-4o-mini",
        validation_alias=AliasChoices(
            "IBEX_WORKER_EXTRACTION_OPENAI_MODEL",
            "EXTRACTION_OPENAI_MODEL",
        ),
        description="OpenAI model id for extraction",
    )
    extraction_openai_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "IBEX_WORKER_EXTRACTION_OPENAI_BASE_URL",
        ),
        description="OpenAI-compatible base URL (default api.openai.com/v1)",
    )
    extraction_vllm_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "IBEX_WORKER_EXTRACTION_VLLM_BASE_URL",
            "IBEX_WORKER_EXTRACTION_BASE_URL",
            "EXTRACTION_BASE_URL",
        ),
        description="vLLM OpenAI-compatible base URL (required when provider=vllm)",
    )
    extraction_vllm_model: str = Field(
        default="Qwen2.5-14B-Instruct",
        validation_alias=AliasChoices(
            "IBEX_WORKER_EXTRACTION_VLLM_MODEL",
            "EXTRACTION_VLLM_MODEL",
        ),
        description="vLLM served model id",
    )
    extraction_vllm_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_WORKER_EXTRACTION_VLLM_API_KEY"),
        description="Optional vLLM key; omitted from Authorization when empty",
    )
    extraction_timeout_seconds: float = Field(
        default=60.0,
        gt=0,
        le=180,
        validation_alias=AliasChoices("IBEX_WORKER_EXTRACTION_TIMEOUT_SECONDS"),
        description="HTTP timeout for extraction chat-completions",
    )
    memory_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "IBEX_WORKER_MEMORY_BASE_URL",
            "MEMORY_BASE_URL",
        ),
        description="Memory service origin for POST /v1/memories",
    )
    memory_api_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "IBEX_WORKER_MEMORY_API_TOKEN",
            "MEMORY_API_TOKEN",
        ),
        description="Bearer token with memory:write for extraction writes",
    )
    memory_credentials: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_WORKER_MEMORY_CREDENTIALS"),
        description="Optional JSON list of per-org/per-agent memory tokens; "
        "a non-empty map is exact-key-only and a lookup miss never falls back "
        "to the legacy token (ADR-0103 / #1148). Refused in db credential "
        "source mode (ADR-0108).",
    )
    served_scopes: str | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_WORKER_SERVED_SCOPES"),
        description="Optional JSON list of per-org/per-agent served scopes "
        '[{"org_id":"<uuid>","agent_id":"<uuid>"}]. In env mode, unset '
        "defaults to the exact keys of IBEX_WORKER_MEMORY_CREDENTIALS when "
        "that map is configured, or legacy single-token mode when it is "
        "empty. In db mode, unset means unrestricted over active DB rows. An "
        "explicit list restricts selection; an explicit empty list is refused.",
    )
    memory_credential_source: str = Field(
        default="env",
        validation_alias=AliasChoices("IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE"),
        description="Memory credential source: 'env' (configured map or "
        "legacy token) or 'db' (sealed rows resolved through "
        "ibex_core.lookup_agent_memory_credential with the ibex_worker "
        "capability login). Any other value fails startup (ADR-0108).",
    )
    memory_credential_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("IBEX_MEMORY_CREDENTIAL_KEY"),
        description="Base64-encoded 32-byte master key that unwraps sealed "
        "per-agent memory credentials. Required in db credential source mode; "
        "secret, never logged.",
    )
    memory_credential_key_id: str = Field(
        default="v1",
        validation_alias=AliasChoices("IBEX_MEMORY_CREDENTIAL_KEY_ID"),
        description="Key identifier matched against the sealed credential "
        "row's key_id (no key ring; a row with a different key_id fails "
        "resolution).",
    )
    memory_credential_lookup_timeout_ms: float = Field(
        default=250.0,
        gt=0,
        allow_inf_nan=False,
        validation_alias=AliasChoices(
            "IBEX_WORKER_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS"
        ),
        description="Per-lookup wall clock for the DB credential resolver "
        "(pool checkout + query + decrypt). Default 250 ms.",
    )
    clickhouse_dsn: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "CLICKHOUSE_DSN",
            "IBEX_WORKER_CLICKHOUSE_DSN",
        ),
        description="ClickHouse HTTP DSN for llm_traces; empty skips insert",
    )
    s3_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices("S3_ENDPOINT", "IBEX_WORKER_S3_ENDPOINT"),
        description="S3-compatible endpoint for session archives / org deletion",
    )
    s3_access_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("S3_ACCESS_KEY", "IBEX_WORKER_S3_ACCESS_KEY"),
    )
    s3_secret_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("S3_SECRET_KEY", "IBEX_WORKER_S3_SECRET_KEY"),
    )
    s3_bucket_sessions: str | None = Field(
        default=None,
        validation_alias=AliasChoices("S3_BUCKET_SESSIONS", "IBEX_WORKER_S3_BUCKET_SESSIONS"),
    )
    s3_region: str | None = Field(
        default=None,
        validation_alias=AliasChoices("S3_REGION", "IBEX_WORKER_S3_REGION"),
    )
    s3_master_key_b64: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "S3_MASTER_KEY_B64",
            "OBJECTSTORE_MASTER_KEY_B64",
            "IBEX_WORKER_S3_MASTER_KEY_B64",
        ),
        description="32-byte base64 KEK for the AES-256-GCM archived-blob envelope",
    )
    s3_encryption_key_id: str = Field(
        default="v1",
        validation_alias=AliasChoices(
            "S3_ENCRYPTION_KEY_ID",
            "IBEX_WORKER_S3_ENCRYPTION_KEY_ID",
        ),
    )
    # Comma-separated store names expected in this deployment's topology.
    # Optional stores listed here but missing runtime config fail the job
    # (store_unreachable). Stores omitted here get receipt status not_applicable.
    # Default: all four stores deployed (fail-closed if misconfigured).
    org_deletion_deployed_stores: str = Field(
        default="postgres,clickhouse,redis,objectstore",
        validation_alias=AliasChoices(
            "IBEX_ORG_DELETION_DEPLOYED_STORES",
            "ORG_DELETION_DEPLOYED_STORES",
            "IBEX_WORKER_ORG_DELETION_DEPLOYED_STORES",
        ),
        description=(
            "Comma-separated deletion stores deployed in this environment "
            "(postgres,clickhouse,redis,objectstore). Distinct from empty env vars."
        ),
    )

    @field_validator(
        "broker_url",
        "result_backend",
        "database_url",
        "extraction_openai_base_url",
        "extraction_vllm_base_url",
        "memory_base_url",
        "clickhouse_dsn",
        "s3_endpoint",
        "s3_access_key",
        "s3_bucket_sessions",
        "s3_region",
        mode="before",
    )
    @classmethod
    def _empty_optional_to_none(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("memory_credential_source", mode="before")
    @classmethod
    def _validate_memory_credential_source(cls, value: object) -> str:
        return validate_memory_credential_source(value)

    @field_validator("memory_credential_lookup_timeout_ms", mode="before")
    @classmethod
    def _parse_lookup_timeout_ms(cls, value: object) -> object:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value
        text = str(value).strip().lower()
        if text.endswith("ms"):
            return float(text[:-2])
        if text.endswith("s"):
            return float(text[:-1]) * 1000.0
        return float(text)

    @field_validator("redis_url", mode="before")
    @classmethod
    def _empty_redis_to_default(cls, value: object) -> object:
        if value is None:
            return DEFAULT_REDIS_URL
        if isinstance(value, str) and not value.strip():
            return DEFAULT_REDIS_URL
        return value

    @field_validator("extraction_openai_base_url", "extraction_vllm_base_url")
    @classmethod
    def _https_or_loopback_extraction_url(cls, value: str | None) -> str | None:
        return require_https_or_loopback(value)

    @field_validator("s3_endpoint")
    @classmethod
    def _s3_endpoint_https(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if _s3_insecure_http_allowed():
            return value.strip() if isinstance(value, str) else value
        return require_https_or_loopback(value)

    @property
    def resolved_broker_url(self) -> str:
        if self.broker_url:
            return self.broker_url
        return redis_url_with_db(self.redis_url, self.redis_db_queue)

    @property
    def resolved_result_backend(self) -> str:
        if self.result_backend:
            return self.result_backend
        return redis_url_with_db(self.redis_url, self.redis_db_results)

    def _validate_retention_windows(self) -> None:
        """Refuse a scrub window that is not strictly shorter than retention.

        Raised as a plain ValueError after field validation so the message
        names only the two fields and never serialises unrelated secrets.
        """
        if self.failed_tasks_scrub_days >= self.failed_tasks_retention_days:
            msg = (
                "failed_tasks_scrub_days must be less than failed_tasks_retention_days; "
                "otherwise a row is deleted before its payload is scrubbed"
            )
            raise ValueError(msg)

    @model_validator(mode="after")
    def _enqueue_metrics_ports_differ(self) -> Settings:
        token = self.enqueue_api_token
        if token is None or not token.get_secret_value().strip():
            return self
        if self.enqueue_port == self.metrics_port:
            msg = "enqueue_port and metrics_port must differ when enqueue API token is set"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _production_requires_redis(self) -> Settings:
        if self.env.lower() != "production":
            return self
        has_broker_env = bool(os.getenv("IBEX_WORKER_BROKER_URL", "").strip())
        has_redis_env = bool(
            os.getenv("REDIS_URL", "").strip()
            or os.getenv("IBEX_EXTRACTION_REDIS_URL", "").strip()
            or os.getenv("IBEX_WORKER_REDIS_URL", "").strip()
        )
        if not has_broker_env and not has_redis_env:
            msg = (
                "IBEX_WORKER_BROKER_URL or REDIS_URL / IBEX_EXTRACTION_REDIS_URL / "
                "IBEX_WORKER_REDIS_URL required when IBEX_ENV=production"
            )
            raise ValueError(msg)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def queue_names() -> tuple[str, ...]:
    return _QUEUE_NAMES
