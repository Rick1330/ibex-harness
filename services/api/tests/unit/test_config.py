"""Unit tests for Settings / get_settings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.auth.session_refresh import AuthRPC
from app.config import Settings, get_settings, secret_or_none


def test_config_empty_and_nonempty_database_url() -> None:
    assert Settings(database_url="  ").database_url is None
    assert Settings(database_url="postgresql+asyncpg://x").database_url is not None
    get_settings.cache_clear()
    a = get_settings()
    b = get_settings()
    assert a is b


def test_rate_limit_default_rpm_reads_the_documented_env_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`env_prefix="IBEX_API_"` maps the field, so the documented name has a reader.

    Pinned because the name is documented in engineering/ENVIRONMENT_VARIABLES.md:
    if the prefix or the field name changes, the row becomes a knob that does nothing.
    """
    monkeypatch.setenv("IBEX_API_RATE_LIMIT_DEFAULT_RPM", "240")
    monkeypatch.delenv("RATE_LIMIT_DEFAULT_RPM", raising=False)
    assert Settings().rate_limit_default_rpm == 240


def _non_dev_kwargs() -> dict[str, object]:
    """Settings that satisfy every non-development requirement but the tokens."""
    return {
        "environment": "staging",
        "operator_feature_enabled": True,
        "jwt_public_keys_pem": "configured",
        "redis_url": "redis://localhost",
        "dashboard_csrf_secret": "configured",
        "operator_cursor_secret": "cursor-secret-for-tests-32-bytes-min!!",
        "cookie_secure": True,
        "auth_grpc_ca_file": "/etc/ibex/auth-grpc-ca.pem",
    }


def test_non_development_operator_sessions_require_auth_service_token() -> None:
    kwargs = _non_dev_kwargs()
    with pytest.raises(ValidationError, match="IBEX_AUTH_LIFECYCLE_TOKEN"):
        Settings(**kwargs)

    # One credential cannot hold both authorities (finding S04): the issue
    # token is a separate requirement, not a fallback.
    with pytest.raises(ValidationError, match="IBEX_AUTH_ISSUE_TOKEN"):
        Settings(auth_lifecycle_token="test-auth-lifecycle-token-0123456789abcdef0123", **kwargs)


def test_auth_tokens_are_masked_and_cross_the_wire_exactly() -> None:
    kwargs = _non_dev_kwargs()
    configured = Settings(
        auth_lifecycle_token="test-auth-lifecycle-token-0123456789abcdef0123", auth_issue_token="test-auth-issue-token-0123456789abcdef01234567", **kwargs
    )
    assert configured.auth_lifecycle_token is not None
    assert configured.auth_lifecycle_token.get_secret_value() == "test-auth-lifecycle-token-0123456789abcdef0123"
    assert configured.auth_issue_token is not None
    assert configured.auth_issue_token.get_secret_value() == "test-auth-issue-token-0123456789abcdef01234567"

    rendered = repr(configured)
    assert "test-auth-lifecycle-token-0123456789abcdef0123" not in rendered
    assert "test-auth-issue-token-0123456789abcdef01234567" not in rendered
    assert "test-auth-lifecycle-token-0123456789abcdef0123" not in str(configured)
    assert "test-auth-issue-token-0123456789abcdef01234567" not in str(configured)
    dumped = configured.model_dump_json()
    assert "test-auth-lifecycle-token-0123456789abcdef0123" not in dumped
    assert "test-auth-issue-token-0123456789abcdef01234567" not in dumped

    # The wire boundary receives the exact plaintext, not the SecretStr object.
    rpc = AuthRPC(
        "auth:9091",
        secret_or_none(configured.auth_lifecycle_token) or "",
        issue_token=secret_or_none(configured.auth_issue_token) or "",
    )
    assert isinstance(rpc.lifecycle_token, str)
    assert rpc.lifecycle_token == "test-auth-lifecycle-token-0123456789abcdef0123"
    assert isinstance(rpc.issue_token, str)
    assert rpc.issue_token == "test-auth-issue-token-0123456789abcdef01234567"
    assert "test-auth-lifecycle-token-0123456789abcdef0123" not in repr(rpc)
    assert "test-auth-issue-token-0123456789abcdef01234567" not in repr(rpc)

    # Whitespace is a configured value, exactly as it was for the old str field.
    ws_lifecycle = " " * 32
    ws_issue = "\t" * 32
    whitespace = Settings(auth_lifecycle_token=ws_lifecycle, auth_issue_token=ws_issue, **kwargs)
    assert whitespace.auth_lifecycle_token is not None
    assert whitespace.auth_lifecycle_token.get_secret_value() == ws_lifecycle
    assert whitespace.auth_issue_token is not None
    assert whitespace.auth_issue_token.get_secret_value() == ws_issue

    # The plaintext crosses the boundary byte for byte: surrounding whitespace
    # and punctuation a shell or file reader can leave in place are not trimmed.
    exact = " tok/+=:with space\n\t " * 2
    exact_issue = " tok/+=:with space\n\t " + "x" * 32
    precise = Settings(auth_lifecycle_token=exact, auth_issue_token=exact_issue, **kwargs)
    assert secret_or_none(precise.auth_lifecycle_token) == exact
    assert secret_or_none(precise.auth_issue_token) == exact_issue
    precise_rpc = AuthRPC(
        "auth:9091",
        secret_or_none(precise.auth_lifecycle_token) or "",
        issue_token=secret_or_none(precise.auth_issue_token) or "",
    )
    assert precise_rpc.lifecycle_token == exact
    assert precise_rpc.issue_token == exact_issue


