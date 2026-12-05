"""Live-Postgres proof that the operator read routes enforce permission bit 19.

The unit suites exercise ``require_operator_metadata_session`` against a mocked
engine, so they cannot show that a real login session carries the bitmap the
route checks. This test logs in twice against the same org: once with ``ADMIN``
alone (``OPERATOR_METADATA_READ`` absent) and once with ``ADMIN |
OPERATOR_METADATA_READ``, so bit 19 is the only difference, plus a foreign
tenant for the cross-tenant 404 leg. The no-bit-19 403 is paired with a 200 on
``/v1/operator/session/me``, so the rejection is proven to be an authorization
decision and not an authentication failure.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

# Deliberate, recorded exception: this imports a private helper from a sibling
# test module so the authz suite seeds the same row shapes as the tenancy suite
# without duplicating five INSERT builders. Test-only; no production surface.
# Do not move ``_seed_tenant_rows`` in this change; if it graduates, give it a
# public name in a shared test-support module instead.
from tests.integration.test_operator_route_tenancy import _seed_tenant_rows

if TYPE_CHECKING:
    from tests.integration.conftest import OperatorAuthzVariants

pytestmark = pytest.mark.integration

_METADATA_ROUTES = (
    "/v1/operator/context",
    "/v1/operator/agents",
    "/v1/operator/memories",
    "/v1/operator/sessions",
)


@pytest.mark.asyncio
async def test_operator_metadata_read_bit_is_required(
    operator_authz_variants: OperatorAuthzVariants,
) -> None:
    """A logged-in session without bit 19 gets 403; the same org with it gets 200."""
    variants = operator_authz_variants
    await _seed_tenant_rows(variants, variants.org_a, label="authz-alpha")
    foreign = await _seed_tenant_rows(variants, variants.org_b, label="authz-bravo")

    # Authentication control: the PAT without bit 19 still produces a valid
    # session. Without this, the 403 below could be a rejected session (401)
    # dressed up as a permission failure.
    me = variants.no_metadata_client.get("/v1/operator/session/me")
    assert me.status_code == 200, me.text
    assert me.json()["org_id"] == str(variants.org_a)

    for path in _METADATA_ROUTES:
        denied = variants.no_metadata_client.get(path)
        assert denied.status_code == 403, (path, denied.text)
        assert denied.json()["error"]["code"] == "INSUFFICIENT_PERMISSIONS", (
            path,
            denied.text,
        )
        # A step-up refusal uses the same INSUFFICIENT_PERMISSIONS code. In
        # ``app/authz.py`` a missing bit raises
        # ``INSUFFICIENT_PERMISSIONS_MSG = "Insufficient permissions"``, whereas
        # a present-but-step-up bit raises "Step-up authentication required".
        # Pin the former so a step-up regression cannot masquerade as bit 19.
        assert denied.json()["error"]["message"] == "Insufficient permissions", (
            path,
            denied.text,
        )

    # Positive control: the same org and user reads succeed once bit 19 is set.
    for path in _METADATA_ROUTES:
        allowed = variants.full_client.get(path)
        assert allowed.status_code == 200, (path, allowed.text)

    # The foreign rows exist (their own tenant can read them), but a permitted
    # cross-tenant read is a 404, never a 403 or an existence leak.
    foreign_paths = (
        (f"/v1/operator/agents/{foreign.agent}", foreign.agent),
        (f"/v1/operator/memories/{foreign.memory}", foreign.memory),
        (f"/v1/operator/sessions/{foreign.session}", foreign.session),
    )
    # Fields the foreign tenant's records actually carry: the org id, the org
    # name and slug, and the owning user's email. A permitted-but-cross-tenant
    # 404 must reveal none of them, in the body or in any response header.
    leak_markers = (
        str(variants.org_b),
        variants.org_b_name,
        variants.org_b_slug,
        variants.org_b_email,
    )
    for path, foreign_id in foreign_paths:
        owned = variants.foreign_client.get(path)
        assert owned.status_code == 200, (path, owned.text)
        assert owned.json()["id"] == str(foreign_id), (path, owned.text)
        denied = variants.full_client.get(path)
        assert denied.status_code == 404, (path, denied.text)
        assert denied.json()["error"]["code"] == "NOT_FOUND", (path, denied.text)
        header_text = " ".join(dict(denied.headers).values())
        for marker in (str(foreign_id), *leak_markers):
            assert marker not in denied.text, (path, marker, denied.text)
            assert marker not in header_text, (path, marker, header_text)
