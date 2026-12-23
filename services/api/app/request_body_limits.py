"""Management API request body limit configuration."""

from __future__ import annotations

import re
from typing import Any

from apierror_py import BodyLimitConfig

from app.config import Settings
from app.reqid import require_current

_RATE_CARD_VERSION_PATH = re.compile(
    r"^/v1/organizations/[^/]+/rate-cards/[^/]+/versions/?$"
)


def build_body_limit_config(settings: Settings) -> BodyLimitConfig:
    """Build shared body-limit middleware config from API settings."""

    def limit_for_scope(scope: dict[str, Any]) -> int:
        method = str(scope.get("method", "")).upper()
        path = str(scope.get("path", ""))
        if method == "POST" and _RATE_CARD_VERSION_PATH.match(path) is not None:
            return settings.max_rate_card_version_request_body_bytes
        return settings.max_request_body_bytes

    return BodyLimitConfig(
        max_body_bytes=settings.max_request_body_bytes,
        docs_base_url=settings.docs_base_url,
        request_id=require_current,
        limit_for_scope=limit_for_scope,
    )