def test_empty_auth_tokens_are_unconfigured_outside_development() -> None:
    kwargs = _non_dev_kwargs()
    # Evaluate both fields even when the first regresses, so the diagnostic
    # names every empty credential that stopped failing closed.
    empty_failures: list[str] = []
    for field, message in (
        (
            "auth_lifecycle_token",
            "IBEX_AUTH_LIFECYCLE_TOKEN is required outside development when operator sessions are enabled",
        ),
        (
            "auth_issue_token",
            "IBEX_AUTH_ISSUE_TOKEN is required outside development when operator sessions are enabled",
        ),
    ):
        values = {
            **kwargs,
            "auth_lifecycle_token": "lifecycle-token",
            "auth_issue_token": "issue-token",
            field: "",
        }
        try:
            Settings(**values)
        except ValidationError as exc:
            if message not in str(exc):
                empty_failures.append(f"{field}: wrong message: {exc}")
        else:
            empty_failures.append(f"{field}: accepted an empty value")
    assert not empty_failures, empty_failures


def test_auth_tokens_accept_each_documented_env_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names = (
        "IBEX_AUTH_LIFECYCLE_TOKEN",
        "IBEX_API_AUTH_LIFECYCLE_TOKEN",
        "IBEX_AUTH_ISSUE_TOKEN",
        "IBEX_API_AUTH_ISSUE_TOKEN",
    )
    for life_env, issue_env in (
        ("IBEX_AUTH_LIFECYCLE_TOKEN", "IBEX_AUTH_ISSUE_TOKEN"),
        ("IBEX_API_AUTH_LIFECYCLE_TOKEN", "IBEX_API_AUTH_ISSUE_TOKEN"),
    ):
        for name in names:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv(life_env, "alias-lifecycle")
        monkeypatch.setenv(issue_env, "alias-issue")
        settings = Settings()
        assert settings.auth_lifecycle_token is not None
        assert settings.auth_lifecycle_token.get_secret_value() == "alias-lifecycle"
        assert settings.auth_issue_token is not None
        assert settings.auth_issue_token.get_secret_value() == "alias-issue"

    # The first documented alias wins when both names are present.
    for name in names:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("IBEX_AUTH_LIFECYCLE_TOKEN", "primary")
    monkeypatch.setenv("IBEX_API_AUTH_LIFECYCLE_TOKEN", "secondary")
    monkeypatch.setenv("IBEX_AUTH_ISSUE_TOKEN", "issue")
    settings = Settings()
    assert settings.auth_lifecycle_token is not None
    assert settings.auth_lifecycle_token.get_secret_value() == "primary"


def test_cors_origin_list_trims_and_skips_empty() -> None:
    settings = Settings.model_construct(allowed_origins=" https://a.example , ,https://b.example ")
    assert settings.cors_origin_list() == ["https://a.example", "https://b.example"]


def test_cookie_names_reject_whitespace_padding() -> None:
    try:
        Settings(
            environment="development",
            dashboard_session_cookie_name=" ibex_session",
            dashboard_refresh_cookie_name="ibex_refresh",
            dashboard_csrf_cookie_name="ibex_csrf",
        )
    except ValueError as exc:
        assert "whitespace" in str(exc)
    else:
        raise AssertionError("padded cookie names must fail")


def test_staging_operator_feature_disabled_allows_minimal_config() -> None:
    settings = Settings(
        environment="staging",
        operator_feature_enabled=False,
        redis_url="redis://localhost",
        cookie_secure=True,
        # A protected profile now requires the AuthService client CA even when
        # operator sessions are off; the API still validates bearer tokens.
        auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
    )
    assert settings.operator_feature_enabled is False


def test_non_development_requires_auth_ca() -> None:
    with pytest.raises(ValidationError, match="IBEX_AUTH_GRPC_CA_FILE"):
        Settings(environment="production", jwt_hmac_secret=None)
    with pytest.raises(ValidationError, match="IBEX_AUTH_GRPC_CA_FILE"):
        Settings(environment="production", auth_grpc_ca_file="   ", jwt_hmac_secret=None)
    Settings(environment="development")
    Settings(
        environment="production",
        auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
        jwt_hmac_secret=None,
    )


def test_request_body_limit_defaults_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "IBEX_API_MAX_REQUEST_BODY_BYTES",
        "IBEX_API_MAX_RATE_CARD_VERSION_REQUEST_BODY_BYTES",
    ):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings()
    assert defaults.max_request_body_bytes == 131_072
    assert defaults.max_rate_card_version_request_body_bytes == 2_097_152

    monkeypatch.setenv("IBEX_API_MAX_REQUEST_BODY_BYTES", "4096")
    monkeypatch.setenv("IBEX_API_MAX_RATE_CARD_VERSION_REQUEST_BODY_BYTES", "8192")
    configured = Settings()
    assert configured.max_request_body_bytes == 4096
    assert configured.max_rate_card_version_request_body_bytes == 8192


def test_request_body_limits_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Settings(max_request_body_bytes=0)
    with pytest.raises(ValidationError):
        Settings(max_request_body_bytes=-1)
    with pytest.raises(ValidationError):
        Settings(max_rate_card_version_request_body_bytes=0)
    with pytest.raises(ValidationError):
        Settings(max_rate_card_version_request_body_bytes=-1)


def test_docs_base_url_default_and_env_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("IBEX_API_DOCS_BASE_URL", raising=False)
    assert Settings().docs_base_url == "https://docs.ibexharness.com"

    monkeypatch.setenv("IBEX_API_DOCS_BASE_URL", "https://docs.example.test")
    assert Settings().docs_base_url == "https://docs.example.test"
