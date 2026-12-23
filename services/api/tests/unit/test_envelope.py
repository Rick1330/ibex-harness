"""Envelope builder smoke via package import from app context."""

from __future__ import annotations

import pytest
from apierror_py import VALIDATION_ERROR, EnvelopeOpts, FieldError, build_envelope

from app.schemas.errors import ErrorEnvelope


def test_envelope_shape_matches_docs() -> None:
    payload = build_envelope(
        code=VALIDATION_ERROR,
        message="Request validation failed",
        request_id="00000000-0000-4000-8000-000000000099",
        opts=EnvelopeOpts(
            detail="fields",
            field_errors=[FieldError(field="q", code="INVALID", message="bad")],
        ),
    )
    err = payload["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert err["message"] == "Request validation failed"
    assert err["request_id"] == "00000000-0000-4000-8000-000000000099"
    assert isinstance(err["timestamp"], str)
    assert err["field_errors"][0]["field"] == "q"


@pytest.mark.parametrize(
    "opts",
    [
        None,
        EnvelopeOpts(detail="fields"),
        EnvelopeOpts(docs_url="https://docs.ibexharness.com/errors/VALIDATION_ERROR"),
        EnvelopeOpts(
            field_errors=[FieldError(field="q", code="INVALID", message="bad")]
        ),
        EnvelopeOpts(
            detail="fields",
            docs_url="https://docs.ibexharness.com/errors/VALIDATION_ERROR",
            field_errors=[FieldError(field="q", code="INVALID", message="bad")],
        ),
    ],
    ids=["minimal", "detail", "docs_url", "field_errors", "all_optional"],
)
def test_error_envelope_model_validates_builder_payloads(opts: EnvelopeOpts | None) -> None:
    request_id = "00000000-0000-4000-8000-000000000099"
    payload = build_envelope(
        code=VALIDATION_ERROR,
        message="Request validation failed",
        request_id=request_id,
        opts=opts,
    )

    envelope = ErrorEnvelope.model_validate(payload)

    assert envelope.error.code == VALIDATION_ERROR
    assert envelope.error.message == "Request validation failed"
    assert envelope.error.request_id == request_id
    assert envelope.error.timestamp is not None
    if opts is None:
        assert envelope.error.detail is None
        assert envelope.error.docs_url is None
        assert envelope.error.field_errors is None
    else:
        assert envelope.error.detail == opts.detail
        actual_docs_url = (
            str(envelope.error.docs_url) if envelope.error.docs_url is not None else None
        )
        assert actual_docs_url == opts.docs_url
        if opts.field_errors is None:
            assert envelope.error.field_errors is None
        else:
            assert envelope.error.field_errors is not None
            assert [
                (item.field, item.code, item.message) for item in envelope.error.field_errors
            ] == [(item.field, item.code, item.message) for item in opts.field_errors]
