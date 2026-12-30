"""Batched session-close memory extraction (m3.5.B.2 / m3.5.B.3)."""

from __future__ import annotations

import hmac
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.budget_ledger import PostgresBudgetLedger
from app.celery_app import celery_app
from app.config import Settings, get_settings
from app.credentials.memory_credentials import (
    parse_memory_credentials,
    resolve_served_scope,
)
from app.db import create_engine, create_session_factory
from app.extraction.batch import BatchJob, BatchRunResult, parse_turns, run_batch_extraction
from app.extraction.factory import load_active_extraction_provider
from app.extraction.memory_writer import HttpMemoryWriter, MemoryHttpConfig
from app.extraction.provider import ExtractionTransportError
from app.extraction.session_store import PostgresSessionStore, SessionStore, _run_coro
from app.task_context import parse_org_id
from app.task_names import TASK_EXTRACT_SESSION_MEMORIES
from app.tasks.base import IbexTask


def _parse_uuid(raw: object, field: str) -> UUID:
    if raw is None:
        raise ValueError(f"{field} is required")
    try:
        return UUID(str(raw))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a UUID") from exc


def _memory_writer(settings: Settings) -> HttpMemoryWriter:
    if not settings.memory_base_url:
        raise ValueError("memory_base_url is required")
    token = _legacy_memory_token(settings)
    credentials = _configured_memory_credentials(settings)
    _require_distinct_memory_tokens(token, credentials)
    scope = resolve_served_scope(
        getattr(settings, "served_scopes", None) or "", credentials
    )
    return HttpMemoryWriter(
        MemoryHttpConfig(
            base_url=settings.memory_base_url,
            token=token,
            credentials=credentials,
            scope=scope,
        )
    )


def _legacy_memory_token(settings: Settings) -> str:
    if settings.memory_api_token is None:
        return ""
    return settings.memory_api_token.get_secret_value().strip()


def _configured_memory_credentials(settings: Settings):
    raw = settings.memory_credentials.get_secret_value() if settings.memory_credentials else ""
    return parse_memory_credentials(raw)


def _require_distinct_memory_tokens(token, credentials) -> None:
    if not token and not credentials:
        raise ValueError("memory_api_token or memory_credentials is required")
    if token and _matches_any(token, credentials.tokens()):
        raise ValueError(
            "memory_api_token must differ from every IBEX_WORKER_MEMORY_CREDENTIALS token"
        )


def _matches_any(value: str, candidates) -> bool:
    encoded = value.encode("utf-8")
    return any(
        hmac.compare_digest(encoded, candidate.encode("utf-8"))
        for candidate in candidates
    )


def _require_session_store(
    settings: Settings,
) -> tuple[SessionStore, AsyncEngine, async_sessionmaker[AsyncSession]]:
    """SessionStore is mandatory for turn-tracking correctness (ADR-0065)."""
    if not settings.database_url:
        raise ValueError("database_url is required for extract_session_memories")
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    return PostgresSessionStore(factory), engine, factory


def _dispose_engine(engine: AsyncEngine | None) -> None:
    if engine is None:
        return
    _run_coro(engine.dispose())


def _task_payload(result: BatchRunResult) -> dict[str, Any]:
    return {
        "status": "ok" if result.skipped is None else "skipped",
        "memories_written": result.memories_written,
        "turns_processed": result.turns_processed,
        "skipped": result.skipped,
    }


@celery_app.task(
    bind=True,
    base=IbexTask,
    name=TASK_EXTRACT_SESSION_MEMORIES,
    queue="extraction",
    autoretry_for=(ExtractionTransportError,),
    dont_autoretry_for=(ValueError,),
    soft_time_limit=120,
    time_limit=180,
)
def extract_session_memories(self: IbexTask, **kwargs: Any) -> dict[str, Any]:
    """Extract memories for a completed session from payload turns."""
    del self
    org_id = parse_org_id(kwargs)
    if org_id is None:
        raise ValueError("org_id is required")
    agent_id = _parse_uuid(kwargs.get("agent_id"), "agent_id")
    session_id = _parse_uuid(kwargs.get("session_id"), "session_id")
    turns = parse_turns(kwargs.get("turns"))
    settings = get_settings()
    writer = _memory_writer(settings)
    writer.require_credential(org_id, agent_id)
    engine: AsyncEngine | None = None
    try:
        # SessionStore setup stays inside try so writer.close() always runs.
        session_store, engine, session_factory = _require_session_store(settings)
        result = run_batch_extraction(
            BatchJob(
                org_id=org_id,
                agent_id=agent_id,
                session_id=session_id,
                turns=turns,
                provider=load_active_extraction_provider(),
                memory_writer=writer,
                clickhouse_dsn=settings.clickhouse_dsn,
                session_store=session_store,
                budget_ledger=PostgresBudgetLedger(session_factory),
            )
        )
        return _task_payload(result)
    finally:
        writer.close()
        _dispose_engine(engine)
