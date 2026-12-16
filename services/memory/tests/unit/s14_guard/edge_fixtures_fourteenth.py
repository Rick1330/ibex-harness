"""Fourteenth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

FOURTEENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "transitive_propagation_forward_order": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def inner(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def outer(holder, raw):
    inner(holder, raw)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    outer(Holder(e), raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "transitive_propagation_reversed_order": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    outer(Holder(e), raw)
    raise e

def outer(holder, raw):
    inner(holder, raw)

def inner(holder, raw):
    notes, = holder.tuple
    notes.append(raw)
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "starred_helper_call": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    mutate(*(Holder(e), raw))
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "kwargs_dict_alias_helper_call": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    args = {"holder": Holder(e), "raw": raw}
    mutate(**args)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "kwargs_dict_literal_helper_call": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    mutate(**{"holder": Holder(e), "raw": raw})
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "kwargs_alias_chain_helper_call": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    args = {"holder": Holder(e), "raw": raw}
    other = args
    mutate(**other)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "unresolved_starred_call": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw, args):
    mutate(*args)
    raise ValueError("fixed")
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "unresolved_kwargs_call": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw, kwargs):
    mutate(**kwargs)
    raise ValueError("fixed")
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
}


def fourteenth_fixture_names() -> frozenset[str]:
    return frozenset(FOURTEENTH_CASES)
