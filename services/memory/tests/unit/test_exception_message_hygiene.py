"""Adversarial fixtures for the S14 memory exception-message guard."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.unit.s14_guard.models import SKIP_DIRECTORIES
from tests.unit.s14_message_guard import ScanResult, scan

APP_ROOT = Path(__file__).resolve().parents[2] / "app"
ERROR_METADATA_SOURCE = (APP_ROOT / "error_metadata.py").read_text(encoding="utf-8")


def _write(root: Path, name: str, source: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def _case_root(tmp_path: Path, files: dict[str, str], *, include_metadata: bool = False) -> Path:
    root = tmp_path / "case"
    root.mkdir()
    if include_metadata:
        _write(root, "error_metadata.py", ERROR_METADATA_SOURCE)
    for name, source in files.items():
        ast.parse(source)
        _write(root, name, source)
    return root


def _scan(tmp_path: Path, files: dict[str, str], *, include_metadata: bool = False) -> ScanResult:
    return scan(_case_root(tmp_path, files, include_metadata=include_metadata))


def _sites(result: ScanResult) -> set[tuple[str, int, str]]:
    return {(v["file"], int(v["line"]), str(v["kind"])) for v in result.violations}


SUPERVISOR_FILES = {
    "annotation_is_not_validation.py": '''from typing import Any, NoReturn
from uuid import UUID


def annotated_message(value: UUID) -> NoReturn:
    raise ValueError(f"record {value}")


def request_path(payload: dict[str, Any]) -> NoReturn:
    annotated_message(payload["content"])
''',
    "builtin_shadow.py": '''from collections.abc import Callable
from typing import NoReturn


def count_message(len: Callable[[object], str], value: object) -> NoReturn:
    raise ValueError(f"count {len(value)}")
''',
    "shadow_and_rebind.py": '''import os

MESSAGE = "fixed"
REBOUND = "fixed"
REBOUND = os.environ["UNTRUSTED_RESPONSE"]


def parameter_shadow(MESSAGE):
    raise ValueError(MESSAGE)


def local_shadow(request):
    MESSAGE = request.body
    raise ValueError(MESSAGE)


def module_rebind():
    raise ValueError(REBOUND)
''',
}


def test_supervisor_challenges_are_all_flagged(tmp_path: Path) -> None:
    result = _scan(tmp_path, SUPERVISOR_FILES)
    expected = {
        ("annotation_is_not_validation.py", 6, "exception_call"),
        ("builtin_shadow.py", 6, "exception_call"),
        ("shadow_and_rebind.py", 9, "exception_call"),
        ("shadow_and_rebind.py", 14, "exception_call"),
        ("shadow_and_rebind.py", 18, "exception_call"),
    }
    assert expected <= _sites(result)
    unresolved = {tuple(v["unresolved"]) for v in result.violations}
    assert ("value",) in unresolved
    assert ("call-shadowed:len",) in unresolved
    assert ("request.body",) in unresolved


UUID_UNSAFE_SOURCES = [
    '''from uuid import UUID

class DemoError(Exception):
    pass

def f(value: UUID):
    raise DemoError(f"record {value}")
''',
    '''from uuid import UUID

class DemoError(Exception):
    pass

def f(memory_id: UUID, request):
    memory_id = request.query
    raise DemoError(f"record {memory_id}")
''',
    '''from uuid import UUID

class DemoError(Exception):
    pass

def f(values, memory_id: UUID):
    for memory_id in values:
        raise DemoError(f"record {memory_id}")
''',
    '''from uuid import UUID

class DemoError(Exception):
    pass

def f(value, memory_id: UUID):
    with open(value) as memory_id:
        raise DemoError(f"record {memory_id}")
''',
    '''from uuid import UUID

class DemoError(Exception):
    pass

def f(request, memory_id: UUID):
    try:
        pass
    except RuntimeError as memory_id:
        raise DemoError(f"record {memory_id}")
''',
    '''from uuid import UUID

class DemoError(Exception):
    pass

def f(value, memory_id: UUID):
    match value:
        case [memory_id]:
            raise DemoError(f"record {memory_id}")
''',
    '''from uuid import UUID

class DemoError(Exception):
    pass

def f(request, memory_id: UUID):
    if (memory_id := request.query):
        raise DemoError(f"record {memory_id}")
''',
    '''from uuid import UUID

class DemoError(Exception):
    pass

def f(values, memory_id: UUID):
    other, memory_id = values
    raise DemoError(f"record {memory_id}")
''',
]


@pytest.mark.parametrize("source", UUID_UNSAFE_SOURCES)
def test_uuid_annotation_is_not_validation(tmp_path: Path, source: str) -> None:
    result = _scan(tmp_path, {"cases.py": source})
    assert any(v["file"] == "cases.py" and v["kind"] == "exception_call" for v in result.violations)


UNSAFE_VALUE_ROUTES = [
    '''class DemoError(Exception):
    pass

def f(request):
    raise DemoError(f"bad {request.query}")
''',
    '''from fastapi import HTTPException

def f(request, body):
    raise HTTPException(status_code=400, detail={"error": f"bad {body['x']}"})
''',
    '''from fastapi import HTTPException

def f(request):
    raise HTTPException(status_code=400, detail={request.query: "x"})
''',
    '''from fastapi import HTTPException

def f(request):
    raise HTTPException(
        status_code=400,
        detail={"message": "ok", "ctx": {"raw": f"{request.query}"}},
    )
''',
    '''class DemoError(Exception):
    pass

def f(request):
    msg = "safe"
    msg = f"bad {request.query}"
    raise DemoError(msg)
''',
    '''class DemoError(Exception):
    pass

def f(request):
    msg = f"bad {request.query}"
    raise DemoError(msg)
''',
    '''from fastapi import HTTPException

def f(request):
    part = f"bad {request.query}"
    raise HTTPException(status_code=400, detail={"message": part})
''',
    '''class DemoError(Exception):
    pass

def f(request):
    def inner(message):
        return message
    raise DemoError(inner(request.query))
''',
    '''class DemoError(Exception):
    pass

def f(request):
    err = DemoError(f"bad {request.query}")
    raise err
''',
]


@pytest.mark.parametrize("source", UNSAFE_VALUE_ROUTES)
def test_unsafe_message_routing_is_flagged(tmp_path: Path, source: str) -> None:
    result = _scan(tmp_path, {"cases.py": source})
    assert any(v["file"] == "cases.py" for v in result.violations)


MUTATION_SOURCES = [
    '''def f(request):
    err = ValueError("safe")
    err.args = (request.query,)
    raise err
''',
    '''def f(request):
    err = ValueError("safe")
    err.add_note(f"bad {request.query}")
    raise err
''',
    '''def f(request):
    err = ValueError("safe")
    err.__notes__.append(request.query)
    raise err
''',
    '''def f(request):
    err = ValueError("safe")
    err.__notes__.extend([request.query])
    raise err
''',
    '''def f(request):
    err = ValueError("safe")
    setattr(err, "args", (request.query,))
    raise err
''',
    '''def f(request):
    err = ValueError("safe")
    setattr(err, request.query, "x")
    raise err
''',
    '''def f(request):
    err = ValueError("safe")
    err.__dict__["args"] = (request.query,)
    raise err
''',
]


@pytest.mark.parametrize("source", MUTATION_SOURCES)
def test_exception_mutations_are_flagged(tmp_path: Path, source: str) -> None:
    result = _scan(tmp_path, {"cases.py": source})
    assert any(v["kind"] == "exception_mutation" for v in result.violations)


SCOPE_SHADOW_SOURCES = [
    '''DEFAULT_MESSAGE = "safe"

def f(request):
    DEFAULT_MESSAGE = f"bad {request.query}"
    raise ValueError(DEFAULT_MESSAGE)
''',
    '''MESSAGE = "safe"

def f(request):
    global MESSAGE
    MESSAGE = request.query

def g():
    raise ValueError(MESSAGE)
''',
    '''MESSAGE = "safe"

def outer(request):
    msg = "safe"

    def inner():
        nonlocal msg
        msg = f"bad {request.query}"

    inner()
    raise ValueError(msg)
''',
    '''from typing import Any

def f(*message, **kwargs):
    raise ValueError(message)
''',
    '''from typing import Any

def f(**message):
    raise ValueError(message)
''',
    '''def f(helper):
    def helper_fixed():
        return "fixed"

    raise ValueError(helper_fixed())
''',
    '''from typing import Any

def f(request):
    parts = list(("safe",))
    parts.append(request.query)
    raise ValueError(f"bad {parts}")
''',
    '''def f(request):
    parts = sorted(("safe",))
    parts.append(request.query)
    raise ValueError(f"bad {parts}")
''',
    '''def f(request):
    msg = "safe"
    for item in (1,):
        if item:
            raise ValueError(msg)
        msg = request.query
''',
    '''len = load_len()

def f(request, value):
    raise ValueError(f"count {len(value)}")
''',
    '''type = load_type()

def f(request, value):
    raise ValueError(f"type {type(value).__name__}")
''',
    '''def f(request, len):
    raise ValueError(f"count {len(request)}")
''',
    '''def f(request, type):
    raise ValueError(f"type {type(request).__name__}")
''',
]


@pytest.mark.parametrize("source", SCOPE_SHADOW_SOURCES)
def test_scope_and_shadow_counterexamples_are_flagged(tmp_path: Path, source: str) -> None:
    result = _scan(tmp_path, {"cases.py": source})
    assert result.violations


CONSTRUCTION_SOURCES = [
    '''class MyError(Exception):
    pass

AliasErr = MyError

def f(request):
    err = AliasErr(f"bad {request.query}")
    raise err
''',
    '''def f(request):
    err = ExceptionGroup(f"bad {request.query}", [ValueError("x")])
    raise err
''',
    '''def f(request):
    err = UserWarning(f"bad {request.query}")
    raise err
''',
    '''from fastapi import HTTPException as HTTPErr

def f(request):
    err = HTTPErr(detail={"message": f"bad {request.query}"})
    raise err
''',
    '''def unknown_factory(value):
    return ValueError(value)

def f(request):
    err = unknown_factory(request.query)
    raise err
''',
    '''def f(request):
    raise NotDefinedAnywhere(request.query)
''',
    '''class DynamicProblemError(Exception):
    def __init__(self, detail):
        super().__init__(f"problem detail: {detail}")

def f(request):
    raise DynamicProblemError(request.query)
''',
    '''class MyError(Exception):
    def __init__(self, detail):
        self.detail = detail

def f(request):
    raise MyError(f"bad {request.query}")
''',
    '''class ExtraError(Exception):
    def __init__(self, message):
        super().__init__(message, f"raw {request.query}")

def f():
    raise ExtraError("fixed")
''',
    '''class ReassignMessageError(Exception):
    def __init__(self, message):
        message = f"bad {request.query}"
        super().__init__(message)

def f():
    raise ReassignMessageError("fixed")
''',
    '''class ExplicitError(Exception):
    def __init__(self, message):
        Exception.__init__(self, message, f"raw {request.query}")

def f():
    raise ExplicitError("fixed")
''',
    '''def f():
    outer = object()
    class NotBaseError(Exception):
        def __init__(self, message):
            outer.__init__(message)
    raise NotBaseError("fixed")
''',
]


@pytest.mark.parametrize("source", CONSTRUCTION_SOURCES)
def test_construction_contracts_fail_closed(tmp_path: Path, source: str) -> None:
    result = _scan(tmp_path, {"cases.py": source})
    assert result.violations


def test_additional_supervisor_constructor_and_builtin_challenges_are_flagged(
    tmp_path: Path,
) -> None:
    files = {
        "dead_branch.py": '''class OwnedError(Exception):
    def __init__(self, payload):
        if False:
            super().__init__("fixed")


def leak(raw):
    raise OwnedError(raw)
''',
        "nested_unused.py": '''class OwnedError(Exception):
    def __init__(self, payload):
        def unused():
            super().__init__("fixed")


def leak(raw):
    raise OwnedError(raw)
''',
        "other_method.py": '''class OwnedError(Exception):
    def __init__(self, payload):
        self.payload = payload

    def reset(self):
        super().__init__("fixed")


def leak(raw):
    raise OwnedError(raw)
''',
        "qualified_raise.py": '''import builtins as b


def leak(raw):
    raise b.ValueError(raw)
''',
        "qualified_setattr.py": '''import builtins as b


def leak(raw):
    exc = ValueError("fixed")
    b.setattr(exc, "__notes__", [raw])
    raise exc
''',
    }
    result = _scan(tmp_path, files)
    flagged = {(v["file"], v["function"]) for v in result.violations}
    assert ("dead_branch.py", "leak") in flagged
    assert ("nested_unused.py", "leak") in flagged
    assert ("other_method.py", "leak") in flagged
    assert ("qualified_raise.py", "leak") in flagged
    assert ("qualified_setattr.py", "leak") in flagged
    kinds = {(v["file"], v["kind"]) for v in result.violations}
    assert ("qualified_setattr.py", "exception_mutation") in kinds


def test_module_qualified_exception_construction_is_checked(tmp_path: Path) -> None:
    files = {
        "exceptions.py": '''class ValidationError(Exception):
    def __init__(self, message: str, *, field=None) -> None:
        super().__init__(message)
        self.field = field
''',
        "cases.py": '''import exceptions
import exceptions as excmod
import fastapi as fastapi_module


def unsafe_qualified(request):
    raise excmod.ValidationError(f"bad {request.query}")


def unsafe_dotted_import(request):
    raise exceptions.ValidationError(f"bad {request.query}")


def unsafe_http_alias(request):
    raise fastapi_module.HTTPException(
        status_code=400, detail={"message": f"bad {request.query}"}
    )


def unsafe_lambda_factory(request):
    raise (lambda value: ValueError(value))(request.query)


def safe_qualified(request):
    raise excmod.ValidationError("fixed message", field=request.query)
''',
    }
    result = _scan(tmp_path, files)
    by_function = {(v["function"], v["kind"]) for v in result.violations}
    assert ("unsafe_qualified", "exception_call") in by_function
    assert ("unsafe_dotted_import", "exception_call") in by_function
    assert ("unsafe_http_alias", "http_detail_leaf") in by_function
    assert ("unsafe_lambda_factory", "raise_unknown_call") in by_function
    assert not any(v["function"] == "safe_qualified" for v in result.violations)


def test_duplicate_cross_file_helpers_resolve_by_import(tmp_path: Path) -> None:
    files = {
        "a_safe.py": '''def shared_helper(value):
    return "fixed helper"
''',
        "z_dynamic.py": '''def shared_helper(value):
    return f"bad {value}"
''',
        "caller_bad.py": '''from z_dynamic import shared_helper
from z_dynamic import shared_helper as dynamic_helper

def bad(request):
    raise ValueError(shared_helper(request.query))

def bad_alias(request):
    raise ValueError(dynamic_helper(request.query))
''',
        "caller_safe.py": '''from a_safe import shared_helper

def safe(request):
    raise ValueError(shared_helper(request.query))
''',
    }
    result = _scan(tmp_path, files)
    assert any(v["file"] == "caller_bad.py" for v in result.violations)
    assert not any(v["file"] == "caller_safe.py" for v in result.violations)


def test_approved_metadata_helpers_require_real_import_binding(tmp_path: Path) -> None:
    safe = '''from error_metadata import uuid_metadata_label, int_metadata_label, field_metadata_label

def safe(request, memory_id, index, field):
    raise ValueError(
        f"memory {uuid_metadata_label(memory_id)} index {int_metadata_label(index)} "
        f"field {field_metadata_label(field)} raw {uuid_metadata_label(request.query)}"
    )
'''
    shadowed = '''from error_metadata import uuid_metadata_label

def shadowed(uuid_metadata_label):
    raise ValueError(f"bad {uuid_metadata_label("value")}")
'''
    wrong_module = '''def uuid_metadata_label(value):
    return f"bad {value}"

def wrong(value):
    raise ValueError(f"bad {uuid_metadata_label(value)}")
'''
    result = _scan(
        tmp_path,
        {"safe.py": safe, "shadow.py": shadowed, "wrong.py": wrong_module},
        include_metadata=True,
    )
    assert not any(v["file"] == "safe.py" for v in result.violations)
    assert any(v["file"] == "shadow.py" for v in result.violations)
    assert any(v["file"] == "wrong.py" for v in result.violations)


def test_unapproved_local_helper_named_like_metadata_is_not_trusted(tmp_path: Path) -> None:
    source = '''from error_metadata import uuid_metadata_label as approved_uuid

def uuid_metadata_label(value):
    return str(value)

def f(value):
    raise ValueError(uuid_metadata_label(value))
'''
    result = _scan(tmp_path, {"cases.py": source}, include_metadata=True)
    assert result.violations


def test_class_attribute_routing_into_base_exception_text_is_flagged(tmp_path: Path) -> None:
    source = '''class ValidationLikeError(Exception):
    def __init__(self, message, *, field=None, field_code=None):
        super().__init__(message)
        self.field = field
        self.field_code = field_code

class MutatedValidationError(Exception):
    def __init__(self, message, *, field=None):
        super().__init__(field)
        self.message = message

def f(request):
    raise ValidationLikeError("fixed", field=request.query, field_code=request.query)
'''
    result = _scan(tmp_path, {"cases.py": source})
    assert result.violations
    assert all(
        v["kind"] == "class_message_contract" and v["function"] == "__init__"
        for v in result.violations
    )
    assert not any(v["function"] == "f" for v in result.violations)


def test_http_detail_config_attributes_are_structured_not_message(tmp_path: Path) -> None:
    source = '''from fastapi import HTTPException

def safe(request):
    raise HTTPException(
        status_code=400,
        detail={"code": "VALIDATION_ERROR", "message": "Invalid request"},
        headers={"X-Retry": "fixed"},
    )

def unsafe(request):
    raise HTTPException(status_code=400, detail={"message": f"bad {request.query}"})
'''
    result = _scan(tmp_path, {"cases.py": source})
    assert any(v["function"] == "unsafe" for v in result.violations)
    assert not any(v["function"] == "safe" for v in result.violations)


def test_positive_safe_controls_pass(tmp_path: Path) -> None:
    source = '''from error_metadata import uuid_metadata_label, int_metadata_label, field_metadata_label
from fastapi import HTTPException

MAX_LABELS = 5


class FixedError(Exception):
    def __init__(self, message="fixed"):
        super().__init__(message)


class ExplicitError(Exception):
    def __init__(self, message):
        Exception.__init__(self, message)


class StructuredError(Exception):
    def __init__(self, message, *, field=None, field_code=None):
        super().__init__(message)
        self.field = field
        self.field_code = field_code


def safe_control(request, items, memory_id, index):
    msg = "fixed local message"
    raise ValueError(msg)


def safe_literals(request, items, memory_id, index):
    raise ValueError(f"count {len(items)} type {type(request).__name__} max {MAX_LABELS}")


def safe_helpers(request, items, memory_id, index):
    raise ValueError(
        f"memory {uuid_metadata_label(memory_id)} index {int_metadata_label(index)} "
        f"field {field_metadata_label("query")}"
    )


def safe_exception_constructors(request):
    raise FixedError()
    raise ExplicitError("fixed")
    raise StructuredError("fixed", field=request.query, field_code=request.query)


def safe_http(request):
    raise HTTPException(
        status_code=400,
        detail={"code": "VALIDATION_ERROR", "message": "Invalid request"},
        headers={"X-Retry": "fixed"},
    )


def safe_mutation():
    err = ValueError("fixed")
    err.args = ("fixed",)
    err.add_note("fixed note")
    raise err


class FixedPayloadError(Exception):
    def __init__(self, payload):
        super().__init__("fixed message")
        self.payload = payload


import builtins as builtins_alias


def safe_qualified_builtin():
    raise builtins_alias.ValueError("fixed message")


def safe_fixed_payload_error(request):
    raise FixedPayloadError(request.query)
'''
    result = _scan(tmp_path, {"cases.py": source}, include_metadata=True)
    assert result.violations == []


@pytest.mark.parametrize(
    ("directory_name", "source"),
    [
        ("missing", None),
        ("empty", None),
        ("malformed", "def broken(:\n"),
    ],
    ids=["missing", "empty", "malformed"],
)
def test_missing_empty_and_malformed_roots_fail_closed(
    tmp_path: Path, directory_name: str, source: str | None
) -> None:
    root = tmp_path / directory_name
    if directory_name != "missing":
        root.mkdir()
    if source is not None:
        _write(root, "broken.py", source)
    result = scan(root)
    assert result.violations
    kinds = {v["kind"] for v in result.violations}
    if directory_name == "missing":
        assert "missing_root" in kinds
    elif directory_name == "empty":
        assert "empty_root" in kinds
    else:
        assert "syntax_error" in kinds


def test_full_memory_app_scan_is_clean_and_nonvacuous() -> None:
    result = scan(APP_ROOT)
    assert result.violations == []
    scanned = set(result.scanned_files)
    expected = sorted(
        path.relative_to(APP_ROOT).as_posix()
        for path in APP_ROOT.rglob("*.py")
        if not any(
            part in SKIP_DIRECTORIES or part.startswith(".")
            for part in path.relative_to(APP_ROOT).parts[:-1]
        )
    )
    assert result.scanned_files == expected
    assert {
        "clients/embedding.py",
        "clients/rerank.py",
        "deps.py",
        "error_metadata.py",
        "routers/memory_search_support.py",
        "routers/memory_write_errors.py",
        "write/orchestrator.py",
    } <= scanned
    assert all(not path.startswith("tests/") for path in scanned)
    assert result.sites > 0
