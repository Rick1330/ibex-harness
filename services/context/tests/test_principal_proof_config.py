"""Context server startup, protected-profile proof, and explicit IBEX_ENV tests."""

from __future__ import annotations

import grpc
import pytest
from policy_fixture_support import (
    KEY_ID,
    cached_signing_key,
    key_set_json,
    make_envelope,
    public_pem,
)
from principal_proof_support import (
    claims_fixture,
    counting_assembler,
    principal_fixture,
    request_fixture,
)
from server_test_support import (
    SERVICE_TOKEN,
)
from server_test_support import (
    assembler as support_assembler,
)
from server_test_support import (
    settings as support_settings,
)

from app import server as server_mod
from app.grpc_auth import CALLER_AUTH_HEADER
from app.server import (
    PRINCIPAL_PROOF_INVALID_DETAILS,
    build_server,
    serve_forever,
)


@pytest.fixture
def pb2():
    from ibex.context.v1 import context_pb2

    return context_pb2


def _record_listener_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    created: list[int] = []
    monkeypatch.setattr(
        server_mod.grpc_aio,
        "server",
        lambda *args, **kwargs: created.append(1),
    )
    return created


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_build_server_protected_profile_without_keys_fails_before_listener(
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
) -> None:
    created = _record_listener_calls(monkeypatch)
    cfg = support_settings(environment=environment)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS"):
        build_server(
            support_assembler(),
            listen_addr="127.0.0.1:0",
            settings=cfg,
        )
    assert created == []


def test_build_server_default_settings_requires_explicit_ibex_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("IBEX_ENV", raising=False)
    created = _record_listener_calls(monkeypatch)
    with pytest.raises(ValueError, match="IBEX_ENV"):
        build_server(support_assembler())
    assert created == []


def test_build_server_protected_profile_requires_epoch_floor_before_listener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = cached_signing_key()
    created = _record_listener_calls(monkeypatch)
    cfg = support_settings(
        environment="production",
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_min_epoch=0,
    )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH"):
        build_server(
            support_assembler(),
            listen_addr="127.0.0.1:0",
            settings=cfg,
        )
    assert created == []


@pytest.mark.asyncio
async def test_build_server_production_requires_proof_end_to_end(pb2) -> None:
    key = cached_signing_key()
    claims = claims_fixture()
    envelope = make_envelope(key, claims)
    principal = principal_fixture(claims)
    signed_request = request_fixture(pb2, envelope, principal)
    unsigned_request = request_fixture(pb2, None, principal)
    cfg = support_settings(
        environment="production",
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_min_epoch=1,
    )
    asm, _directive, _memory = counting_assembler()
    server, port = build_server(asm, listen_addr="127.0.0.1:0", settings=cfg)
    await server.start()
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
            stub = channel.unary_unary(
                f"/{server_mod._SERVICE_NAME}/AssembleContext",
                request_serializer=pb2.AssembleContextRequest.SerializeToString,
                response_deserializer=pb2.AssembleContextResponse.FromString,
            )
            response = await stub(
                signed_request,
                timeout=5.0,
                metadata=((CALLER_AUTH_HEADER, SERVICE_TOKEN),),
            )
            assert response.assembled_context
            assert asm.calls == 1
            with pytest.raises(grpc.aio.AioRpcError) as exc_info:
                await stub(
                    unsigned_request,
                    timeout=5.0,
                    metadata=((CALLER_AUTH_HEADER, SERVICE_TOKEN),),
                )
            err = exc_info.value
            assert err.code() == grpc.StatusCode.UNAUTHENTICATED
            assert err.details() == PRINCIPAL_PROOF_INVALID_DETAILS
            assert asm.calls == 1
    finally:
        await server.stop(grace=None)


@pytest.mark.asyncio
async def test_serve_forever_requires_explicit_ibex_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("IBEX_ENV", raising=False)
    with pytest.raises(ValueError, match="IBEX_ENV"):
        await serve_forever()
    monkeypatch.setenv("IBEX_ENV", "   ")
    with pytest.raises(ValueError, match="IBEX_ENV"):
        await serve_forever()
    monkeypatch.setenv("IBEX_ENV", "prod")
    with pytest.raises(ValueError, match="IBEX_ENV"):
        await serve_forever()


@pytest.mark.asyncio
async def test_serve_forever_validates_given_settings_environment() -> None:
    cfg = support_settings(environment="not-a-profile")
    with pytest.raises(ValueError, match="IBEX_ENV"):
        await serve_forever(cfg)


@pytest.mark.asyncio
async def test_serve_forever_protected_missing_keys_fails_before_runtime() -> None:
    cfg = support_settings(environment="production")
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS"):
        await serve_forever(cfg)


@pytest.mark.asyncio
async def test_serve_forever_loads_explicit_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IBEX_ENV", "development")
    for name in (
        "IBEX_CONTEXT_MEMORY_BASE_URL",
        "MEMORY_BASE_URL",
        "IBEX_CONTEXT_POLICY_PUBLIC_KEYS",
        "IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE",
        "IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS",
        "IBEX_CONTEXT_POLICY_MIN_EPOCH",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="MEMORY_BASE_URL"):
        await serve_forever()


def test_main_requires_explicit_ibex_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IBEX_ENV", raising=False)
    with pytest.raises(ValueError, match="IBEX_ENV"):
        server_mod.main()
