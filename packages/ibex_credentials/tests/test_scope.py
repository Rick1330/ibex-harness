"""Contract tests for the shared served-scope parser."""

from __future__ import annotations

import json
from uuid import UUID, uuid4

import pytest

from ibex_credentials import (
    MAX_SCOPE_ENTRIES,
    ServedScope,
    parse_served_scopes,
    resolve_served_scope,
)

_ENV = "IBEX_TEST_SERVED_SCOPES"
_MAP_ENV = "IBEX_TEST_MAP_CREDENTIALS"


def _pair() -> dict[str, str]:
    return {"org_id": str(uuid4()), "agent_id": str(uuid4())}


def test_blank_scope_is_unset() -> None:
    assert parse_served_scopes("", _ENV) is None
    assert parse_served_scopes("   \n", _ENV) is None


def test_valid_scope_allows_only_declared_pairs() -> None:
    first, second = _pair(), _pair()
    raw = "  " + json.dumps([first, second]) + "  "
    scope = parse_served_scopes(raw, _ENV)
    assert scope is not None
    assert scope
    assert len(scope) == 2
    from uuid import UUID

    assert scope.allows(UUID(first["org_id"]), UUID(first["agent_id"]))
    assert scope.allows(UUID(second["org_id"]), UUID(second["agent_id"]))
    assert not scope.allows(UUID(first["org_id"]), UUID(second["agent_id"]))
    assert scope.pairs() == frozenset(
        {
            (UUID(first["org_id"]), UUID(first["agent_id"])),
            (UUID(second["org_id"]), UUID(second["agent_id"])),
        }
    )


def test_explicit_empty_list_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one") as exc:
        parse_served_scopes("[]", _ENV)
    assert _ENV in str(exc.value)


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ("not json", "valid JSON"),
        ("{}", "JSON list"),
        ("[1]", "exactly org_id and agent_id"),
        (json.dumps([{**_pair(), "extra": "x"}]), "exactly org_id and agent_id"),
        (json.dumps([{"org_id": str(uuid4())}]), "exactly org_id and agent_id"),
        (json.dumps([{"org_id": 123, "agent_id": str(uuid4())}]), "canonical UUID"),
        (json.dumps([{"org_id": "not-a-uuid", "agent_id": str(uuid4())}]), "canonical UUID"),
        (
            json.dumps(
                [
                    {
                        "org_id": str(uuid4()).upper(),
                        "agent_id": str(uuid4()),
                    }
                ]
            ),
            "canonical UUID",
        ),
        (
            json.dumps(
                [{"org_id": f" {uuid4()}", "agent_id": str(uuid4())}]
            ),
            "canonical UUID",
        ),
    ],
)
def test_malformed_entries_name_env_and_field_only(raw: str, match: str) -> None:
    with pytest.raises(ValueError, match=match) as exc:
        parse_served_scopes(raw, _ENV)
    assert _ENV in str(exc.value)
    assert raw not in str(exc.value)


def test_duplicate_pair_is_rejected_without_echoing_values() -> None:
    pair = _pair()
    raw = json.dumps([pair, pair])
    with pytest.raises(ValueError, match="entry 1 repeats an org_id/agent_id pair") as exc:
        parse_served_scopes(raw, _ENV)
    assert pair["org_id"] not in str(exc.value)
    assert pair["agent_id"] not in str(exc.value)


def test_scope_accepts_max_entries_and_rejects_more() -> None:
    pairs = [_pair() for _ in range(MAX_SCOPE_ENTRIES)]
    scope = parse_served_scopes(json.dumps(pairs), _ENV)
    assert scope is not None
    assert len(scope) == MAX_SCOPE_ENTRIES
    payload = [_pair() for _ in range(MAX_SCOPE_ENTRIES + 1)]
    with pytest.raises(ValueError, match="at most"):
        parse_served_scopes(json.dumps(payload), _ENV)


def test_oversized_scope_is_rejected() -> None:
    with pytest.raises(ValueError, match="maximum size"):
        parse_served_scopes("[" + " " * (128 * 1024) + "]", _ENV)


def test_served_scope_repr_hides_pairs() -> None:
    pair = _pair()
    scope = parse_served_scopes(json.dumps([pair]), _ENV)
    assert scope is not None
    assert pair["org_id"] not in repr(scope)
    assert pair["agent_id"] not in repr(scope)
    assert ServedScope.from_pairs([]).pairs() == frozenset()


def _keys(*pairs: dict[str, str]) -> tuple[tuple[UUID, UUID], ...]:
    return tuple(
        (UUID(pair["org_id"]), UUID(pair["agent_id"])) for pair in pairs
    )


def test_resolve_served_scope_defaults_to_map_keys() -> None:
    pair = _pair()
    keys = _keys(pair)
    scope = resolve_served_scope("", _ENV, keys, _MAP_ENV)
    assert scope is not None
    assert scope.allows(*keys[0])
    assert resolve_served_scope("", _ENV, (), _MAP_ENV) is None
    assert resolve_served_scope(json.dumps([pair]), _ENV, (), _MAP_ENV) is not None


def test_resolve_served_scope_rejects_map_key_outside_scope() -> None:
    first, second = _pair(), _pair()
    keys = _keys(first, second)
    with pytest.raises(ValueError) as exc:
        resolve_served_scope(json.dumps([first]), _ENV, keys, _MAP_ENV)
    message = str(exc.value)
    assert message == (
        f"{_MAP_ENV} entry 1 org_id/agent_id is outside {_ENV}"
    )
    assert second["org_id"] not in message
    assert second["agent_id"] not in message
