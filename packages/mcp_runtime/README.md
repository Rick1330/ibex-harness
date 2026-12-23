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

## Dependencies

The package depends on the first-party, in-repo `apierror-py` path package
(already used by the API and memory services). It is needed so the API, memory,
and MCP services share one reviewed pure-ASGI 413 IBEX error-envelope and
body-limit parser: the Python standard library does not provide the IBEX
envelope, and duplicating the security-critical parser would let the
implementations drift. No new third-party runtime or transitive dependencies are
added; the wheel is built in-repo, and maintenance is shared with the API and
memory services.
