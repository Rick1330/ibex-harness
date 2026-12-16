"""Twelfth-pass clean control fixture data for the S14 guard tests."""

from __future__ import annotations

TWELFTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "module_attr_function_safe": {
        "helper.py": '''def get_notes(e):
    return ([],)
''',
        "case.py": '''import helper

def safe(raw):
    e = ValueError("fixed")
    notes, = helper.get_notes(e)
    notes.append(raw)
    raise e
''',
    },
    "safe_delegated_field_literal": {
        "case.py": '''class Holder:
    tuple: tuple
    def __init__(self):
        self.load()
    def load(self):
        self.tuple = ([],)

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
    return notes
'''
    },
    "safe_class_default_field": {
        "case.py": '''class Holder:
    tuple = ([],)

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
    return notes
'''
    },
    "safe_inherited_constructor_field": {
        "case.py": '''class Base:
    def __init__(self):
        self.tuple = ([],)

class Holder(Base):
    pass

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
    return notes
'''
    },
    "safe_inherited_annotation_field": {
        "case.py": '''class Base:
    def __init__(self):
        self.tuple = ([],)

class Holder(Base):
    tuple: tuple

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
    return notes
'''
    },
    "safe_late_attribute_write": {
        "case.py": '''class Holder:
    def __init__(self):
        self.tuple = ([],)

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    return notes
'''
    },
    "safe_walrus_holder": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def safe(raw):
    if (holder := Holder([])):
        notes, = holder.tuple
        notes.append(raw)
        return notes
    return []
'''
    },
    "safe_helper_parameter_holder": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def mutate(holder, raw):
    notes, = holder.tuple
    notes.append(raw)

def safe(raw):
    mutate(Holder([]), raw)
'''
    },
    "safe_inherited_method_return": {
        "case.py": '''class Base:
    def get(self, e):
        return ([],)

class Helper(Base):
    pass

def safe(raw):
    e = ValueError("fixed")
    helper = Helper()
    notes, = helper.get(e)
    notes.append(raw)
    raise e
'''
    },
    "safe_super_method_return": {
        "case.py": '''class Base:
    def get(self, e):
        return ([],)

class Helper(Base):
    def get(self, e):
        return super().get(e)

def safe(raw):
    e = ValueError("fixed")
    helper = Helper()
    notes, = helper.get(e)
    notes.append(raw)
    raise e
''',
    },
}


def twelfth_clean_fixture_names() -> frozenset[str]:
    return frozenset(TWELFTH_CLEAN_CASES)
