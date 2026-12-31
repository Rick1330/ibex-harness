"""Shared test doubles and request builders for the worker enqueue HTTP tests."""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from types import SimpleNamespace
from typing import TypedDict, Unpack
from uuid import uuid4

from ibex_idempotency import FinalizeSpec
from pydantic import SecretStr
from starlette.testclient import TestClient

from app.enqueue_http import create_enqueue_app, reset_enqueue_http_for_tests
from app.enqueue_outbox import (
    ENQUEUE_RESPONSE_STATUS,
    EnqueueKeyConflict,
    OutboxReplay,
    enqueue_response_body,
)
from app.idempotency_ledger import ClaimOutcome, ClaimToken

_CLAIM_SECRET = "claim-sekrit"
_AUTO = object()


class _RequestOptions(TypedDict, total=False):
    """Keyword knobs shared by the enqueue request builders.

    Kept as one options mapping so a test says only what it changes, and the
    builders keep a short argument list. ``raw`` is accepted by the header
    builder and ignored there, so a caller can forward the same mapping to both.
    """

    key: str | None
    token: str
    raw: bool
    claim: object
    exp: int | None


class _Ledger:
    """In-memory ledger double for concurrent TestClient requests.

    TestClient can execute requests on different threads, so the fake ledger
    needs the same atomic claim guarantee as the Postgres ledger. Without the
    lock, two threads can both observe an empty record and return 202.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.records: dict[tuple[str, str, str], tuple[str, ClaimToken, int, bytes | None]] = {}
        self.claim_error: Exception | None = None
        self.finalize_error: Exception | None = None
        self.release_error: Exception | None = None
        self.ping_error: Exception | None = None
        self.heartbeat_interval_seconds = 120.0
        self.heartbeat_calls = 0
        self.release_calls = 0
        self.claim_operations: list[str | None] = []

    async def ping(self) -> None:
        if self.ping_error is not None:
            raise self.ping_error

    def reset(self) -> None:
        with self._lock:
            self.records.clear()
            self.claim_error = None
            self.finalize_error = None
            self.release_error = None
            self.ping_error = None
            self.heartbeat_interval_seconds = 120.0
            self.heartbeat_calls = 0
            self.release_calls = 0
            self.claim_operations.clear()

    async def heartbeat(self, claim) -> bool:
        self.heartbeat_calls += 1
        with self._lock:
            return (str(claim.org_id), str(claim.agent_id), claim.key) in self.records

    async def claim(self, request) -> ClaimOutcome:
        if self.claim_error is not None:
            raise self.claim_error
        org_id = request.principal.org_id
        agent_id = request.principal.agent_id
        key = request.key
        request_hash = request.request_hash
        with self._lock:
            self.claim_operations.append(request.operation)
            record_key = (str(org_id), str(agent_id), key)
            existing = self.records.get(record_key)
            if existing is None:
                claim = ClaimToken(uuid4(), org_id, agent_id, key, request_hash, 1)
                self.records[record_key] = (request_hash, claim, 0, None)
                return ClaimOutcome(kind="owned", claim=claim)
            old_hash, claim, status, response = existing
            if old_hash != request_hash:
                return ClaimOutcome(kind="conflict", claim=claim)
            if response is not None:
                return ClaimOutcome(
                    kind="replay", claim=claim, status=status, response=response
                )
            return ClaimOutcome(kind="in_progress", claim=claim, retry_after=1)

    async def finalize_in_transaction(self, session, claim, spec) -> None:
        del session
        if self.finalize_error is not None:
            raise self.finalize_error
        with self._lock:
            record_key = (str(claim.org_id), str(claim.agent_id), claim.key)
            request_hash, _, _, _ = self.records[record_key]
            self.records[record_key] = (request_hash, claim, spec.status, spec.response)

    async def release(self, claim) -> None:
        self.release_calls += 1
        if self.release_error is not None:
            raise self.release_error
        with self._lock:
            self.records.pop((str(claim.org_id), str(claim.agent_id), claim.key), None)


_SENTINEL_SESSION = object()


class _Outbox:
    """In-memory outbox double mirroring the atomic insert+finalize contract."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.rows: dict[tuple[str, str, str], OutboxReplay] = {}
        self.lookup_error: Exception | None = None
        self.commit_error: Exception | None = None
        self.commit_conflict = False
        self.ping_error: Exception | None = None
        self.lookup_calls: list[tuple[str, str, str]] = []
        self.commit_calls: list[object] = []

    async def ping(self) -> None:
        if self.ping_error is not None:
            raise self.ping_error

    def reset(self) -> None:
        with self._lock:
            self.rows.clear()
            self.lookup_error = None
            self.commit_error = None
            self.commit_conflict = False
            self.ping_error = None
            self.lookup_calls.clear()
            self.commit_calls.clear()

    async def lookup(self, org_id, agent_id, dedupe_key: str) -> OutboxReplay | None:
        if self.lookup_error is not None:
            raise self.lookup_error
        key = (str(org_id), str(agent_id), dedupe_key)
        self.lookup_calls.append(key)
        with self._lock:
            return self.rows.get(key)

    async def commit_atomic(self, ledger, claim, record, *, payload_json: str) -> bytes:
        del payload_json
        self.commit_calls.append(record)
        if self.commit_error is not None:
            raise self.commit_error
        key = (str(record.org_id), str(record.agent_id), record.dedupe_key)
        if self.commit_conflict:
            raise EnqueueKeyConflict("worker enqueue key already has an outbox row")
        with self._lock:
            if key in self.rows:
                raise EnqueueKeyConflict("worker enqueue key already has an outbox row")
        body = enqueue_response_body(record.task_id)
        await ledger.finalize_in_transaction(
            _SENTINEL_SESSION,
            claim,
            FinalizeSpec(status=ENQUEUE_RESPONSE_STATUS, response=body),
        )
        with self._lock:
            self.rows[key] = OutboxReplay(
                task_id=record.task_id,
                status="pending",
                request_hash=record.request_hash,
            )
        return body


