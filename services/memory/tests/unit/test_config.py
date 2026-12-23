from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_default_rank_weights_sum_to_one() -> None:
    settings = Settings()
    total = (
        settings.rank_weight_relevance
        + settings.rank_weight_recency
        + settings.rank_weight_usefulness
        + settings.rank_weight_confidence
        + settings.rank_weight_frequency
    )
    assert total == pytest.approx(1.0)
    assert settings.hnsw_ef_search == 64
    assert settings.vector_search_min_similarity == pytest.approx(0.70)
    assert settings.composite_relevance_floor == pytest.approx(0.15)


def test_composite_relevance_floor_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_COMPOSITE_RELEVANCE_FLOOR", "0.20")
    settings = Settings()
    assert settings.composite_relevance_floor == pytest.approx(0.20)


@pytest.mark.parametrize("value", ["0.5", "0.6", "1.0"])
def test_composite_relevance_floor_rejects_fts_sentinel_and_above(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("IBEX_COMPOSITE_RELEVANCE_FLOOR", value)
    with pytest.raises(ValidationError):
        Settings()


def test_composite_relevance_floor_accepts_just_below_fts_sentinel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IBEX_COMPOSITE_RELEVANCE_FLOOR", "0.499")
    settings = Settings()
    assert settings.composite_relevance_floor == pytest.approx(0.499)


def test_empty_database_url_becomes_none() -> None:
    settings = Settings(database_url="  ")
    assert settings.database_url is None


def test_body_limit_and_docs_url_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IBEX_MEMORY_MAX_REQUEST_BODY_BYTES", raising=False)
    monkeypatch.delenv("IBEX_MEMORY_DOCS_BASE_URL", raising=False)
    settings = Settings()
    assert settings.max_request_body_bytes == 262_144
    assert settings.docs_base_url == "https://docs.ibexharness.com"


def test_body_limit_and_docs_url_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_MEMORY_MAX_REQUEST_BODY_BYTES", "1024")
    monkeypatch.setenv("IBEX_MEMORY_DOCS_BASE_URL", "https://docs.example.test/base/")
    settings = Settings()
    assert settings.max_request_body_bytes == 1024
    assert settings.docs_base_url == "https://docs.example.test/base/"


def test_max_request_body_bytes_accepts_minimum_of_one() -> None:
    assert Settings(max_request_body_bytes=1).max_request_body_bytes == 1


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "not-an-int"])
def test_max_request_body_bytes_rejects_invalid_values(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("IBEX_MEMORY_MAX_REQUEST_BODY_BYTES", value)
    with pytest.raises(ValidationError):
        Settings()


def test_rank_weights_must_sum_to_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBEX_RANK_WEIGHT_RELEVANCE", "0.50")
    monkeypatch.setenv("IBEX_RANK_WEIGHT_RECENCY", "0.50")
    monkeypatch.setenv("IBEX_RANK_WEIGHT_USEFULNESS", "0.50")
    monkeypatch.setenv("IBEX_RANK_WEIGHT_CONFIDENCE", "0.0")
    monkeypatch.setenv("IBEX_RANK_WEIGHT_FREQUENCY", "0.0")
    with pytest.raises(ValidationError) as exc:
        Settings()
    assert "rank weights must sum to 1.0" in str(exc.value)


def test_auth_grpc_default_targets_auth_grpc_not_its_http_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """9091 is AuthService gRPC; 8081 is its HTTP port and cannot serve ValidateToken."""
    monkeypatch.delenv("IBEX_AUTH_GRPC_ADDR", raising=False)
    monkeypatch.delenv("IBEX_MEMORY_AUTH_GRPC_ADDR", raising=False)
    assert Settings().auth_grpc_addr == "127.0.0.1:9091"


def test_non_development_requires_auth_ca() -> None:
    with pytest.raises(ValidationError, match="IBEX_AUTH_GRPC_CA_FILE"):
        Settings(environment="production")
    with pytest.raises(ValidationError, match="IBEX_AUTH_GRPC_CA_FILE"):
        Settings(environment="production", auth_grpc_ca_file="   ")
    Settings(environment="development")
    Settings(environment="production", auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem")
