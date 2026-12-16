"""Sixteenth-pass clean control fixture data for the S14 guard tests."""

from __future__ import annotations

SIXTEENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "safe_nested_spread_empty_tuple": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def safe(raw):
    mutate(*(*(), Holder([]), raw))
'''
    },
    "safe_nested_spread_empty_alias": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def safe(raw):
    prefix = ()
    mutate(*(*prefix, Holder([]), raw))
'''
    },
}


def sixteenth_clean_fixture_names() -> frozenset[str]:
    return frozenset(SIXTEENTH_CLEAN_CASES)
