"""Clean control fixture data for the S14 guard tests."""

from __future__ import annotations

CLEAN_CASES: dict[str, dict[str, str]] = {
    "posonly_keyword_only_contract": {"case.py": '''class E(Exception):
    def __init__(self, message, /, *, field=None):
        super().__init__(message)

def safe(raw):
    raise E("fixed", field=raw)
'''},
    "single_partial_binding": {"case.py": '''from functools import partial

def safe(raw):
    e = ValueError("fixed")
    put = partial(setattr, e, "other")
    put((raw,))
    raise e
'''},
    "lambda_literal_argument": {"case.py": '''def safe(raw):
    return (lambda msg: ValueError("fixed"))(raw)
'''},
    "class_body_literal_argument": {"case.py": '''def safe():
    class C:
        exc = ValueError("fixed")
    return C.exc
'''},
    "fixed_default_message": {"case.py": '''DEFAULT = "fixed"

class E(Exception):
    def __init__(self, message=DEFAULT):
        super().__init__(message)

def safe():
    raise E()
'''},
    "type_name_without_star": {"case.py": '''def safe(value):
    raise ValueError(f"{type(value).__name__}")
'''},
    "imported_constant_importer_shadow": {
        "producer.py": 'TEXT = tuple(("fixed",))\n',
        "case.py": '''tuple = object()
from producer import TEXT

def safe():
    raise ValueError(TEXT)
''',
    },
    "helper_acyclic_local_alias": {"case.py": '''def factory():
    err = ValueError("fixed")
    alias = err
    return alias

def safe():
    raise factory()
'''},
    "builtin_len_without_binding": {"case.py": '''def safe(value):
    raise ValueError(f"count {len(value)}")
'''},
    "unchanged_helper_binding": {"case.py": '''def helper(value):
    return "fixed"

def safe(raw):
    raise ValueError(helper(raw))
'''},
    "literal_unpacking_mutation": {"case.py": '''def safe():
    e = ValueError("fixed")
    e.args, = [("fixed",)]
    return e
'''},
    "relative_import_structured_field_safe": {
        "__init__.py": "",
        "errors.py": '''class LocalError(Exception):
    def __init__(self, payload):
        super().__init__("fixed")
''',
        "case.py": '''def safe(raw):
    from .errors import LocalError
    return LocalError(raw)
''',
    },
    "conditional_patch_unpatched_control": {
        "case.py": '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def safe(raw):
    raise E(raw)
''',
    },
    "nested_closure_literal_control": {
        "case.py": '''msg = "fixed"
def factory():
    msg = "fixed"
    def inner():
        raise ValueError(msg)
    return inner
''',
    },
    "class_body_default_literal_safe": {
        "case.py": '''raw = "fixed"
class E(Exception):
    raw = "fixed"
    def __init__(self, message=raw):
        super().__init__(message)
def safe():
    raise E()
''',
    },
    "local_dot_import_structured_field_safe": {
        "__init__.py": "",
        "errors.py": '''class LocalError(Exception):
    def __init__(self, payload):
        super().__init__("fixed")
''',
        "case.py": '''def safe(raw):
    from . import errors
    return errors.LocalError(raw)
''',
    },
    "for_target_safe_literal_iter": {
        "case.py": '''def safe():
    e = ValueError("fixed")
    for e.args in [("fixed",)]:
        pass
    return e
''',
    },
    "outer_parameter_literal_closure_control": {
        "case.py": '''def factory(flag):
    msg = "fixed"
    def inner():
        raise ValueError(msg)
    return inner
''',
    },
    "imported_setter_unpatched_control": {
        "setters.py": "S = setattr\n",
        "case.py": '''from setters import S

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def safe(raw):
    raise E(raw)
''',
    },
    "normal_builtins_with_unrelated_constant": {
        "case.py": '''MESSAGE = "fixed"

def safe(raw):
    raise ValueError(
        f"count {len(raw)} type {type(raw).__name__} {tuple(("fixed",))} {MESSAGE}"
    )
''',
    },
    "imported_partial_unpatched_control": {
        "helper.py": "from functools import partial as P\n",
        "case.py": '''from helper import P

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def safe(raw):
    raise E(raw)
''',
    },
    "simple_module_alias_control": {
        "module_a.py": 'TEXT = "fixed"\n',
        "module_b.py": '''TEXT = "fixed"
def leak():
    raise ValueError(TEXT)
''',
        "writer.py": '''import module_a
def safe():
    t = module_a
    return t
''',
    },
}


APP_ROOT_CLEAN_CASES = frozenset(
    {
        "relative_import_structured_field_safe",
        "local_dot_import_structured_field_safe",
    }
)


def clean_fixture_names() -> frozenset[str]:
    return frozenset(CLEAN_CASES)
