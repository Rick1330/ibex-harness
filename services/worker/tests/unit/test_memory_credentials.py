"""Worker memory credential lookup tests, pinned to the shared contract fixture."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.credentials.memory_credentials import (
    MemoryCredentialLookup,
    parse_memory_credentials,
)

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


def _valid_token() -> str:
    return f"ibex_pat_{uuid4()}_abcdefghijklmnop"


def test_lookup_empty_bool_and_tokens() -> None:
    empty = MemoryCredentialLookup.empty()
    assert not empty
    assert empty.tokens() == ()
    token = _valid_token()
    lookup = parse_memory_credentials(
        json.dumps(
            [{"org_id": str(uuid4()), "agent_id": str(uuid4()), "token": token}]
        )
    )
    assert lookup
    assert lookup.tokens() == (token,)


def test_parser_rejects_size_count_and_malformed_entries() -> None:
    org, agent, token = uuid4(), uuid4(), _valid_token()
    entry = {"org_id": str(org), "agent_id": str(agent), "token": token}
    cases = [
        ("[" + " " * (512 * 1024) + "]", "maximum size"),
        (json.dumps([{} for _ in range(1025)]), "at most"),
        ("{}", "JSON list"),
        (
            json.dumps(
                [
                    entry,
                    {"org_id": str(uuid4()), "agent_id": str(uuid4()), "token": token},
                ]
            ),
            "repeats a token value",
        ),
        (json.dumps([{"org_id": str(org), "agent_id": str(agent)}]), "exactly"),
        (json.dumps([{**entry, "token": 123}]), "token must be a string"),
        (json.dumps([{**entry, "org_id": 123}]), "org_id must be a canonical UUID"),
        (json.dumps([{**entry, "org_id": "not-a-uuid"}]), "org_id must be a canonical UUID"),
        (json.dumps([{**entry, "org_id": "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"}]), "org_id must be a canonical UUID"),
    ]
    for raw, match in cases:
        with pytest.raises(ValueError, match=match):
            parse_memory_credentials(raw)
