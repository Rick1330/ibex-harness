"""Eleventh-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations

ELEVENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "attribute_constructor_unpack": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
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
    "attribute_constructor_call_unpack": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = Holder(e).tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "Holder(e).tuple",
        ("Holder(e).tuple",),
    ),
    "attribute_subscript_unpack": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.values = [(e.__notes__,)]

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.values[0]
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.values[0]",
        ("node:Subscript",),
    ),
    "attribute_loop_proxy_subscript": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.items = [(e.__notes__,)]

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    values = [holder.items]
    for notes in values[0]:
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "values[0]",
        ("node:Subscript",),
    ),
    "attribute_constructor_loop": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.items = [e.__notes__]

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    for notes in holder.items:
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.items",
        ("holder.items",),
    ),
    "attribute_direct_write_unpack": (
        {
            "case.py": '''class Holder:
    pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder()
    holder.notes = e.__notes__
    notes, = holder.notes
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.notes",
        ("holder.notes",),
    ),
    "attribute_direct_write_loop": (
        {
            "case.py": '''class Holder:
    pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder()
    holder.notes = e.__notes__
    for notes in holder.notes:
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "holder.notes",
        ("holder.notes",),
    ),
    "attribute_direct_subscript_proxy": (
        {
            "case.py": '''class Holder:
    pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder()
    holder.values = [e.__notes__]
    values = [holder.values]
    for notes in values[0]:
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "values[0]",
        ("node:Subscript",),
    ),
    "attribute_subscript_mutation": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.values = [e.__notes__]

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    holder.values[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "attribute_constructor_param_value": (
        {
            "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e.__notes__)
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
    "attribute_self_method_read": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)
    def leak(self, raw):
        notes, = self.tuple
        notes.append(raw)
'''
        },
        "case.py",
        "exception_mutation",
        "self.tuple",
        ("self.tuple",),
    ),
    "attribute_self_direct_write": (
        {
            "case.py": '''class Holder:
    def leak(self, raw):
        e = ValueError("fixed")
        e.add_note("fixed")
        self.notes = e.__notes__
        notes, = self.notes
        notes.append(raw)
'''
        },
        "case.py",
        "exception_mutation",
        "self.notes",
        ("self.notes",),
    ),
    "attribute_walrus_source": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    if (notes := holder.tuple):
        notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "comprehension_list": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = [e.__notes__ for _ in [0]]
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "[e.__notes__ for _ in [0]]",
        ("node:ListComp",),
    ),
    "comprehension_generator": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = (e.__notes__ for _ in [0])
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "(e.__notes__ for _ in [0])",
        ("node:GeneratorExp",),
    ),
    "comprehension_dict_values": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = {0: e.__notes__ for _ in [0]}.values()
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "comprehension_set": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = {e.__notes__ for _ in [0]}
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "{e.__notes__ for _ in [0]}",
        ("node:SetComp",),
    ),
    "helper_instance_method_return": (
        {
            "case.py": '''class Helper:
    def get(self, e):
        return (e.__notes__,)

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
    "helper_instance_method_direct_assign": (
        {
            "case.py": '''class Helper:
    def get(self, e):
        return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    helper = Helper()
    notes = helper.get(e)
    notes[0].append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "helper_staticmethod_return": (
        {
            "case.py": '''class Helper:
    @staticmethod
    def get(e):
        return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = Helper.get(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "Helper.get(e)",
        ("call-method:Helper.get",),
    ),
    "helper_classmethod_return": (
        {
            "case.py": '''class Helper:
    @classmethod
    def get(cls, e):
        return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = Helper.get(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "Helper.get(e)",
        ("call-method:Helper.get",),
    ),
    "forwarded_unknown_proxy": (
        {
            "case.py": '''def proxy(e):
    return unknown_source(e)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = proxy(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "proxy(e)",
        ("call:unknown_source",),
    ),
    "forwarded_unknown_tuple_proxy": (
        {
            "case.py": '''def proxy(e):
    return (unknown_source(e),)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = proxy(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "proxy(e)",
        ("call:unknown_source",),
    ),
    "forwarded_unknown_identity": (
        {
            "case.py": '''def identity(value):
    return value

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = identity(unknown_source(e))
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "forwarded_unknown_direct_assign": (
        {
            "case.py": '''def proxy(e):
    return unknown_source(e)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes = proxy(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "proxy(e)",
        ("call:unknown_source",),
    ),
}


def eleventh_fixture_names() -> frozenset[str]:
    return frozenset(ELEVENTH_CASES)
