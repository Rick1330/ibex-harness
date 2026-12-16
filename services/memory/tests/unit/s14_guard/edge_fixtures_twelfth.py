"""Twelfth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

TWELFTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "module_attr_function_call": (
        {
            "helper.py": '''def get_notes(e):
    return (e.__notes__,)
''',
            "case.py": '''import helper

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = helper.get_notes(e)
    notes.append(raw)
    raise e
''',
        },
        "case.py",
        "exception_mutation",
        "helper.get_notes(e)",
        ("call-method:helper.get_notes",),
    ),
    "module_alias_attr_function_call": (
        {
            "helper.py": '''def get_notes(e):
    return (e.__notes__,)
''',
            "case.py": '''import helper as h

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = h.get_notes(e)
    notes.append(raw)
    raise e
''',
        },
        "case.py",
        "exception_mutation",
        "h.get_notes(e)",
        ("call-method:h.get_notes",),
    ),
    "module_attr_function_direct_assign": (
        {
            "helper.py": '''def get_notes(e):
    return (e.__notes__,)
''',
            "case.py": '''import helper

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes = helper.get_notes(e)
    notes[0].append(raw)
    raise e
''',
        },
        "case.py",
        "exception_mutation",
        "helper.get_notes(e)",
        ("call-method:helper.get_notes",),
    ),
    "delegated_annotation_field": (
        {
            "case.py": '''class Holder:
    tuple: tuple
    def __init__(self, e):
        self.load(e)
    def load(self, e):
        self.tuple = (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "delegated_default_field": (
        {
            "case.py": '''class Holder:
    tuple = ()
    def __init__(self, e):
        self.load(e)
    def load(self, e):
        self.tuple = (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "annotation_only_unresolved": (
        {
            "case.py": '''class Holder:
    tuple: tuple
    def __init__(self):
        pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "inherited_constructor_dirty": (
        {
            "case.py": '''class Base:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

class Holder(Base):
    tuple: tuple

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "inherited_constructor_unannotated": (
        {
            "case.py": '''class Base:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

class Holder(Base):
    pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "late_safe_attribute_write": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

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
    "walrus_holder_receiver": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    if (holder := Holder(e)):
        notes, = holder.tuple
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "walrus_alias_holder_receiver": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    h = Holder(e)
    if (holder := h):
        notes, = holder.tuple
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "helper_parameter_holder": (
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
    mutate(Holder(e), raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
    "attribute_augmented_assignment": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.notes = e.__notes__

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    holder.notes += [raw]
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "[raw]",
        ("collection:List",),
    ),
    "inherited_method_return": (
        {
            "case.py": '''class Base:
    def get(self, e):
        return (e.__notes__,)

class Helper(Base):
    pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    helper = Helper()
    notes, = helper.get(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "helper.get(e)",
        ("call-method:helper.get",),
    ),
    "super_method_return": (
        {
            "case.py": '''class Base:
    def get(self, e):
        return (e.__notes__,)

class Helper(Base):
    def get(self, e):
        return super().get(e)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    helper = Helper()
    notes, = helper.get(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "helper.get(e)",
        ("call-method:helper.get",),
    ),
    "starred_constructor_argument": (
        {
            "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(*(e.__notes__,))
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    ),
}


def twelfth_fixture_names() -> frozenset[str]:
    return frozenset(TWELFTH_CASES)
