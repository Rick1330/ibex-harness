"""Tenth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

TENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "proxy_call_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    pair = notes_source(e)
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
    "alias_call_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    pair = notes_source(e)
    other = pair
    notes, = other
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "star_proxy_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    pair = notes_source(e)
    *rest, = pair
    rest[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "loop_proxy_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    items = notes_source(e)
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
    "comprehension_proxy_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    items = notes_source(e)
    [notes.append(raw) for notes in items]
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "augmented_proxy_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = notes_source(e)
    notes += [raw]
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "[raw]",
        ("collection:List",),
    ),
    "augmented_loop_proxy_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    for notes in notes_source(e):
        notes += [raw]
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "[raw]",
        ("collection:List",),
    ),
    "helper_escape_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def mutate(notes, raw):
    notes.append(raw)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = notes_source(e)
    mutate(notes, raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "notes",
        ("container_escape",),
    ),
    "nested_wrapper_container_alias": (
        {
            "case.py": '''def notes_source(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = notes_source(e)
    holder = (notes,)
    holder[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "unresolved_source_container_alias": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = unknown_source(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "shadowed_local_list_wrapper": (
        {
            "case.py": '''def list(x):
    return (x.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = list(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "shadowed_module_iter_wrapper": (
        {
            "case.py": '''def iter(x):
    return (x.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = iter(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "shadowed_wrapper_fail_closed": (
        {
            "case.py": '''def list(x):
    return ([],)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = list(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
}

TENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "safe_local_source_proxy_control": {
        "case.py": '''def safe_source(e):
    return ([],)

def safe(raw):
    e = ValueError("fixed")
    pair = safe_source(e)
    notes, = pair
    notes.append(raw)
    raise e
'''
    },
    "builtin_iter_wrapper_safe_control": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    notes, = iter(([],))
    notes.append(raw)
    raise e
'''
    },
    "builtin_list_wrapper_safe_control": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    items = list([[],])
    notes, = items
    notes.append(raw)
    raise e
'''
    },
}


def tenth_fixture_names() -> frozenset[str]:
    return frozenset(TENTH_CASES)
