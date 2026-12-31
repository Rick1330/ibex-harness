"""Context assembly settings (milestones 3.5.C.2 / 3.5.C.4 / 3.5.C.5 / 3.5.C.6)."""

from __future__ import annotations

import math
import os
from typing import Final

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_ENVIRONMENTS: Final[frozenset[str]] = frozenset(
    {"development", "staging", "production"}
)
_ENVIRONMENT_ERROR = "IBEX_ENV must be one of development, staging, production"

ALLOWED_MEMORY_CREDENTIAL_SOURCES: Final[frozenset[str]] = frozenset({"env", "db"})
MEMORY_CREDENTIAL_SOURCE_ERROR = (
    "IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE must be one of env, db"
)


def validate_memory_credential_source(value: object) -> str:
    """Accept only the explicit memory credential source modes (fail closed)."""
    if not isinstance(value, str) or value not in ALLOWED_MEMORY_CREDENTIAL_SOURCES:
        raise ValueError(MEMORY_CREDENTIAL_SOURCE_ERROR)
    return value


def validate_environment(value: object) -> str:
    """Accept only the explicit lowercase deployment profiles (fail closed)."""
    if not isinstance(value, str) or value not in ALLOWED_ENVIRONMENTS:
        raise ValueError(_ENVIRONMENT_ERROR)
    return value


def require_explicit_environment() -> str:
    """Process startup must set IBEX_ENV; never silently default development."""
    raw = os.environ.get("IBEX_ENV")
    if raw is None or not raw.strip():
        raise ValueError(
            "IBEX_ENV must be set explicitly to development, staging, or production"
        )
    return validate_environment(raw)


def load_process_settings() -> ContextSettings:
    """Load environment-backed settings only with an explicit IBEX_ENV."""
    require_explicit_environment()
    return ContextSettings()

# Hard cap for AssembleContextRequest.options.max_memories. A request value of 0
# means "no request preference": the server default from IBEX_CONTEXT_MAX_MEMORIES
# applies (see _with_memory_cap in assemble.py), so 0 is not "unlimited" when a
# default is configured. Only a configured default of 0 leaves assembly uncapped.
MAX_ASSEMBLY_OPTION_MEMORIES: Final[int] = 100


def _parse_timeout_ms(value: object) -> float:
    """Accept plain milliseconds or Go-style duration suffixes used in docs (``45ms``)."""
    if isinstance(value, bool):
        raise TypeError("timeout must be a number")
    if isinstance(value, (int, float)):
        parsed = float(value)
    else:
        parsed = _parse_timeout_text(str(value))
    if not math.isfinite(parsed):
        raise ValueError("timeout must be finite")
    return parsed


def _parse_timeout_text(text: str) -> float:
    normalized = text.strip().lower()
    if normalized.endswith("ms"):
        return float(normalized[:-2].strip())
    if normalized.endswith("s"):
        return float(normalized[:-1].strip()) * 1000.0
    return float(normalized)


