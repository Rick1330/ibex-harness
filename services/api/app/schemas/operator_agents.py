"""Public operator agent read models.

The operator projection deliberately omits ``org_id``, ``config``, and
``metadata``: the browser does not need tenant authority or free-form
configuration to render the agent lifecycle.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.schemas.agents import AgentResponse, AgentStatus, SlugStr, TagStr
from app.schemas.response_base import OperatorResponseModel


class OperatorAgent(OperatorResponseModel):
    id: UUID
    slug: SlugStr
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4096)
    status: AgentStatus
    default_provider: str | None = Field(default=None, min_length=1, max_length=64)
    default_model: str | None = Field(default=None, min_length=1, max_length=128)
    tags: list[TagStr] = Field(default_factory=list, max_length=32)
    total_sessions: int = Field(default=0, ge=0)
    total_memories: int = Field(default=0, ge=0)
    total_tokens_used: int = Field(default=0, ge=0)
    last_active_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_agent(cls, agent: AgentResponse) -> OperatorAgent:
        return cls.model_validate(agent)
