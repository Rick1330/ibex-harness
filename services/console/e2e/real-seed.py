"""Seed the two real organisations with one session and one memory each.

Test-only helper for ``real-stack.mjs``. It connects to the same PostgreSQL the
API reads, as the migration owner (which bypasses RLS for fixture setup), and
inserts the minimum rows the operator detail reads project:

* ``ibex_core.sessions``  — id, org, agent, external id, model, provider
* ``ibex_core.memories``  — id, org, agent, session, content, hash, tokens

It creates nothing else and deletes nothing. The launcher passes the owner DSN
through the environment (never argv) and the tenant ids through a 0600 JSON
file. ``asyncpg`` is already an API dependency; this adds no package.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

import asyncpg


async def seed(conn: asyncpg.Connection, tenant: dict[str, str]) -> None:
    await conn.execute(
        """
        INSERT INTO ibex_core.sessions
            (id, org_id, agent_id, external_id, status, model, provider)
        VALUES ($1::uuid, $2::uuid, $3::uuid, $4, 'active', 'gpt-4o', 'openai')
        ON CONFLICT DO NOTHING
        """,
        tenant["sessionId"],
        tenant["orgId"],
        tenant["agentId"],
        tenant["sessionExternalId"],
    )
    await conn.execute(
        """
        INSERT INTO ibex_core.memories
            (id, org_id, agent_id, session_id, content, content_hash, content_tokens)
        VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, $5, $6, $7)
        ON CONFLICT DO NOTHING
        """,
        tenant["memoryId"],
        tenant["orgId"],
        tenant["agentId"],
        tenant["sessionId"],
        f'{tenant["name"]} seed memory: {tenant["key"]} tenant record.',
        tenant["contentHash"],
        len(tenant["name"].split()) + 6,
    )


async def main() -> int:
    path = os.environ.get("IBEX_REAL_SEED_FILE", "")
    dsn = os.environ.get("IBEX_REAL_OWNER_DSN", "")
    if not path or not dsn:
        print("seed: IBEX_REAL_SEED_FILE and IBEX_REAL_OWNER_DSN are required", file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as handle:
        spec = json.load(handle)
    conn = await asyncpg.connect(dsn=dsn.replace("postgres://", "postgresql://", 1))
    try:
        for tenant in spec["tenants"]:
            await seed(conn, tenant)
    finally:
        await conn.close()
    print(f"seed: {len(spec['tenants'])} tenants ready")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
