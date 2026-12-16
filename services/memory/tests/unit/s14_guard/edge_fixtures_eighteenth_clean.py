"""Eighteenth-pass clean control fixture data for the S14 guard tests."""

from __future__ import annotations

EIGHTEENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "local_getattr_shadow_returns_print": {
        "case.py": '''import builtins

def getattr(obj, name, default=None):
    return print

def safe(raw):
    e = ValueError("fixed")
    getattr(builtins, "setattr", print)(*(e, "args", (raw,)))
    return e
'''
    },
    "local_vars_class_is_not_builtin_getter": {
        "case.py": '''class vars(list):
    pass

def safe(label):
    e = ValueError("fixed")
    vars().append(label)
    raise e
'''
    },
    "single_constructor_call_safe": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def safe(raw):
    holder = Holder(([],))
    notes, = holder.tuple
    notes.append(raw)
'''
    },
    "opts_without_update_resolves": {
        "case.py": '''class A:
    def __init__(self):
        self.tuple = ([],)

def inspect(box, raw):
    notes, = box.tuple
    notes.append(raw)

def safe(raw):
    opts = {"box": A()}
    inspect(**opts)
'''
    },
    "forward_unpack_clean_caller_scope": {
        "case.py": '''class Safe:
    def __init__(self):
        self.tuple = ([],)
class Holder:
    def __init__(self, exception):
        self.tuple = (exception.__notes__,)

def identity(value):
    return value

def forward(pack, e):
    box = Holder(e)
    return identity(*pack)

def safe(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    box = Safe()
    pack = (box,)
    holder, = forward(pack, e)
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
    },
    "forward_dict_clean_caller_scope": {
        "case.py": '''class Safe:
    def __init__(self):
        self.tuple = ([],)
class Holder:
    def __init__(self, exception):
        self.tuple = (exception.__notes__,)

def identity(value):
    return value

def forward(pack, e):
    box = Holder(e)
    return identity(**pack)

def safe(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    box = Safe()
    pack = {"value": box}
    holder = forward(pack, e)
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
    },
    "positional_only_ignores_keyword_duplicate": {
        "case.py": '''class Safe:
    def __init__(self):
        self.tuple = ([],)
class Other:
    def __init__(self):
        self.tuple = (1,)

def inspect(box, /, raw, **options):
    notes, = box.tuple
    notes.append(raw)

def safe(raw):
    inspect(Safe(), raw, box=Other())
'''
    },
    "scalar_spread_receiver_resolved": {
        "case.py": '''def show(text):
    text.upper()
    print(text)

def safe():
    show(*("fixed",))
'''
    },
    "nested_tuple_expansion_short": {
        "case.py": '''def target(value, *rest):
    return value

def leak(raw):
    a0 = (1,)
    a1 = (*a0,)
    a2 = (*a1,)
    a3 = (*a2,)
    return target(*a3)
'''
    },
    "nested_dict_expansion_short": {
        "case.py": '''def target(value, **rest):
    return value

def leak(raw):
    d0 = {"value": 1}
    d1 = {**d0}
    d2 = {**d1}
    return target(**d2)
'''
    },
    "dataclass_chain_constructor_order": {
        "case.py": '''from dataclasses import dataclass
@dataclass
class A:
    a: int
@dataclass
class B(A):
    b: int
@dataclass
class C(B):
    c: list

def safe(label):
    holder = C(0, 0, [])
    holder.c.append(label)
'''
    },
    "dataclass_override_preserves_position": {
        "case.py": '''from dataclasses import dataclass
@dataclass
class A:
    a: int
@dataclass
class B(A):
    a: int
    b: int

def safe(label):
    holder = B(1, [])
    holder.b.append(label)
'''
    },
    "classvar_excluded_from_constructor_positions": {
        "case.py": '''from dataclasses import dataclass
from typing import ClassVar
@dataclass
class Box:
    tag: ClassVar[str] = "fixed"
    items: list = None

def safe(label):
    box = Box([])
    box.items.append(label)
'''
    },
    "field_init_false_excluded_from_positions": {
        "case.py": '''from dataclasses import dataclass, field
@dataclass
class Box:
    tag: str = field(init=False, default="fixed")
    items: list = None

def safe(label):
    box = Box([])
    box.items.append(label)
'''
    },
}


def eighteenth_clean_fixture_names() -> frozenset[str]:
    return frozenset(EIGHTEENTH_CLEAN_CASES)