_ledger = _Ledger()
_outbox = _Outbox()


def reset_enqueue_state() -> None:
    _ledger.reset()
    _outbox.reset()
    reset_enqueue_http_for_tests()


def _settings(**overrides: object) -> SimpleNamespace:
    token = overrides.get("token", "sekrit")
    claim_key = overrides.get("claim_key", _CLAIM_SECRET)
    host = overrides.get("host", "127.0.0.1")
    port = overrides.get("port", 18007)
    redis_url = overrides.get("redis_url")
    broker_url = overrides.get("broker_url")
    tok = SecretStr(str(token)) if token else None
    claim = SecretStr(str(claim_key)) if claim_key else None
    resolved = broker_url if broker_url is not None else redis_url
    return SimpleNamespace(
        enqueue_api_token=tok,
        enqueue_claim_key=claim,
        enqueue_host=host,
        enqueue_port=port,
        redis_url=redis_url,
        resolved_broker_url=resolved,
    )


def _valid_body(**overrides: object) -> dict:
    body: dict = {
        "org_id": str(uuid4()),
        "agent_id": str(uuid4()),
        "session_id": str(uuid4()),
        "turns": [{"turn_index": 0, "role": "user", "content": "hello world xx"}],
    }
    body.update(overrides)
    return body


def _claim_header(
    body: dict,
    *,
    secret: str = _CLAIM_SECRET,
    exp: int | str | None = None,
    jti: str = "jti-test",
) -> str:
    """Mint the ``x-ibex-claim`` value the proxy would send for ``body``."""
    expires = str(int(time.time()) + 60 if exp is None else exp)
    payload = ":".join(
        [
            "v1",
            str(body["org_id"]),
            str(body["agent_id"]),
            str(body["session_id"]),
            jti,
            expires,
        ]
    )
    mac = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{mac}"


def _enqueue_headers(
    body: dict | None = None,
    **options: Unpack[_RequestOptions],
) -> dict:
    """Build request headers, minting a claim for ``body`` unless one is given."""
    token = options.get("token", "sekrit")
    key = options.get("key")
    claim = options.get("claim", _AUTO)
    exp = options.get("exp")
    headers = {"Authorization": f"Bearer {token}"}
    if isinstance(body, dict) and "session_id" in body:
        headers["Idempotency-Key"] = str(key if key is not None else body["session_id"])
    if claim is _AUTO:
        if isinstance(body, dict) and {"org_id", "agent_id", "session_id"} <= set(body):
            headers["x-ibex-claim"] = _claim_header(body, exp=exp)
    elif isinstance(claim, str):
        headers["x-ibex-claim"] = claim
    return headers


def _post_enqueue(
    client: TestClient,
    body: dict | bytes,
    **options: Unpack[_RequestOptions],
):
    token = options.get("token", "sekrit")
    if isinstance(body, dict):
        headers = _enqueue_headers(body, **options)
    else:
        headers = {"Authorization": f"Bearer {token}"}
    if options.get("raw", False):
        headers["Content-Type"] = "application/json"
        return client.post("/internal/extraction/enqueue", headers=headers, content=body)
    return client.post("/internal/extraction/enqueue", headers=headers, json=body)


def _client(
    token: str = "sekrit",
    apply_async=None,
    *,
    claim_key: str | None = _CLAIM_SECRET,
    outbox=None,
) -> TestClient:
    return TestClient(
        create_enqueue_app(
            _settings(token=token, claim_key=claim_key),
            apply_async=apply_async,
            ledger=_ledger,
            outbox=_outbox if outbox is None else outbox,
        )
    )


class _RedisStub:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.closed = False

    async def ping(self) -> bool:
        if self.error is not None:
            raise self.error
        return True

    async def aclose(self) -> None:
        self.closed = True


def _patch_redis(monkeypatch, error: Exception | None = None) -> _RedisStub:
    client = _RedisStub(error)
    monkeypatch.setattr("redis.asyncio.Redis.from_url", lambda *_args, **_kwargs: client)
    return client
