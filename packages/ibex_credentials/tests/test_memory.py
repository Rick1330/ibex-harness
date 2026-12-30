"""Contract tests for the shared memory credential parser."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from ibex_credentials import MemoryCredentialLookup, parse_memory_credentials

_FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "infra/testing/memory_credential_contract_cases.json"
)
_ENV = "IBEX_TEST_MEMORY_CREDENTIALS"


def _cases() -> dict:
    return json.loads(_FIXTURE.read_text())


def _valid_token() -> str:
    return f"ibex_pat_{uuid4()}_abcdefghijklmnop"


def test_shared_contract_accepts() -> None:
    for case in _cases()["accepted"]:
        lookup = parse_memory_credentials(case["raw"], _ENV)
        assert lookup.resolve(UUID(case["org_id"]), UUID(case["agent_id"])) == case["token"]
        assert lookup.keys() == ((UUID(case["org_id"]), UUID(case["agent_id"])),)
        assert case["token"] not in repr(lookup)


def test_shared_contract_rejects() -> None:
    for case in _cases()["rejected"]:
        with pytest.raises(ValueError, match=case["reason"]):
            parse_memory_credentials(case["raw"], _ENV)


def test_lookup_empty_bool_and_tokens() -> None:
    empty = MemoryCredentialLookup.empty()
    assert not empty
    assert empty.tokens() == ()
    token = _valid_token()
    lookup = parse_memory_credentials(
        json.dumps(
            [{"org_id": str(uuid4()), "agent_id": str(uuid4()), "token": token}]
        ),
        _ENV,
    )
    assert lookup
    assert lookup.tokens() == (token,)
