"""Seventh-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

_GETATTR_ERRORS = '''class LocalError(Exception):
    def __init__(self, option, message="fixed"):
        super().__init__(message)
'''

_PATCH_BASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
{body}

def leak(raw):
    raise E(raw)
'''

_CLASS_INIT_E = '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
{body}

def leak(raw):
    raise E(raw)
'''

SEVENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "nested_header_walrus": (
        {
            "case.py": '''def f():
    label = "fixed"
    def inner(value=(label := "raw")):
        pass
    raise ValueError(label)
'''
        },
        "case.py",
        "exception_call",
        "label",
        ("label(walrus)",),
    ),
    "inner_self_parameter": (
        {
            "case.py": '''def f():
    self = "fixed"
    def inner(self):
        raise ValueError(self)
'''
        },
        "case.py",
        "exception_call",
        "self",
        ("self",),
    ),
    "comprehension_target_inside": (
        {
            "case.py": '''def leak(raw):
    return [ValueError(label) for label in (raw,)]
'''
        },
        "case.py",
        "exception_call",
        "label",
        ("label(comprehension)",),
    ),
    "new_starred_first_argument": (
        {
            "case.py": '''def leak(args):
    ValueError.__new__(*args)
'''
        },
        "case.py",
        "exception_call",
        "*args",
        ("node:Starred",),
    ),
    "getattr_scanned_missing": (
        {
            "errors.py": "X = 1\n",
            "case.py": '''import errors

def leak(raw):
    return getattr(errors, "Missing")(raw)
''',
        },
        "case.py",
        "dynamic_call",
        "getattr(errors, 'Missing')(raw)",
        ("getattr:errors.Missing",),
    ),
    "getattr_scanned_constructor_raw": (
        {
            "errors.py": _GETATTR_ERRORS,
            "case.py": '''import errors

def leak(option, raw):
    return getattr(errors, "LocalError")(option, raw)
''',
        },
        "case.py",
        "exception_call",
        "raw",
        ("raw",),
    ),
    "loop_target_class_patch": (
        {
            "case.py": _PATCH_BASE.format(
                body='''    for E.__init__ in [Exception.__init__]:
        pass'''
            )
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
    "comprehension_target_class_patch": (
        {
            "case.py": _PATCH_BASE.format(
                body="    [E.__init__ for E.__init__ in [Exception.__init__]]"
            )
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
    "with_target_class_patch": (
        {
            "case.py": '''class CM:
    def __enter__(self):
        return Exception.__init__
    def __exit__(self, *args):
        pass

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    with CM() as E.__init__:
        pass

def leak(raw):
    raise E(raw)
'''
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
    "class_delete_init": (
        {
            "case.py": _CLASS_INIT_E.format(body="    del __init__")
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
    "class_loop_init_write": (
        {
            "case.py": _CLASS_INIT_E.format(
                body='''    for __init__ in [Exception.__init__]:
        pass'''
            )
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
    "variadic_base_call": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, *args):
        super().__init__(args)
'''
        },
        "case.py",
        "exception_call",
        "args",
        ("args",),
    ),
    "factory_no_return": (
        {
            "case.py": '''def make():
    pass

def leak():
    raise make()
'''
        },
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
    "factory_bare_return": (
        {
            "case.py": '''def make():
    return

def leak():
    raise make()
'''
        },
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
    "factory_none_return": (
        {
            "case.py": '''def make():
    return None

def leak():
    raise make()
'''
        },
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
    "factory_implicit_fallthrough": (
        {
            "case.py": '''def make(flag):
    if flag:
        return ValueError("fixed")

def leak():
    raise make()
'''
        },
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
    "factory_async": (
        {
            "case.py": '''async def make():
    return ValueError("fixed")

def leak():
    raise make()
'''
        },
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
    "factory_generator": (
        {
            "case.py": '''def make():
    yield ValueError("fixed")

def leak():
    raise make()
'''
        },
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
    "unpacked_container_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = (e.__notes__,)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "dynamic_subscript_assignment": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    key = "__notes__"
    getattr(e, "__dict__")[key] = [raw]
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "[raw]",
        ("collection:List",),
    ),
    "dynamic_subscript_loop_target": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    key = "__notes__"
    for getattr(e, "__dict__")[key] in [[raw]]:
        pass
    return e
'''
        },
        "case.py",
        "exception_mutation",
        "[raw]",
        ("collection:List",),
    ),
    "dynamic_subscript_comprehension_target": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    key = "__notes__"
    return [
        getattr(e, "__dict__")[key]
        for getattr(e, "__dict__")[key] in [[raw]]
    ]
'''
        },
        "case.py",
        "exception_mutation",
        "[raw]",
        ("collection:List",),
    ),
    "class_later_assignment": (
        {
            "case.py": '''import os
LABEL = os.environ.get("X", "")
class C:
    exc = ValueError(LABEL)
    LABEL = "fixed"
'''
        },
        "case.py",
        "exception_call",
        "LABEL",
        ("LABEL",),
    ),
    "class_uncertain_assignment_order": (
        {
            "case.py": '''import os
LABEL = os.environ.get("X", "")
class C:
    if True:
        LABEL = "fixed"
    exc = ValueError(LABEL)
'''
        },
        "case.py",
        "exception_call",
        "LABEL",
        ("LABEL(class_uncertain)",),
    ),
    "captured_alias_unsafe": (
        {
            "case.py": '''def outer(raw):
    label = raw
    alias = label
    def inner():
        label = "fixed"
        raise ValueError(alias)
    return inner
'''
        },
        "case.py",
        "exception_call",
        "alias",
        ("raw",),
    ),
}

SEVENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "nested_header_literal_control": {
        "case.py": '''def safe():
    label = "fixed"
    def inner(value=label):
        pass
    raise ValueError(label)
'''
    },
    "inner_parameter_outer_literal_control": {
        "case.py": '''def safe():
    self = "fixed"
    def inner(other):
        raise ValueError(self)
'''
    },
    "comprehension_target_outside_control": {
        "case.py": '''def safe():
    label = "fixed"
    values = [label for label in ()]
    raise ValueError(label)
'''
    },
    "new_explicit_class_literal_control": {
        "case.py": '''def safe():
    ValueError.__new__(ValueError, "fixed")
'''
    },
    "getattr_scanned_constructor_safe": {
        "errors.py": _GETATTR_ERRORS,
        "case.py": '''import errors

def safe(option):
    return getattr(errors, "LocalError")(option)

def safe_direct(option):
    return errors.LocalError(option)
''',
    },
    "ordinary_loop_and_with_target_control": {
        "case.py": '''class CM:
    def __enter__(self):
        return Exception.__init__
    def __exit__(self, *args):
        pass

class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)

def patch():
    for target in [Exception.__init__]:
        pass
    with CM() as other:
        pass

def safe(raw):
    raise E(raw)
'''
    },
    "class_initializer_no_later_write_control": {
        "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    def other(self):
        return None

def safe(raw):
    raise E(raw)
'''
    },
    "variadic_prefix_nonvariadic_control": {
        "case.py": '''class E(Exception):
    def __init__(self, message="fixed"):
        super().__init__(message)

def safe():
    raise E()
'''
    },
    "factory_branch_returns_control": {
        "case.py": '''def make(flag):
    if flag:
        return ValueError("fixed")
    else:
        return ValueError("other")

def safe(flag):
    raise make(flag)
'''
    },
    "unpacked_unrelated_container_control": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    notes, = ([],)
    notes.append(raw)
    raise e
'''
    },
    "dynamic_subscript_unrelated_dict_control": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    key = "k"
    data = {}
    data[key] = raw
    raise e
'''
    },
    "class_prior_assignment_control": {
        "case.py": '''import os
LABEL = os.environ.get("X", "")
class C:
    LABEL = "fixed"
    exc = ValueError(LABEL)
'''
    },
    "captured_alias_fixed_control": {
        "case.py": '''def outer():
    outer_label = "fixed"
    alias = outer_label
    def inner(raw):
        outer_label = raw
        raise ValueError(alias)
    return inner
'''
    },
    "ordinary_noncyclic_alias_control": {
        "case.py": '''def safe():
    values = []
    alias = values
    return alias
'''
    },
}


def seventh_fixture_names() -> frozenset[str]:
    return frozenset(SEVENTH_CASES)