class ContextSettings(BaseSettings):
    """Env-backed knobs for parallel retrieval and the gRPC assembly server.

    ``IBEX_CONTEXT_TIMEOUT`` is the historical outer retrieval budget (default
    45ms). ``IBEX_CONTEXT_DEADLINE_MS`` (default 40) is the server-side
    retrieval wall used by AssembleContext so pack/format keep headroom under
    the proxy's 45ms client timeout (ADR-0071). Effective retrieval wait is
    ``min(timeout_ms, deadline_ms)`` via ``retrieval_wall_ms`` — ParallelRetriever
    consumes that property (not ``timeout_ms`` alone), so a 40ms deadline still
    cancels slow branches when timeout remains 45ms.
    """

    model_config = SettingsConfigDict(extra="ignore")

    environment: str = Field(
        validation_alias="IBEX_ENV",
        description=(
            "Deployment profile: development, staging, or production. Must be "
            "set explicitly at process startup; protected profiles require "
            "signed policy snapshots and an explicit epoch floor."
        ),
    )
    timeout_ms: float = Field(
        default=45.0,
        gt=0,
        allow_inf_nan=False,
        validation_alias=AliasChoices("IBEX_CONTEXT_TIMEOUT", "IBEX_CONTEXT_TIMEOUT_MS"),
    )
    deadline_ms: float = Field(
        default=40.0,
        gt=0,
        allow_inf_nan=False,
        validation_alias="IBEX_CONTEXT_DEADLINE_MS",
        description=(
            "Server-side retrieval wall for AssembleContext (ADR-0071). "
            "Effective outer wait is min(timeout_ms, deadline_ms)."
        ),
    )
    directive_timeout_ms: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
        validation_alias="IBEX_CONTEXT_DIRECTIVE_TIMEOUT_MS",
    )
    hot_timeout_ms: float = Field(
        default=15.0,
        gt=0,
        allow_inf_nan=False,
        validation_alias="IBEX_CONTEXT_HOT_TIMEOUT_MS",
    )
    cold_timeout_ms: float = Field(
        default=45.0,
        gt=0,
        allow_inf_nan=False,
        validation_alias="IBEX_CONTEXT_COLD_TIMEOUT_MS",
    )
    memory_base_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "IBEX_CONTEXT_MEMORY_BASE_URL",
            "MEMORY_BASE_URL",
        ),
    )
    memory_api_token: SecretStr = Field(
        default_factory=lambda: SecretStr(""),
        validation_alias=AliasChoices(
            "IBEX_CONTEXT_MEMORY_API_TOKEN",
            "MEMORY_API_TOKEN",
        ),
    )
    memory_credentials: SecretStr = Field(
        default_factory=lambda: SecretStr(""),
        validation_alias=AliasChoices("IBEX_CONTEXT_MEMORY_CREDENTIALS"),
        description=(
            "Optional JSON list of per-org/per-agent memory service credentials "
            "(org_id, agent_id, token). Selected by exact key; never logged "
            "(ADR-0103 / #1148)."
        ),
    )
    served_scopes: str = Field(
        default="",
        validation_alias="IBEX_CONTEXT_SERVED_SCOPES",
        description=(
            "Optional JSON list of per-org/per-agent served scopes "
            "[{\"org_id\":\"<uuid>\",\"agent_id\":\"<uuid>\"}]. Unset "
            "defaults to the exact keys of IBEX_CONTEXT_MEMORY_CREDENTIALS "
            "when that map is configured, or legacy single-token mode when it "
            "is empty. An explicit list restricts selection; an explicit empty "
            "list is refused at startup."
        ),
    )
    memory_credential_source: str = Field(
        default="env",
        validation_alias="IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE",
        description=(
            "Memory credential source: 'env' (IBEX_CONTEXT_MEMORY_CREDENTIALS "
            "map or legacy token) or 'db' (sealed rows resolved through "
            "ibex_core.lookup_agent_memory_credential with the ibex_context "
            "capability login). Any other value fails startup."
        ),
    )
    database_url: SecretStr = Field(
        default_factory=lambda: SecretStr(""),
        validation_alias="IBEX_CONTEXT_DATABASE_URL",
        description=(
            "PostgreSQL URL for the ibex_context capability login used only in "
            "db credential source mode. Secret, never logged."
        ),
    )
    memory_credential_key: SecretStr = Field(
        default_factory=lambda: SecretStr(""),
        validation_alias="IBEX_MEMORY_CREDENTIAL_KEY",
        description=(
            "Base64-encoded 32-byte master key that unwraps sealed per-agent "
            "memory credentials. Required in db credential source mode; secret, "
            "never logged."
        ),
    )
    memory_credential_key_id: str = Field(
        default="v1",
        validation_alias="IBEX_MEMORY_CREDENTIAL_KEY_ID",
        description=(
            "Key identifier matched against the sealed credential row's key_id "
            "(no key ring; a row with a different key_id fails resolution)."
        ),
    )
    memory_credential_lookup_timeout_ms: float = Field(
        default=250.0,
        gt=0,
        allow_inf_nan=False,
        validation_alias="IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS",
        description=(
            "Per-lookup wall clock for the DB credential resolver (pool checkout "
            "+ query + decrypt). Default 250 ms."
        ),
    )
    grpc_service_token: SecretStr = Field(
        default_factory=lambda: SecretStr(""),
        validation_alias="IBEX_CONTEXT_GRPC_SERVICE_TOKEN",
        description=(
            "Shared caller token for ContextAssemblyService (ADR-0096). "
            "Required at startup; 32-512 chars of [A-Za-z0-9_-]; never logged."
        ),
    )
    redis_url: str = Field(
        default="",
        validation_alias=AliasChoices("IBEX_CONTEXT_REDIS_URL", "REDIS_URL"),
    )
    grpc_addr: str = Field(
        default="127.0.0.1:9092",
        validation_alias="IBEX_CONTEXT_GRPC_ADDR",
        description=(
            "Bind address for ContextAssemblyService (host:port). Must be a "
            "loopback IP literal (127.0.0.1 or ::1); the server refuses any "
            "other bind, including hostnames (ADR-0096)."
        ),
    )
    packer_dp_cell_ceiling: int = Field(
        default=70 * 6251,
        ge=1,
        validation_alias="IBEX_CONTEXT_PACKER_DP_CELL_CEILING",
        description=(
            "If n * (buckets+1) exceeds this, ContextPacker falls back to greedy "
            "(ADR-0069)."
        ),
    )
    packer_max_consecutive_skips: int = Field(
        default=5,
        ge=0,
        validation_alias="IBEX_CONTEXT_PACKER_MAX_CONSECUTIVE_SKIPS",
        description="Greedy fallback consecutive-skip limit before stopping.",
    )
    formatter_nonce_bytes: int = Field(
        default=16,
        ge=1,
        le=64,
        validation_alias="IBEX_CONTEXT_FORMATTER_NONCE_BYTES",
        description=(
            "Byte length for secrets.token_urlsafe per-assembly nonce on memory "
            "delimiters (ADR-0070); allowed range 1..64."
        ),
    )
    max_memories: int = Field(
        default=20,
        ge=0,
        le=MAX_ASSEMBLY_OPTION_MEMORIES,
        validation_alias="IBEX_CONTEXT_MAX_MEMORIES",
        description=(
            "Memories injected per assembly when the request sets no cap. A "
            "request's own max_memories (1..MAX_ASSEMBLY_OPTION_MEMORIES) wins; "
            "0 disables the server-side cap (unlimited)."
        ),
    )
    policy_public_keys: str = Field(
        default="",
        validation_alias="IBEX_CONTEXT_POLICY_PUBLIC_KEYS",
        description=(
            "Inline JSON object of key_id -> PEM RSA public keys used to verify "
            "AuthService-issued policy snapshots; wins over the *_FILE path."
        ),
    )
    policy_public_keys_file: str = Field(
        default="",
        validation_alias="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE",
        description="Path to the policy-snapshot public key set JSON file.",
    )
    policy_revoked_key_ids: str = Field(
        default="",
        validation_alias="IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS",
        description=(
            "Comma-separated revoked policy-signing key ids; rejected before "
            "key lookup even while still present in the key set."
        ),
    )
    policy_min_epoch: int = Field(
        default=0,
        ge=0,
        validation_alias="IBEX_CONTEXT_POLICY_MIN_EPOCH",
        description=(
            "Minimum accepted policy-snapshot epoch. Protected profiles require "
            "an explicit floor >= 1."
        ),
    )

    @field_validator("environment", mode="before")
    @classmethod
    def _validate_environment(cls, value: object) -> str:
        return validate_environment(value)

    @field_validator("memory_credential_source", mode="before")
    @classmethod
    def _validate_memory_credential_source(cls, value: object) -> str:
        return validate_memory_credential_source(value)

    @field_validator("policy_min_epoch", mode="before")
    @classmethod
    def _validate_policy_min_epoch(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError(  # noqa: TRY004
                "IBEX_CONTEXT_POLICY_MIN_EPOCH must be an integer >= 0"
            )
        return value

    @property
    def retrieval_wall_ms(self) -> float:
        """Effective outer parallel-retrieval deadline consumed by ParallelRetriever."""
        return min(self.timeout_ms, self.deadline_ms)

    @field_validator(
        "timeout_ms",
        "deadline_ms",
        "directive_timeout_ms",
        "hot_timeout_ms",
        "cold_timeout_ms",
        "memory_credential_lookup_timeout_ms",
        mode="before",
    )
    @classmethod
    def _coerce_timeout_ms(cls, value: object) -> float:
        return _parse_timeout_ms(value)
