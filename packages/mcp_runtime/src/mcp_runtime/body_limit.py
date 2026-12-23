"""Whole-request body size cap shared by the IBEX MCP services."""

from __future__ import annotations

from apierror_py.body_limit import BodyLimitConfig, BodyLimitMiddleware

__all__ = ["BodyLimitConfig", "BodyLimitMiddleware"]
