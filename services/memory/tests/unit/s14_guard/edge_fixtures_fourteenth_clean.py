"""Fourteenth-pass clean control fixture data for the S14 guard tests."""

from __future__ import annotations

FOURTEENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "safe_transitive_propagation": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def inner(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def outer(holder, raw):
    inner(holder, raw)

def safe(raw):
    outer(Holder([]), raw)
'''
    },
    "safe_starred_literal": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def safe(raw):
    mutate(*(Holder([]), raw))
'''
    },
    "safe_kwargs_dict_alias": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def safe(raw):
    args = {"holder": Holder([]), "raw": raw}
    mutate(**args)
'''
    },
    "safe_kwargs_dict_literal": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def safe(raw):
    mutate(**{"holder": Holder([]), "raw": raw})
'''
    },
}


def fourteenth_clean_fixture_names() -> frozenset[str]:
    return frozenset(FOURTEENTH_CLEAN_CASES)
