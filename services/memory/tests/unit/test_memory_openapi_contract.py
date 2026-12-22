"""OpenAPI response-contract tests for the memory HTTP error envelope."""

from __future__ import annotations

from copy import deepcopy

import pytest

from app.auth.client import StaticTokenValidator
from app.config import Settings
from app.main import _drop_auto_422, create_app

_VALIDATED_PATHS = (
    "/v1/memories",
    "/v1/memories/search",
    "/v1/memories/hot",
    "/v1/memories/{memory_id}/lineage",
    "/v1/memories/{memory_id}/feedback",
    "/v1/memories/{memory_id}/forget",
)


@pytest.fixture(scope="module")
def openapi_schema() -> dict:
    app = create_app(
        settings=Settings(database_url=None),
        validator=StaticTokenValidator({}, available=True),
    )
    return app.openapi()


def _path_operations(openapi_schema: dict, path: str) -> list[dict]:
    return [
        operation
        for operation in openapi_schema["paths"][path].values()
        if isinstance(operation, dict)
    ]


def _operations(openapi_schema: dict) -> list[dict]:
    operations: list[dict] = []
    for path in openapi_schema["paths"]:
        operations.extend(_path_operations(openapi_schema, path))
    return operations


def _responses(operation: dict) -> dict:
    responses = operation["responses"]
    assert isinstance(responses, dict)
    return responses


def _single_operation_schema(responses: dict) -> dict:
    return {"paths": {"/x": {"post": {"responses": responses}}}}


def _operation(schema: dict) -> dict:
    return schema["paths"]["/x"]["post"]


def test_openapi_never_advertises_auto_422(openapi_schema: dict) -> None:
    for operation in _operations(openapi_schema):
        assert "422" not in _responses(operation)


@pytest.mark.parametrize("path", _VALIDATED_PATHS)
def test_validated_paths_document_validation_400(
    openapi_schema: dict, path: str
) -> None:
    for operation in _path_operations(openapi_schema, path):
        assert "400" in _responses(operation)


def test_forget_documents_validation_400_description(
    openapi_schema: dict,
) -> None:
    operation = openapi_schema["paths"]["/v1/memories/{memory_id}/forget"]["post"]
    responses = _responses(operation)
    assert responses["400"]["description"] == "Invalid memory UUID or expected_revision body"
    assert "422" not in responses


def test_drop_auto_422_replaces_422_with_validation_400() -> None:
    schema = _single_operation_schema({"422": {"description": "Validation Error"}})

    _drop_auto_422(schema)

    assert _responses(_operation(schema)) == {
        "400": {"description": "Request validation failed"}
    }


def test_drop_auto_422_preserves_existing_400_response() -> None:
    existing = {"description": "custom"}
    schema = _single_operation_schema(
        {"400": existing, "422": {"description": "Validation Error"}}
    )

    _drop_auto_422(schema)

    assert _responses(_operation(schema)) == {"400": existing}


@pytest.mark.parametrize(
    "schema",
    [
        {},
        {"paths": []},
        {"paths": {"/x": []}},
        {"paths": {"/x": {"post": []}}},
        {"paths": {"/x": {"post": {"responses": []}}}},
        {"paths": {"/x": {"post": {}}}},
        {"paths": {"/x": {"parameters": [], "post": {"responses": {}}}}},
        {"paths": {"/x": {"post": {"responses": {"200": {"description": "ok"}}}}}},
    ],
)
def test_drop_auto_422_ignores_malformed_or_empty_nodes(schema: dict) -> None:
    original = deepcopy(schema)

    _drop_auto_422(schema)

    assert schema == original
