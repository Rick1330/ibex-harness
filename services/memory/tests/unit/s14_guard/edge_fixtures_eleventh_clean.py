"""Eleventh-pass clean control fixture data for the S14 guard tests."""

from __future__ import annotations

ELEVENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "safe_attribute_coords": {
        "case.py": '''class Point:
    def __init__(self):
        self.coords = (1, 2)

def safe(raw):
    p = Point()
    x, y = p.coords
    values = []
    values.append(raw)
    return values
'''
    },
    "safe_attribute_literal_proxy": {
        "case.py": '''class Holder:
    def __init__(self):
        self.tuple = ([],)

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
    return notes
'''
    },
    "safe_comprehension_list": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    notes, = [[] for _ in [0]]
    notes.append(raw)
    raise e
'''
    },
    "safe_comprehension_generator": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    notes, = ([] for _ in [0])
    notes.append(raw)
    raise e
'''
    },
    "safe_comprehension_dict_values": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    notes, = {0: [] for _ in [0]}.values()
    notes.append(raw)
    raise e
'''
    },
    "safe_comprehension_set": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    notes, = {() for _ in [0]}
    notes += (raw,)
    raise e
'''
    },
    "safe_helper_recursive": {
        "case.py": '''def rec(n):
    if n:
        return rec(n - 1)
    return []

def safe(raw):
    e = ValueError("fixed")
    pair = rec(2)
    notes, = pair
    notes.append(raw)
    raise e
'''
    },
    "safe_helper_identity_literal": {
        "case.py": '''def identity(value):
    return value

def safe(raw):
    e = ValueError("fixed")
    notes, = identity([])
    notes.append(raw)
    raise e
'''
    },
    "safe_helper_instance_method": {
        "case.py": '''class Helper:
    def get(self, e):
        return ([],)

def safe(raw):
    e = ValueError("fixed")
    helper = Helper()
    notes, = helper.get(e)
    notes.append(raw)
    raise e
'''
    },
    "safe_helper_staticmethod": {
        "case.py": '''class Helper:
    @staticmethod
    def get(e):
        return ([],)

def safe(raw):
    e = ValueError("fixed")
    notes, = Helper.get(e)
    notes.append(raw)
    raise e
'''
    },
    "safe_imported_attr_proxy": {
        "case.py": '''import helper

def safe(raw):
    e = ValueError("fixed")
    notes, = helper.get_notes(e)
    notes.append(raw)
    raise e
'''
    },
    "safe_comprehension_self_cycle": {
        "case.py": '''def safe(raw):
    e = ValueError("fixed")
    items = []
    items = [item for item in items]
    notes, = items
    notes.append(raw)
    raise e
'''
    },
}


def eleventh_clean_fixture_names() -> frozenset[str]:
    return frozenset(ELEVENTH_CLEAN_CASES)
