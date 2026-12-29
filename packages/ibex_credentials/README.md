# ibex-credentials

Strict parsers for IBEX per-org/per-agent service credential maps.

The maps are JSON lists of `{org_id, agent_id, token}` entries supplied through
environment variables such as `IBEX_CONTEXT_MEMORY_CREDENTIALS` and
`IBEX_WORKER_MEMORY_CREDENTIALS`. Parsing validates canonical UUIDs, PAT shape,
bounded size and count, and duplicate keys or tokens. A lookup selects the exact
`(org_id, agent_id)` entry. A non-empty map is exact-key-only: an unmapped pair
never falls back to a legacy single token. The legacy token is used only when
the map is empty or absent. No error message or `repr` includes a token.

Both the context and worker services depend on this package so the two lookups
cannot drift.
