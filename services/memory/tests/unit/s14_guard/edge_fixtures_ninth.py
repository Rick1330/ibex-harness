"""Ninth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

NINTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "starred_slice_prefix_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    first, *rest = (1, e.__notes__)
    rest[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "starred_slice_suffix_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    *rest, last = (e.__notes__, 1)
    rest[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "starred_slice_middle_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    first, *rest = (1, e.__notes__, 2)
    rest[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "starred_wrapper_direct_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    *rest, = (e.__notes__,)
    rest[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "nonliteral_tuple_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    pair = (e.__notes__,)
    notes, = pair
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "star_wrapper_nested_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    (head, *rest), = (("fixed", e.__notes__),)
    rest[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "star_wrapper_head_rest_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    head, *rest = ("fixed", e.__notes__)
    rest[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "iterable_unpack_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = iter((e.__notes__,))
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "unknown_unpack_source_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = notes_source(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "loop_target_container_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    for notes in (e.__notes__,):
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "loop_alias_container_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    items = (e.__notes__,)
    for notes in items:
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "comprehension_target_container_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    [notes.append(raw) for notes in (e.__notes__,)]
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "try_star_body_none": (
        {
            "case.py": '''def make():
    try:
        return None
    except* ValueError:
        pass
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
    "try_star_handler_none": (
        {
            "case.py": '''def make(group):
    value = ValueError("fixed")
    try:
        raise group
    except* ValueError:
        value = None
    return value

def leak(group):
    raise make(group)
'''
        },
        "case.py",
        "raise_unknown_call",
        "make(group)",
        ("raise_call:make",),
    ),
    "try_star_finally_none": (
        {
            "case.py": '''def make(group):
    try:
        value = group
    except* ValueError:
        pass
    finally:
        return None
    return ValueError("fixed")

def leak(group):
    raise make(group)
'''
        },
        "case.py",
        "raise_unknown_call",
        "make(group)",
        ("raise_call:make",),
    ),
    "type_alias_init_binding": (
        {
            "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    type __init__ = int

def leak(raw):
    raise E(raw)
'''
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
    ),
}

NINTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "starred_rhs_comma_control": {
        "case.py": '''def safe():
    left, right = (1, *[2])
'''
    },
    "starred_rhs_call_control": {
        "case.py": '''def safe(label):
    left, right = (label, *("x",))
    print(left)
'''
    },
    "starred_rhs_escape_control": {
        "case.py": '''def helper(value):
    return value

def safe():
    first, *rest = (*[1, 2], 3)
    helper(first)
    return rest
'''
    },
    "starred_rhs_exception_control": {
        "case.py": '''def safe():
    e = ValueError("fixed")
    first, *rest = (*("fixed",), "other")
    raise e
'''
    },
    "loop_target_safe_control": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    for notes in ([],):
        notes.append(raw)
    raise e
'''
    },
    "comprehension_target_safe_control": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    [notes.append(raw) for notes in ([],)]
    raise e
'''
    },
    "try_star_exception_control": {
        "case.py": '''def make(group):
    try:
        raise group
    except* ValueError:
        pass
    return ValueError("fixed")

def safe(group):
    raise make(group)
'''
    },
    "try_star_exception_group_control": {
        "case.py": '''def make():
    try:
        raise ExceptionGroup("fixed", (ValueError("fixed"),))
    except* ValueError:
        pass
    return ValueError("fixed")

def safe():
    raise make()
'''
    },
    "class_annotation_only_init_control": {
        "case.py": '''class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    __init__: object

def safe(raw):
    raise E(raw)
'''
    },
    "type_alias_unrelated_control": {
        "case.py": '''type Alias = int

class E(Exception):
    def __init__(self, payload, message="fixed"):
        super().__init__(message)
    type Other = int

def safe(raw):
    raise E(raw)
'''
    },
}


def ninth_fixture_names() -> frozenset[str]:
    return frozenset(NINTH_CASES)
