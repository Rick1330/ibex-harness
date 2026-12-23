"""Typed response contracts for the provisional operator session endpoints."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from app.schemas.response_base import ClosedResponseModel


class OperatorSessionLoginResponse(ClosedResponseModel):
    status: Literal["ok"]
    provisional: bool
    org_id: UUID
    csrf_token: str
    warning: str | None = None


class OperatorSessionRefreshResponse(ClosedResponseModel):
    status: Literal["ok"]
    provisional: bool
    org_id: UUID | None = None
    csrf_token: str


class OperatorSessionMeResponse(ClosedResponseModel):
    auth: Literal["cookie", "bearer"]
    org_id: UUID
    sub: str | None = None
    provisional: bool


class OperatorSessionLogoutResponse(ClosedResponseModel):
    status: Literal["ok"]
