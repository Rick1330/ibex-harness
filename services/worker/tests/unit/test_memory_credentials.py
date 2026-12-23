"""Worker memory credential lookup tests, pinned to the shared contract fixture."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

import pytest

from app.credentials.memory_credentials import parse_memory_credentials

_FIXTURE = (
    Path(__file__).resolve().parents[4]
    / "infra/testing/memory_credential_contract_cases.json"
)


def _cases() -> dict:
    return json.loads(_FIXTURE.read_text())


def test_shared_contract_accepts() -> None:
    for case in _cases()["accepted"]:
        lookup = parse_memory_credentials(case["raw"])
        assert (
            lookup.resolve(UUID(case["org_id"]), UUID(case["agent_id"])) == case["token"]
        )
        assert case["token"] not in repr(lookup)


def test_shared_contract_rejects() -> None:
    for case in _cases()["rejected"]:
        with pytest.raises(ValueError, match=case["reason"]):
            parse_memory_credentials(case["raw"])
