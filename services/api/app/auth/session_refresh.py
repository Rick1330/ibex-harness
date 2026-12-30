"""Auth-owned operator session refresh (RS256 IssueOperatorSession with refresh_token)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime

import grpc
from authclient.channel import AuthCAError, open_auth_channel
from authclient.codec import AuthCodecError, encode_varint
from authclient.errors import AuthFailedError, AuthUnavailableError

from app.auth.credentials import OrgAuthCredentials, auth_credential_for
from app.auth.served_orgs import served_org_allowed
from app.auth.session_refresh_codec import (
    decode_int64_field,
    decode_string_field,
    decode_string_fields,
    decode_timestamp_field,
    encode_issue_with_refresh,
    encode_string_fields,
)

logger = logging.getLogger(__name__)

_ISSUE_METHOD = "/ibex.auth.v1.AuthService/IssueOperatorSession"
_VALIDATE_METHOD = "/ibex.auth.v1.AuthService/ValidateOperatorSession"
_REVOKE_METHOD = "/ibex.auth.v1.AuthService/RevokeOperatorSession"
_CONSUME_STEP_UP_METHOD = "/ibex.auth.v1.AuthService/ConsumeStepUp"
_CREATE_STEP_UP_METHOD = "/ibex.auth.v1.AuthService/CreateStepUpToken"
_CREATE_SESSION_STEP_UP_METHOD = "/ibex.auth.v1.AuthService/CreateSessionStepUpToken"
_SERVICE_TOKEN_HEADER = "x-ibex-service-token"  # nosec B105 — HTTP metadata key name, not a credential
_EXPECTED_ORG_HEADER = "x-ibex-expected-org"
_INVALID_SESSION_CREDENTIAL = "invalid session credential"

# Re-export for unit tests that previously imported private helpers.
_decode_string_field = decode_string_field


@dataclass(frozen=True, slots=True)
class RefreshedSession:
    access_token: str
    refresh_token: str


@dataclass(frozen=True, slots=True)
class ValidatedSession:
    subject: str
    org_id: str
    permissions: int
    session_id: str
    jti: str


@dataclass(frozen=True, slots=True)
class AuthRPC:
    """Shared Auth gRPC target, credentials, timeout, and optional CA bundle.

    The two credentials are separate because they carry different authority in
    AuthService: ``lifecycle_token`` authenticates validate, revoke and
    consume-step-up; ``issue_token`` authenticates issuance. Neither is valid
    for the other's methods, and a lifecycle call must also name the org it is
    acting for (see ``_call_lifecycle``).
    """

    auth_grpc_addr: str
    lifecycle_token: str = field(default="", repr=False)
    timeout_seconds: float = 5.0
    ca_file: str = ""
    issue_token: str = field(default="", kw_only=True, repr=False)
    org_credentials: Mapping[str, OrgAuthCredentials] = field(
        default_factory=dict, kw_only=True, repr=False
    )
    served_orgs: frozenset[str] | None = field(
        default=None, kw_only=True, repr=False
    )


@dataclass(frozen=True, slots=True)
class RevokeSessionParams:
    session_id: str
    family_id: str = ""
    access_jti: str = ""
    access_token: str = ""
    refresh_token: str = ""


@dataclass(frozen=True, slots=True)
class ConsumeStepUpParams:
    token: str
    subject: str
    org_id: str
    session_id: str
    action: str
    permission: int = 0


@dataclass(frozen=True, slots=True)
class CreateStepUpParams:
    """Fields of CreateStepUpTokenRequest that the API, not the body, supplies."""

    subject: str
    org_id: str
    session_id: str
    action: str
    code: str


@dataclass(frozen=True, slots=True)
class CreateSessionStepUpParams:
    """Caller-supplied fields for CreateSessionStepUpTokenRequest.

    The session access token and organization come from the verified operator
    session on the request, never from this body, and are passed separately so
    neither is carried in a ``repr``.
    """

    action: str
    code: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class IssuedStepUp:
    token: str
    expires_at: datetime | None = None


class StepUpAttemptLimitError(AuthFailedError):
    """The TOTP attempt gate refused this attempt; Auth reports RESOURCE_EXHAUSTED.

    A separate class so the route can answer 429 instead of 401 without
    re-reading the gRPC status, and without widening what a failed code reveals.
    """


class StepUpTOTPUnavailableError(AuthFailedError):
    """The caller cannot complete TOTP (not configured or not enrolled).

    AuthService reports these expected caller states as FAILED_PRECONDITION.
    They are a refused step-up, not a degraded dependency, so session routes can
    answer with the same policy refusal as an invalid code without an oracle.
    Service misconfiguration (missing session JWT issuer or lifecycle) stays an
    AuthUnavailableError and is reported as a degraded dependency.
    """


# gRPC metadata is an ordered sequence of (key, value) string pairs.
_Metadata = tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class _UnaryCall:
    """One unary AuthService call: the method, its encoded request, its metadata."""

    method: str
    payload: bytes
    metadata: _Metadata


@asynccontextmanager
async def _auth_channel(rpc: AuthRPC) -> AsyncIterator[grpc.aio.Channel]:
    """Open the Auth channel, mapping a CA load failure to AuthUnavailableError.

    A CA file that disappears or becomes invalid after startup is a degraded
    dependency, not a programming error: the session routes already translate
    AuthUnavailableError into their SERVICE_DEGRADED response.
    """
    try:
        channel = open_auth_channel(rpc.auth_grpc_addr, rpc.ca_file)
    except AuthCAError as exc:
        raise AuthUnavailableError("auth CA unavailable") from exc
    async with channel as opened:
        yield opened


def _identity(payload: bytes) -> bytes:
    """Pass protobuf bytes through unchanged; the codec owns encoding."""
    return payload


async def _unary_bytes(
    channel: grpc.aio.Channel, call: _UnaryCall, *, timeout_seconds: float
) -> bytes:
    """Await one unary call on an open channel, bounded by the call timeout."""
    stub = channel.unary_unary(
        call.method,
        request_serializer=_identity,
        response_deserializer=_identity,
    )
    return await asyncio.wait_for(
        stub(call.payload, metadata=call.metadata),
        timeout=timeout_seconds,
    )


async def _unary_with_channel(
    rpc: AuthRPC, call: _UnaryCall, *, timeout_message: str
) -> bytes:
    """Open the channel, await the call, and map a timeout to AuthUnavailableError."""
    try:
        async with _auth_channel(rpc) as channel:
            return await _unary_bytes(channel, call, timeout_seconds=rpc.timeout_seconds)
    except TimeoutError as exc:
        raise AuthUnavailableError(timeout_message) from exc


def _service_token_for(rpc: AuthRPC, expected_org: str, purpose: str) -> str:
    """Select the per-org credential, or the legacy pair when the map is empty.

    A non-empty map is exact-org-only: an org absent from it never falls back
    to the legacy single-org pair, even when one is configured. The legacy
    pair is used only when the map is empty (bootstrap-org compatibility). A
    miss fails closed with the same generic AuthFailedError an invalid session
    produces, so a member-only check on /me is not an org-configuration oracle.
    The auth service still binds the legacy value to its own org row, so it
    cannot act for another org.
    """
    if not expected_org:
        raise AuthFailedError("missing expected org")
    if not served_org_allowed(_effective_served_orgs(rpc), expected_org):
        raise AuthFailedError(_INVALID_SESSION_CREDENTIAL)
    return _select_service_token(rpc, expected_org, purpose)


def _select_service_token(rpc: AuthRPC, expected_org: str, purpose: str) -> str:
    if rpc.org_credentials:
        return _mapped_service_token(rpc.org_credentials, expected_org, purpose)
    return _legacy_service_token(rpc, purpose)


def _mapped_service_token(
    credentials: Mapping[str, OrgAuthCredentials], expected_org: str, purpose: str
) -> str:
    entry = auth_credential_for(credentials, expected_org)
    if entry is None:
        raise AuthFailedError(_INVALID_SESSION_CREDENTIAL)
    return entry.lifecycle_token if purpose == "lifecycle" else entry.issue_token


def _legacy_service_token(rpc: AuthRPC, purpose: str) -> str:
    token = rpc.lifecycle_token if purpose == "lifecycle" else rpc.issue_token
    if not token:
        raise AuthFailedError(_INVALID_SESSION_CREDENTIAL)
    return token


def _effective_served_orgs(rpc: AuthRPC) -> frozenset[str] | None:
    """Effective served org set: explicit, else map keys, else unrestricted."""
    if rpc.served_orgs is not None:
        return rpc.served_orgs
    if rpc.org_credentials:
        return frozenset(rpc.org_credentials)
    return None


def _lifecycle_metadata(rpc: AuthRPC, expected_org: str) -> _Metadata:
    """Name the org the lifecycle call acts for; refuse a call that names none."""
    if not expected_org:
        raise AuthFailedError("missing expected org")
    return (
        (_SERVICE_TOKEN_HEADER, _service_token_for(rpc, expected_org, "lifecycle")),
        (_EXPECTED_ORG_HEADER, expected_org),
    )


def _map_lifecycle_error(exc: grpc.aio.AioRpcError) -> AuthFailedError | AuthUnavailableError:
    """Map a lifecycle RPC failure: a refused proof is a failed session, else unavailable."""
    if exc.code() in (grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED):
        return AuthFailedError("invalid session")
    return AuthUnavailableError("auth lifecycle unavailable")


async def _call_lifecycle(
    rpc: AuthRPC, *, method: str, payload: bytes, expected_org: str
) -> bytes:
    """Call an org-scoped lifecycle method with the credential and org assertion.

    AuthService refuses the call when the asserted org differs from the org in
    the proof it verifies, and refuses it outright when no org is asserted.
    Neither value is an authorization decision taken here: the assertion is the
    API's own reading of the session it is acting on, and AuthService compares
    it to the claims it verified.
    """
    call = _UnaryCall(
        method=method,
        payload=payload,
        metadata=_lifecycle_metadata(rpc, expected_org),
    )
    try:
        return await _unary_with_channel(rpc, call, timeout_message="auth lifecycle timeout")
    except grpc.aio.AioRpcError as exc:
        raise _map_lifecycle_error(exc) from exc


def _token_payload(token: str) -> dict[str, object]:
    """Decode an unverified session token payload, failing closed when unreadable."""
    try:
        payload_b64 = token.split(".")[1]
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except (IndexError, ValueError) as exc:
        raise AuthFailedError("unreadable session token") from exc
    return payload if isinstance(payload, dict) else {}


def _session_org_claim(token: str) -> str:
    """Return the ``org_id`` claim from an unverified session token payload.

    Only the payload is read: AuthService verifies the signature and compares
    this value with the org it finds in the verified claims, so a forged token
    is refused there, not here. Raising ``AuthFailedError`` on an unreadable
    token is a fail-closed shortcut, not a validation step.
    """
    org_id = str(_token_payload(token).get("org_id") or "")
    if not org_id:
        raise AuthFailedError("session token carries no org")
    return org_id


async def validate_operator_session(
    rpc: AuthRPC, *, access_token: str
) -> ValidatedSession:
    raw = await _call_lifecycle(
        rpc,
        method=_VALIDATE_METHOD,
        payload=encode_string_fields({1: access_token}),
        expected_org=_session_org_claim(access_token),
    )
    return _parse_validated_session(raw)


def _required_claim(strings: dict[int, str], field: int) -> str:
    value = strings.get(field) or ""
    if value:
        return value
    raise AuthUnavailableError("auth session validation returned incomplete claims")


def _parse_validated_session(raw: bytes) -> ValidatedSession:
    try:
        strings = decode_string_fields(raw, {1, 2, 4, 5})
        permissions = decode_int64_field(raw, 3)
    except AuthCodecError as exc:
        raise AuthUnavailableError("auth session validation codec error") from exc
    return ValidatedSession(
        _required_claim(strings, 1),
        _required_claim(strings, 2),
        permissions or 0,
        _required_claim(strings, 4),
        _required_claim(strings, 5),
    )


async def revoke_operator_session(rpc: AuthRPC, params: RevokeSessionParams) -> None:
    await _call_lifecycle(
        rpc,
        method=_REVOKE_METHOD,
        payload=encode_string_fields(
            {
                1: params.session_id,
                2: params.family_id,
                3: params.access_jti,
                4: params.access_token,
                5: params.refresh_token,
            }
        ),
        # The org of the proof being revoked. When both proofs are present the
        # access token names the org and AuthService compares it with the claims
        # of whichever proof it verified, so a mixed-org pair is refused.
        expected_org=_session_org_claim(params.access_token or params.refresh_token),
    )


async def consume_step_up(rpc: AuthRPC, params: ConsumeStepUpParams) -> None:
    payload = encode_string_fields(
        {
            1: params.token,
            2: params.subject,
            3: params.org_id,
            4: params.session_id,
            5: params.action,
        }
    )
    if params.permission:
        payload += b"\x30" + encode_varint(params.permission)
    # The org of the operator session that is asking for the action, not the org
    # of the proof: AuthService refuses before consuming when they differ.
    await _call_lifecycle(
        rpc,
        method=_CONSUME_STEP_UP_METHOD,
        payload=payload,
        expected_org=params.org_id,
    )


_TOTP_CALLER_PRECONDITIONS = frozenset({"totp not configured", "totp not enrolled"})


def _map_step_up_error(exc: grpc.aio.AioRpcError) -> AuthFailedError | AuthUnavailableError:
    """Map an issuance failure without adding an oracle: a refusal is one 401.

    Only the statuses AuthService uses to refuse the caller or the code itself
    are a failed step-up. ``FAILED_PRECONDITION`` carries both expected caller
    states (TOTP not configured or not enrolled, mapped to
    StepUpTOTPUnavailableError) and service misconfiguration (missing session
    JWT issuer or lifecycle, which stays AuthUnavailableError). Everything else
    — ``INTERNAL``, ``UNKNOWN``, ``UNAVAILABLE``, ``DEADLINE_EXCEEDED`` — is a
    degraded dependency: a caller who typed the correct code during an Auth blip
    must be told to retry, not told the code is wrong.
    """
    code = exc.code()
    if code == grpc.StatusCode.RESOURCE_EXHAUSTED:
        return StepUpAttemptLimitError("step-up attempt limit exceeded")
    if code == grpc.StatusCode.FAILED_PRECONDITION:
        details = exc.details() or ""
        if details in _TOTP_CALLER_PRECONDITIONS:
            return StepUpTOTPUnavailableError(details)
        return AuthUnavailableError("auth unavailable")
    if code in (
        grpc.StatusCode.UNAUTHENTICATED,
        grpc.StatusCode.PERMISSION_DENIED,
        grpc.StatusCode.INVALID_ARGUMENT,
    ):
        return AuthFailedError("step-up refused")
    return AuthUnavailableError("auth unavailable")


def _parse_issued_step_up(raw: bytes) -> IssuedStepUp:
    try:
        token = decode_string_field(raw, 1)
        expires_at = decode_timestamp_field(raw, 2)
    except (AuthCodecError, UnicodeDecodeError) as exc:
        raise AuthUnavailableError("auth step-up codec error") from exc
    if not token:
        raise AuthUnavailableError("auth step-up returned no token")
    return IssuedStepUp(token=token, expires_at=expires_at)


async def create_session_step_up(
    rpc: AuthRPC,
    params: CreateSessionStepUpParams,
    *,
    access_token: str,
    org_id: str,
) -> IssuedStepUp:
    """Verify TOTP against a verified operator access session and mint a proof.

    This is an org-scoped ``auth_lifecycle`` service-credential path: the call
    carries the lifecycle credential and ``x-ibex-expected-org`` so AuthService
    validates the access token, asserts its organization matches, and binds the
    issued proof to that session. The raw access token and TOTP code are never
    logged.
    """
    call = _UnaryCall(
        method=_CREATE_SESSION_STEP_UP_METHOD,
        payload=encode_string_fields(
            {
                1: org_id,
                2: access_token,
                3: params.code,
                4: params.action,
            }
        ),
        metadata=_lifecycle_metadata(rpc, org_id),
    )
    try:
        raw = await _unary_with_channel(rpc, call, timeout_message="auth step-up timeout")
    except grpc.aio.AioRpcError as exc:
        raise _map_step_up_error(exc) from exc
    return _parse_issued_step_up(raw)


async def create_step_up(
    rpc: AuthRPC, params: CreateStepUpParams, *, pat: str
) -> IssuedStepUp:
    """Verify a TOTP code and mint an action-bound proof for the bearer's own identity.

    Login authenticates as the PAT and the same applies here: AuthService's
    CreateStepUpToken asserts the caller is the user named in the request, so
    the call must carry the caller's own credential. A service credential would
    take the interceptor's service path and leave the caller context unset.
    """
    payload = encode_string_fields(
        {
            1: params.org_id,
            2: params.subject,
            3: params.code,
            4: params.session_id,
            5: params.action,
        }
    )
    call = _UnaryCall(
        method=_CREATE_STEP_UP_METHOD,
        payload=payload,
        metadata=(("authorization", f"Bearer {pat}"),),
    )
    try:
        raw = await _unary_with_channel(rpc, call, timeout_message="auth step-up timeout")
    except grpc.aio.AioRpcError as exc:
        raise _map_step_up_error(exc) from exc
    return _parse_issued_step_up(raw)


def _map_rpc_error(exc: grpc.aio.AioRpcError) -> AuthFailedError | AuthUnavailableError:
    if exc.code() in (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED):
        return AuthUnavailableError("auth unavailable")
    if exc.code() in (grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED):
        return AuthFailedError("invalid refresh token")
    logger.warning("auth refresh rpc failed code=%s", exc.code())
    return AuthUnavailableError("auth refresh failed")


def _map_issue_error(exc: grpc.aio.AioRpcError) -> AuthFailedError | AuthUnavailableError:
    """Map an issuance failure, reporting an unconfigured issuer as unavailable."""
    mapped = _map_rpc_error(exc)
    if exc.code() == grpc.StatusCode.FAILED_PRECONDITION:
        return AuthUnavailableError("auth session issuer unavailable")
    return mapped


def _parse_refreshed_session(raw: bytes) -> RefreshedSession:
    try:
        access = decode_string_field(raw, 1)
        refresh = decode_string_field(raw, 2)
    except (AuthCodecError, UnicodeDecodeError) as exc:
        raise AuthUnavailableError("auth refresh codec error") from exc
    if not access or not refresh:
        raise AuthUnavailableError("auth refresh returned incomplete tokens")
    return RefreshedSession(access_token=access, refresh_token=refresh)


async def issue_operator_session(rpc: AuthRPC, *, pat: str) -> RefreshedSession:
    """Issue an Auth-owned session pair for a validated PAT caller."""
    call = _UnaryCall(
        method=_ISSUE_METHOD,
        payload=b"",
        # Login authenticates as the PAT. Sending a service credential too would
        # take the auth interceptor's service path and leave the caller context
        # unset. Refresh (below) is the service path, and presents the issue
        # credential.
        metadata=(("authorization", f"Bearer {pat}"),),
    )
    try:
        raw = await _unary_with_channel(rpc, call, timeout_message="auth session issue timeout")
    except grpc.aio.AioRpcError as exc:
        raise _map_issue_error(exc) from exc
    return _parse_refreshed_session(raw)


async def _call_issue_operator_session(
    rpc: AuthRPC, *, refresh_token: str, expected_org: str
) -> bytes:
    try:
        payload = encode_issue_with_refresh(refresh_token)
        call = _UnaryCall(
            method=_ISSUE_METHOD,
            payload=payload,
            metadata=(
                (_SERVICE_TOKEN_HEADER, _service_token_for(rpc, expected_org, "issue")),
                (_EXPECTED_ORG_HEADER, expected_org),
            ),
        )
        return await _unary_with_channel(rpc, call, timeout_message="auth refresh timeout")
    except grpc.aio.AioRpcError as exc:
        raise _map_rpc_error(exc) from exc
    except AuthCodecError as exc:
        raise AuthUnavailableError("auth refresh codec error") from exc


async def refresh_operator_session(
    rpc: AuthRPC, *, refresh_token: str, expected_org: str | None = None
) -> RefreshedSession:
    """Call Auth IssueOperatorSession with refresh_token (no PAT bearer).

    The asserted org selects the per-org issue credential and must equal the
    refresh token's org; AuthService verifies the token and compares both
    before rotating the pair.
    """
    org_id = expected_org if expected_org is not None else _session_org_claim(refresh_token)
    raw = await _call_issue_operator_session(
        rpc, refresh_token=refresh_token, expected_org=org_id
    )
    return _parse_refreshed_session(raw)
