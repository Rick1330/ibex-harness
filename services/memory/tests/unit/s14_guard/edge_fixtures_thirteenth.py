"""Thirteenth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

THIRTEENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "annotation_setattr_late_direct_write": (
        {
            "case.py": '''class Holder:
    tuple: tuple
    def __init__(self, e):
        setattr(self, "tuple", (e.__notes__,))

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "annotation_unresolved_method_late_direct_write": (
        {
            "case.py": '''class Holder:
    tuple: tuple
    def __init__(self, e):
        self.load(e)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "inherited_annotation_late_direct_write": (
        {
            "case.py": '''class Base:
    tuple: tuple

class Holder(Base):
    tuple: tuple

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder()
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "inherited_unknown_late_direct_write": (
        {
            "case.py": '''class Base:
    pass

class Holder(Base):
    pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder()
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "external_parameter_late_direct_write": (
        {
            "case.py": '''def leak(holder, raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "external_parameter_no_exception_late_direct_write": (
        {
            "case.py": '''def leak(holder, raw):
    notes, = holder.tuple
    holder.tuple = ([],)
    notes.append(raw)
    raise ValueError("fixed")
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "external_module_attribute_late_direct_write": (
        {
            "case.py": '''import ext

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = ext.holder.tuple
    ext.holder.tuple = ([],)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "ext.holder.tuple",
        ("ext.holder.tuple",),
    ),
}


def thirteenth_fixture_names() -> frozenset[str]:
    return frozenset(THIRTEENTH_CASES)
