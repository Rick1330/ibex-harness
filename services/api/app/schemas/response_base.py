"""Shared bases for closed API response contracts.

The Console is a strict consumer: closed response DTOs reject unknown fields
rather than stripping them silently. The JSON Schema produced for these models
must therefore say ``additionalProperties: false`` and, for response models
whose defaulted fields FastAPI always serializes, list every declared property
as required and omit property ``default`` annotations so generated validators
require the fields instead of treating them as optional inputs. Nested
``OperatorResponseModel`` components receive the same treatment through their
own hook; ``ClosedResponseModel`` optional properties stay optional.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


def _closed_schema(schema: dict[str, Any]) -> None:
    schema["additionalProperties"] = False


def _strip_property_defaults(properties: dict[str, Any]) -> None:
    """Drop JSON Schema defaults from always-rendered required properties.

    FastAPI serializes Pydantic runtime defaults on every response, so advertising
    them in the OpenAPI property schema lets generators emit ``.default(...)``
    that makes required response fields optional on input. Runtime defaults stay
    on the Pydantic model; only the emitted schema drops them.
    """
    for prop in properties.values():
        if isinstance(prop, dict):
            prop.pop("default", None)


def _closed_all_fields_schema(schema: dict[str, Any]) -> None:
    _closed_schema(schema)
    properties = schema.get("properties")
    if isinstance(properties, dict):
        schema["required"] = sorted(str(name) for name in properties)
        _strip_property_defaults(properties)


class ClosedResponseModel(BaseModel):
    """Closed response model whose optional properties may be omitted."""

    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        populate_by_name=True,
        json_schema_extra=_closed_schema,
    )


class OperatorResponseModel(ClosedResponseModel):
    """Closed operator response DTO: every declared property is always rendered."""

    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        populate_by_name=True,
        json_schema_extra=_closed_all_fields_schema,
    )
