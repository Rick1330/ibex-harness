"""Sixteenth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

SIXTEENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "nested_spread_unresolved_prefix": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw, prefix):
    e = ValueError("fixed")
    e.add_note("fixed")
    mutate(*(*prefix, Holder(e), raw))
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "nested_spread_literal_empty": (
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
    mutate(*(*(), Holder(e), raw))
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "unresolved_positional_literal": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw, holder):
    mutate(*(holder, raw))
    raise ValueError("fixed")
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "nested_spread_unresolved_prefix_safe_value": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def leak(raw, prefix):
    mutate(*(*prefix, Holder("safe"), raw))
    raise ValueError("fixed")
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
}


def sixteenth_fixture_names() -> frozenset[str]:
    return frozenset(SIXTEENTH_CASES)
