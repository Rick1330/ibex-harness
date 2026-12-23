"""Policy-snapshot startup configuration and verifier wiring tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from policy_fixture_support import (
    FIXED_NOW,
    KEY_ID,
    cached_signing_key,
    key_set_json,
    make_claims,
    make_envelope,
    public_pem,
)
from server_test_support import settings as support_settings

from app.policy_config import build_policy_snapshot_verifier
from app.policy_snapshot import PolicySnapshotError, PolicySnapshotVerifier

ORG_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
AGENT_ID = "12345678-1234-4abc-8def-1234567890ab"


def _cfg(**overrides: object):
    return support_settings(**overrides)


def _claims() -> dict[str, object]:
    return make_claims(ORG_ID, AGENT_ID)


def test_config_development_unconfigured_allows_legacy() -> None:
    assert build_policy_snapshot_verifier(_cfg()) is None


def test_config_development_configured_builds_verifier() -> None:
    key = cached_signing_key()
    cfg = _cfg(policy_public_keys=key_set_json(KEY_ID, public_pem(key)))
    verifier = build_policy_snapshot_verifier(cfg)
    assert isinstance(verifier, PolicySnapshotVerifier)
    env = make_envelope(key, _claims())
    assert verifier.verify(
        env,
        expected_org_id=ORG_ID,
        expected_agent_id=AGENT_ID,
        now=FIXED_NOW,
    ).org_id == ORG_ID


def test_config_inline_keys_win_over_file(tmp_path: Path) -> None:
    key = cached_signing_key()
    cfg = _cfg(
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_public_keys_file=str(tmp_path / "missing.json"),
    )
    assert build_policy_snapshot_verifier(cfg) is not None
    bad_inline = _cfg(
        policy_public_keys="not-json",
        policy_public_keys_file=str(tmp_path / "valid.json"),
    )
    (tmp_path / "valid.json").write_text(
        key_set_json(KEY_ID, public_pem(key)), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS is invalid"):
        build_policy_snapshot_verifier(bad_inline)


def test_config_file_keys_load_and_validate(tmp_path: Path) -> None:
    key = cached_signing_key()
    valid_path = tmp_path / "keys.json"
    valid_path.write_text(key_set_json(KEY_ID, public_pem(key)), encoding="utf-8")
    cfg = _cfg(policy_public_keys_file=str(valid_path))
    verifier = build_policy_snapshot_verifier(cfg)
    assert isinstance(verifier, PolicySnapshotVerifier)

    cfg_missing = _cfg(policy_public_keys_file=str(tmp_path / "no"))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE") as exc:
        build_policy_snapshot_verifier(cfg_missing)
    assert str(tmp_path / "no") not in str(exc.value)
    empty_path = tmp_path / "empty.json"
    empty_path.write_text("  \n", encoding="utf-8")
    cfg_empty = _cfg(policy_public_keys_file=str(empty_path))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE is empty"):
        build_policy_snapshot_verifier(cfg_empty)
    bad_path = tmp_path / "bad.json"
    marker = "SECRET-PEM-marker"
    bad_path.write_text(f'{{"k":"{marker}"}}', encoding="utf-8")
    cfg_bad = _cfg(policy_public_keys_file=str(bad_path))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE") as exc:
        build_policy_snapshot_verifier(cfg_bad)
    assert marker not in str(exc.value)
    assert "BEGIN" not in str(exc.value)


def test_config_invalid_inline_key_material_never_echoes_content() -> None:
    marker = "SECRET-INLINE-marker"
    cfg = _cfg(policy_public_keys=json.dumps({KEY_ID: marker}))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS is invalid") as exc:
        build_policy_snapshot_verifier(cfg)
    assert marker not in str(exc.value)
    assert KEY_ID not in str(exc.value)


def test_config_revoked_or_epoch_floor_requires_keys_in_development() -> None:
    cfg_revoked = _cfg(policy_revoked_key_ids="old-key")
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS") as exc:
        build_policy_snapshot_verifier(cfg_revoked)
    assert "IBEX_CONTEXT_POLICY_PUBLIC_KEYS" in str(exc.value)
    cfg_epoch = _cfg(policy_min_epoch=2)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH") as exc:
        build_policy_snapshot_verifier(cfg_epoch)
    assert "IBEX_CONTEXT_POLICY_PUBLIC_KEYS" in str(exc.value)


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_config_protected_profiles_require_keys_and_epoch_floor(environment: str) -> None:
    cfg_no_keys = _cfg(environment=environment)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS") as exc:
        build_policy_snapshot_verifier(cfg_no_keys)
    assert "IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE" in str(exc.value)
    key = cached_signing_key()
    cfg_with_keys = _cfg(
        environment=environment,
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_min_epoch=0,
    )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH") as exc:
        build_policy_snapshot_verifier(cfg_with_keys)
    assert "IBEX_CONTEXT_POLICY_MIN_EPOCH" in str(exc.value)
    cfg_ok = _cfg(
        environment=environment,
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_min_epoch=1,
    )
    assert isinstance(build_policy_snapshot_verifier(cfg_ok), PolicySnapshotVerifier)


def test_config_rejects_invalid_environment_and_epoch_values() -> None:
    for environment in ["prod", "DEVELOPMENT", "", None, 1]:
        cfg = _cfg(environment=environment)
        with pytest.raises(ValueError, match="IBEX_ENV"):
            build_policy_snapshot_verifier(cfg)
    for min_epoch in [-1, True, 1 << 63]:
        cfg = _cfg(policy_min_epoch=min_epoch)
        with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH"):
            build_policy_snapshot_verifier(cfg)
    key = cached_signing_key()
    # Whitespace-only revoked CSV normalizes to no revoked ids.
    verifier = build_policy_snapshot_verifier(
        _cfg(
            policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
            policy_revoked_key_ids=" , ",
        )
    )
    assert verifier is not None


def test_config_rejects_non_string_policy_settings() -> None:
    cfg_inline = _cfg(policy_public_keys=123)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS"):
        build_policy_snapshot_verifier(cfg_inline)
    cfg_file = _cfg(policy_public_keys_file=123)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE"):
        build_policy_snapshot_verifier(cfg_file)
    cfg_revoked = _cfg(policy_revoked_key_ids=123)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS"):
        build_policy_snapshot_verifier(cfg_revoked)


def test_config_revoked_key_id_is_enforced_by_built_verifier() -> None:
    key = cached_signing_key()
    cfg = _cfg(
        environment="development",
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_revoked_key_ids=f" old , {KEY_ID} ",
    )
    verifier = build_policy_snapshot_verifier(cfg)
    assert verifier is not None
    env = make_envelope(key, _claims())
    with pytest.raises(PolicySnapshotError) as exc_info:
        verifier.verify(
            env,
            expected_org_id=ORG_ID,
            expected_agent_id=AGENT_ID,
            now=FIXED_NOW,
        )
    assert exc_info.value.reason == "key_revoked"
