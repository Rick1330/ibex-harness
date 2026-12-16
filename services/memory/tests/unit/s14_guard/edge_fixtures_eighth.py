"""Eighth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

EIGHTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "starred_target_container_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, *rest = (e.__notes__,)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "starred_value_container_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = (e.__notes__, *())
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "mismatched_container_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = (e.__notes__, "extra")
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "class_except_init_binding": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    try:
        raise ValueError("x")
    except ValueError as __init__:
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
    "class_match_as_init_binding": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    match Exception.__init__:
        case __init__:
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
    "class_match_star_init_binding": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    match [Exception.__init__]:
        case [*__init__]:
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
    "class_match_mapping_init_binding": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    match {"x": Exception.__init__}:
        case {"x": value, **__init__}:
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
    "class_import_from_init_binding": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    from builtins import ValueError as __init__

def leak(raw):
    raise E(raw)
'''
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
    "class_import_module_new_binding": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    import os as __new__

def leak(raw):
    raise E(raw)
'''
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
    "class_nested_function_init": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    if True:
        def __init__(self, payload):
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
    "class_nested_class_init": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    class __init__:
        def __init__(self, instance, payload):
            instance.args = (payload,)

def leak(raw):
    raise E(raw)
'''
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
    "class_default_header_walrus": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    def other(self, x=(__init__ := Exception.__init__)):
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
    "class_decorator_header_walrus": (
        {
            "case.py": '''def deco(value):
    return lambda fn: fn

class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    @deco((__init__ := Exception.__init__))
    def other(self):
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
    "class_annotation_header_walrus": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    def other(self, value: (__init__ := object)):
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
    "class_header_class_base_walrus": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    class Inner((__init__ := Exception)):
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
    "class_alias_before_later_assignment": (
        {
            "case.py": '''import os
LABEL = os.environ.get("X", "")
class C:
    alias = LABEL
    LABEL = "fixed"
    exc = ValueError(alias)
'''
        },
        "case.py",
        "exception_call",
        "alias",
        ("LABEL",),
    ),
    "class_alias_chain_before_later_assignment": (
        {
            "case.py": '''import os
LABEL = os.environ.get("X", "")
class C:
    first = LABEL
    second = first
    LABEL = "fixed"
    exc = ValueError(second)
'''
        },
        "case.py",
        "exception_call",
        "second",
        ("LABEL",),
    ),
    "guarded_factory_rebound_none": (
        {
            "case.py": '''def make():
    x = ValueError("fixed")
    if x is not None:
        x = None
        return x
    return ValueError("other")

def leak():
    raise make()
'''
        },
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
}

EIGHTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "starred_target_unrelated_control": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    values, *rest = ([],)
    values.append(raw)
    raise e
'''
    },
    "unstarred_exact_unrelated_control": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    notes, = ([],)
    notes.append(raw)
    raise e
'''
    },
    "class_initializer_no_later_write_control": {
        "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    def other(self, value=(1,)):
        return value

def safe(raw):
    raise E(raw)
'''
    },
    "class_alias_after_prior_assignment_control": {
        "case.py": '''import os
LABEL = os.environ.get("X", "")
class C:
    LABEL = "fixed"
    alias = LABEL
    exc = ValueError(alias)
'''
    },
    "class_alias_chain_after_prior_assignment_control": {
        "case.py": '''import os
LABEL = os.environ.get("X", "")
class C:
    LABEL = "fixed"
    first = LABEL
    second = first
    exc = ValueError(second)
'''
    },
    "guarded_factory_unrebound_control": {
        "case.py": '''def make():
    x = ValueError("fixed")
    if x is not None:
        return x
    return ValueError("other")

def safe():
    raise make()
'''
    },
    "guarded_factory_helper_sibling_control": {
        "case.py": '''def b():
    return ValueError("fixed")

def make():
    x = b()
    if x is not None:
        return x
    else:
        return b()

def safe():
    raise make()
'''
    },
    "guarded_maybe_null_helper_control": {
        "case.py": '''def stale(err):
    if err:
        return ValueError("fixed")
    return None

def make(err):
    x = stale(err)
    if x is not None:
        return x
    return ValueError("other")

def safe(err):
    raise make(err)
'''
    },
}


def eighth_fixture_names() -> frozenset[str]:
    return frozenset(EIGHTH_CASES)
