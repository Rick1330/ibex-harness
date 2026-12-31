"""Read-only audit-ledger query for the real-stack agent mutation journey.

Test-only helper for ``real-agent-mutation-journey.spec.ts``. It connects to the
fixture PostgreSQL as the owner role only to read, with an explicit
``org_id`` predicate, the latest operator agent lifecycle rows for one agent and
to prove no row in the foreign organization references that agent. It returns
JSON on stdout; it never prints the DSN, actor, token, TOTP code, or the raw
step-up proof id.

The DSN comes from ``--dsn`` or the environment (``IBEX_AGENT_AUDIT_DSN``, then
``IBEX_REAL_DSN``) and defaults to the fixture's loopback test database. Keep the
DSN out of argv where possible: prefer the environment.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from typing import Any
from uuid import UUID

import asyncpg

DEFAULT_DSN = "postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable"
LIFECYCLE_ACTIONS = (
    "operator.agent.activate",
    "operator.agent.pause",
    "operator.agent.archive",
)
LATEST_LIMIT = 10

_ROWS_SQL = """
SELECT seq, action, purpose, policy_result, object_type, object_id, request_id, payload
FROM ibex_core.privacy_audit_ledger
WHERE org_id = CAST($1 AS uuid)
  AND object_type = 'agent'
  AND action = ANY($3::text[])
  AND (object_id = $2::text OR payload->>'agent_id' = $2::text)
ORDER BY seq DESC
LIMIT 10
"""

_COUNT_SQL = """
SELECT count(*)
FROM ibex_core.privacy_audit_ledger
WHERE org_id = CAST($1 AS uuid)
  AND object_type = 'agent'
  AND action = ANY($3::text[])
  AND (object_id = $2::text OR payload->>'agent_id' = $2::text)
"""

_FOREIGN_COUNT_SQL = """
SELECT count(*)
FROM ibex_core.privacy_audit_ledger
WHERE org_id = CAST($1 AS uuid)
  AND (object_id = $2::text OR payload->>'agent_id' = $2::text)
"""


def _parse_uuid(value: str, label: str) -> str:
    try:
        return str(UUID(value.strip()))
    except (AttributeError, ValueError):
        raise SystemExit(f"audit query: {label} must be a UUID") from None


def _resolve_dsn(cli_value: str | None) -> str:
    raw = (
        cli_value
        or os.environ.get("IBEX_AGENT_AUDIT_DSN")
        or os.environ.get("IBEX_REAL_DSN")
        or DEFAULT_DSN
    ).strip()
    if not raw:
        raise SystemExit("audit query: DSN is empty")
    return re.sub(r"^postgres(?:ql)?(?:\+asyncpg)?://", "postgresql://", raw, count=1)


def _safe_error(error: Exception) -> str:
    message = str(error)
    message = re.sub(r"postgres(?:ql)?://[^@\s]+@", "postgresql://<redacted>@", message)
    return f"{type(error).__name__}: {message}"


def _payload_record(raw: Any) -> tuple[list[str], dict[str, Any]]:
    payload = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(payload, dict):
        payload = {}
    keys = sorted(str(key) for key in payload)
    step_up_jti = payload.get("step_up_jti")
    idempotency_keyed = payload.get("idempotency_keyed")
    record = {
        "agent_id": payload.get("agent_id"),
        "action": payload.get("action"),
        "status_after": payload.get("status_after"),
        "step_up_jti_present": isinstance(step_up_jti, str) and len(step_up_jti.strip()) > 0,
        "idempotency_keyed": idempotency_keyed if isinstance(idempotency_keyed, bool) else None,
    }
    return keys, record


def _row_record(row: Any) -> dict[str, Any]:
    keys, payload = _payload_record(row["payload"])
    request_id = row["request_id"]
    return {
        "seq": int(row["seq"]),
        "action": row["action"],
        "purpose": row["purpose"],
        "policy_result": row["policy_result"],
        "object_type": row["object_type"],
        "object_id": row["object_id"],
        "request_id_present": isinstance(request_id, str) and len(request_id.strip()) > 0,
        "payload_keys": keys,
        "payload": payload,
    }


async def _query(
    dsn: str, org_id: str, agent_id: str, foreign_org_id: str
) -> dict[str, Any]:
    conn = await asyncpg.connect(dsn=dsn, timeout=15, command_timeout=15)
    try:
        # The helper is read-only by contract, not just by convention. The
        # explicit org predicate keeps the lookup tenant-scoped even on the
        # owner login that bypasses RLS.
        await conn.execute("SET default_transaction_read_only = on")
        rows = await conn.fetch(_ROWS_SQL, org_id, agent_id, list(LIFECYCLE_ACTIONS))
        total = await conn.fetchval(_COUNT_SQL, org_id, agent_id, list(LIFECYCLE_ACTIONS))
        foreign_total = await conn.fetchval(_FOREIGN_COUNT_SQL, foreign_org_id, agent_id)
    finally:
        await conn.close()
    return {
        "org_id": org_id,
        "agent_id": agent_id,
        "foreign_org_id": foreign_org_id,
        "read_only": True,
        "total_rows": int(total or 0),
        "rows": [_row_record(row) for row in rows[:LATEST_LIMIT]],
        "foreign_org_rows_referencing_agent": int(foreign_total or 0),
    }


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="read-only operator agent audit query")
    parser.add_argument("--org-id", required=True)
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--foreign-org-id", required=True)
    parser.add_argument("--dsn", default=None)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = _parse_args(argv)
    org_id = _parse_uuid(args.org_id, "--org-id")
    agent_id = _parse_uuid(args.agent_id, "--agent-id")
    foreign_org_id = _parse_uuid(args.foreign_org_id, "--foreign-org-id")
    dsn = _resolve_dsn(args.dsn)
    try:
        result = asyncio.run(_query(dsn, org_id, agent_id, foreign_org_id))
    except Exception as error:  # noqa: BLE001 - sanitized at the boundary
        print(f"audit query failed: {_safe_error(error)}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
