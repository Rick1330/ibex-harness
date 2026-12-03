"""HTTP-level tenant isolation for the operator timeseries route.

Split out of ``test_operator_route_tenancy.py`` because that module already carries
four responsibilities at the cohesion threshold; the subject here is one route and
one property: the org bound to a series is the org of the calling session, and it
travels as a ClickHouse parameter rather than in the statement text.

The ``two_tenant_operator`` fixture (``tests/integration/conftest.py``) provides the
two orgs and their authenticated clients.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from tests.integration.conftest import TwoTenantOperator

pytestmark = pytest.mark.integration


def _get_json(
    client: TestClient,
    path: str,
    params: dict[str, str] | None = None,
) -> dict[str, object]:
    """GET one operator path and require a 200 with a JSON body."""
    response = client.get(path, params=params)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def test_timeseries_binds_the_cookie_org_into_every_clickhouse_query(
    two_tenant_operator: TwoTenantOperator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Org A's series carries A's counts only, and every statement binds one org.

    The org travels as a ClickHouse parameter, never inside the statement text; the
    stub answers with the counts of the org named in ``params``, so a route that
    dropped or mis-bound ``org_id`` would surface the other tenant's numbers in the
    response instead of being silently filtered.
    """
    tenancy = two_tenant_operator
    statements: list[str] = []
    bindings: list[dict[str, str]] = []
    counts = {
        str(tenancy.org_a): {"runs": "3", "errors": "1", "n": "3"},
        str(tenancy.org_b): {"runs": "99", "errors": "7", "n": "99"},
    }

    async def _fake_clickhouse(
        _dsn: str,
        sql: str,
        _call: object,
        *,
        params: dict[str, str] | None = None,
        **_kwargs: object,
    ) -> tuple[int, str]:
        statements.append(sql)
        bindings.append(dict(params or {}))
        row = counts[bindings[-1]["org"]]
        epoch = int(datetime.fromisoformat(to_value["from"]).timestamp())
        return 200, json.dumps({"bucket_epoch": str(epoch), **row})

    to_moment = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    from_moment = to_moment - timedelta(hours=2)
    to_value = {
        "from": from_moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "to": to_moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bucket": "1h",
    }
    params = {"metric": "runs", **to_value}
    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr(
        "app.services.operator_timeseries.post_clickhouse_sql", _fake_clickhouse
    )

    body_a = _get_json(tenancy.client_a, "/v1/operator/timeseries", params=params)
    body_b = _get_json(tenancy.client_b, "/v1/operator/timeseries", params=params)

    assert len(statements) == 2
    assert [binding["org"] for binding in bindings] == [
        str(tenancy.org_a),
        str(tenancy.org_b),
    ]
    # The org is a parameter, never text inside the statement.
    assert str(tenancy.org_a) not in statements[0]
    assert str(tenancy.org_b) not in statements[0]
    assert str(tenancy.org_b) not in statements[1]

    runs_a, errors_a = body_a["series"]
    runs_b, errors_b = body_b["series"]
    assert [point["value"] for point in runs_a["points"]] == [3, 0]
    assert [point["value"] for point in errors_a["points"]] == [1, 0]
    assert [point["value"] for point in runs_b["points"]] == [99, 0]
    assert [point["value"] for point in errors_b["points"]] == [7, 0]
