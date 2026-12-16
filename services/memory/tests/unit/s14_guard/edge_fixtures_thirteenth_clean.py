"""Thirteenth-pass clean control fixture data for the S14 guard tests."""

from __future__ import annotations

THIRTEENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "safe_annotated_parameter_late_direct_write": {
        "case.py": '''class Holder:
    tuple: tuple
    def __init__(self):
        self.tuple = ([],)

def safe(holder: Holder, raw):
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    return notes
'''
    },
    "safe_known_self_late_direct_write": {
        "case.py": '''class Holder:
    def __init__(self):
        self.tuple = ([],)
    def safe(self, raw):
        notes, = self.tuple
        self.tuple = ([],)
        notes.append(raw)
        return notes
'''
    },
    "safe_inherited_late_direct_write": {
        "case.py": '''class Base:
    def __init__(self):
        self.tuple = ([],)

class Holder(Base):
    pass

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    return notes
'''
    },
}


def thirteenth_clean_fixture_names() -> frozenset[str]:
    return frozenset(THIRTEENTH_CLEAN_CASES)
