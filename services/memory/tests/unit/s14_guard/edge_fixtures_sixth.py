"""Sixth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

SIXTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "starred_unpack_assignment": (
        {
            "case.py": '''def leak(raw):
    first, second, *tail = (*("fixed", raw), "c", "d")
    raise ValueError(second)
''',
        },
        "case.py",
        "exception_call",
        "second",
        ("second(unpack)",),
    ),
    "starred_mutation_assignment": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    *e.args, tail = "first", *(raw, "third")
    raise e
''',
        },
        "case.py",
        "exception_mutation",
        "('first', *(raw, 'third'))",
        ("node:Starred",),
    ),
    "chained_assignment_later_target": (
        {
            "case.py": '''def leak(raw):
    a = ValueError("fixed")
    b = ValueError("fixed")
    a.args, x = b.args = (("fixed",), raw)
    raise b
''',
        },
        "case.py",
        "exception_mutation",
        "(('fixed',), raw)",
        ("raw",),
    ),
    "loop_iterable_sensitive_target": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    for e.args, item in [(raw, 1)]:
        pass
    return e
''',
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "definition_helper_default_raw": (
        {
            "case.py": '''import os

def bad_text():
    return os.environ.get("X", "")

class E(Exception):
    def __init__(self, message=bad_text()):
        super().__init__(message)

def leak():
    raise E()
''',
        },
        "case.py",
        "class_message_default",
        "bad_text()",
        ("call-method:os.environ.get",),
    ),
    "function_local_external_exception_raw": (
        {
            "case.py": '''def leak(raw):
    from fastapi import exceptions
    raise exceptions.HTTPException(status_code=400, detail=raw)
''',
        },
        "case.py",
        "http_detail_leaf",
        "raw",
        ("raw",),
    ),
    "nested_class_decorator_outer_binding": (
        {
            "case.py": '''LABEL = "fixed"
class Outer:
    LABEL = object()
    @ValueError(LABEL)
    class Inner:
        pass
''',
        },
        "case.py",
        "exception_call",
        "LABEL",
        ("call:object",),
    ),
    "outer_parameter_capture": (
        {
            "case.py": '''def outer(msg):
    def inner():
        raise ValueError(msg)
    return inner
''',
        },
        "case.py",
        "exception_call",
        "msg",
        ("msg",),
    ),
    "factory_alias_cycle": (
        {
            "case.py": '''def factory():
    err = ValueError("fixed")
    err = err
    return err

def leak():
    raise factory()
''',
        },
        "case.py",
        "raise_unknown_call",
        "factory()",
        ("raise_call:factory",),
    ),
}

SIXTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "package_initializer_exact_filename": {
        "app/labels.py": 'TEXT = "fixed"\n',
        "app/errors__init__.py": '''from .labels import TEXT

def safe():
    raise ValueError(TEXT)
''',
    },
    "starred_unpack_pairing_control": {
        "case.py": '''def safe():
    first, second = ("fixed", "still")
    raise ValueError(second)
''',
    },
    "chained_assignment_fixed": {
        "case.py": '''def safe():
    a = ValueError("fixed")
    b = ValueError("fixed")
    a.args = b.args = ("fixed",)
    return a, b
''',
    },
    "literal_loop_target_pairing_control": {
        "case.py": '''def safe(value):
    e = ValueError("fixed")
    for e.args, item in [(("fixed",), value)]:
        pass
    return e
''',
    },
    "module_helper_default_control": {
        "case.py": '''def fixed_text():
    return "fixed"

class E(Exception):
    def __init__(self, message=fixed_text()):
        super().__init__(message)

def safe():
    raise E()
''',
    },
    "definition_default_module_constant_control": {
        "case.py": '''MSG = "fixed"

def f(MSG=ValueError(MSG)):
    pass
''',
    },
    "outer_parameter_local_shadow_control": {
        "case.py": '''def outer(msg):
    def inner():
        msg = "fixed"
        raise ValueError(msg)
    return inner
''',
    },
    "known_ordinary_call_shape_control": {
        "case.py": '''def inspect_args(*args):
    return None

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

inspect_args(setattr, E, "__init__")

def safe(raw):
    raise E(raw)
''',
    },
    "known_ordinary_bound_call_shape_control": {
        "case.py": '''def inspect_args(*args):
    return lambda *a: None

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

inspect_args(setattr, E)("__init__", Exception.__init__)

def safe(raw):
    raise E(raw)
''',
    },
    "class_definition_prefix_default_control": {
        "case.py": '''import os
MSG = "fixed"

class E(Exception):
    def __init__(self, message=MSG):
        super().__init__(message)
    MSG = os.environ.get("X", "")

def safe():
    raise E()
''',
    },
    "function_local_fastapi_control": {
        "case.py": '''def safe():
    from fastapi import exceptions
    raise exceptions.HTTPException(status_code=400, detail="fixed")
''',
    },
    "function_default_body_assignment_scope_control": {
        "case.py": '''LABEL = "fixed"

def f(value, err=ValueError(LABEL)):
    LABEL = value
    return err
''',
    },
    "nested_class_body_scope_control": {
        "case.py": '''LABEL = "fixed"
class Outer:
    LABEL = object()
    class Inner:
        exc = ValueError(LABEL)
''',
    },
    "decorator_enclosing_scope_control": {
        "case.py": '''LABEL = "fixed"

def wrap(value):
    return lambda f: f

@wrap(ValueError(LABEL))
def f():
    LABEL = "bad"
    return f
''',
    },
}


def sixth_fixture_names() -> frozenset[str]:
    return frozenset(SIXTH_CASES)
