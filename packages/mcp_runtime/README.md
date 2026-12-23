# mcp-runtime

Shared ASGI runtime primitives for the IBEX MCP memory and operator services:

- golden-signal HTTP metrics (with route collapsing for `/mcp`)
- fail-closed bearer authentication middleware
- whole-request body size cap with the IBEX 413 error envelope (`apierror-py`)
- org-scoped calendar-minute rate limiting (Redis Lua, fail-open only in development)

The package is intentionally transport-agnostic and contains no service-specific
configuration or audit event schemas; services inject those through callbacks.

`mcp_runtime.testing` is test-only support shared by the MCP service suites and
must not be imported by runtime code.
