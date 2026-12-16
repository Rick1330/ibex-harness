"""Seventeenth-pass clean control fixture data for the S14 guard tests."""

from __future__ import annotations

from .edge_fixtures_seventeenth import (
    _exponential_spread_source,
    _tuple_alias_source,
)

SEVENTEENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    "try_else_checked_exception": {
        "case.py": '''def make():
    try:
        pass
    except ValueError:
        raise
    else:
        return ValueError("fixed")

def leak():
    raise make()
'''
    },
    "nested_factories_same_local_inner_first": {
        "case.py": '''def inner():
    result = ValueError("fixed")
    return result

def outer():
    result = inner()
    return result

def leak():
    raise outer()
'''
    },
    "nested_factories_same_local_outer_first": {
        "case.py": '''def outer():
    result = inner()
    return result

def inner():
    result = ValueError("fixed")
    return result

def leak():
    raise outer()
'''
    },
    "helper_named_vars_returning_dict": {
        "case.py": '''def vars(e):
    return {}

def safe(raw):
    e = ValueError("fixed")
    d = vars(e)
    d["x"] = raw
    print(d)
    raise e
'''
    },
    "module_alias_vars_returning_dict": {
        "case.py": '''def make_dict(e):
    return {}
vars = make_dict

def safe(raw):
    e = ValueError("fixed")
    d = vars(e)
    d["x"] = raw
    print(d)
    raise e
'''
    },
    "tuple_48_distinct_fixed_aliases": {
        "case.py": _tuple_alias_source(48)
    },
    "comprehension_first_iterable_enclosing_scope": {
        "case.py": '''def safe():
    label = "fixed"
    return [label for label in (ValueError(label),)]
'''
    },
    "class_comprehension_body_uses_module_namespace": {
        "case.py": '''LABEL = "fixed"
class C:
    LABEL = str(1)
    ERRORS = [ValueError(LABEL) for _ in (0,)]
'''
    },
    "forward_unpack_converged_receiver": {
        "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def consume(box, raw):
    print(box)
    notes, = box.tuple
    notes.append(raw)

def forward(box, raw):
    consume(*(box, raw))

def safe(raw):
    forward(Holder([]), raw)
'''
    },
    "inherited_field_declaring_module_safe_helper": {
        "base.py": '''def make(e):
    return ([],)
WRAP = make
class Base:
    def __init__(self, e):
        self.tuple = WRAP(e)
''',
        "case.py": '''import base
def make(e):
    return (e.__notes__,)
WRAP = make
class Holder(base.Base):
    pass

def safe(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.tuple
    notes.append(raw)
    return notes
''',
    },
    "exponential_spread_budget": {
        "case.py": _exponential_spread_source(25)
    },
    "default_parameter_shadow_uses_module_constant": {
        "case.py": '''LABEL = "fixed"
class Holder:
    def __init__(self, LABEL=LABEL):
        self.tuple = (LABEL,)

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
    raise ValueError(LABEL)
'''
    },
    "dataclass_default_when_omitted": {
        "case.py": '''from dataclasses import dataclass
@dataclass
class Holder:
    tuple: tuple = ([],)

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
'''
    },
    "dataclass_explicit_safe_value": {
        "case.py": '''from dataclasses import dataclass
@dataclass
class Holder:
    tuple: tuple = ()

def safe(raw):
    holder = Holder(([],))
    notes, = holder.tuple
    notes.append(raw)
'''
    },
    "merged_receivers_both_known_safe": {
        "case.py": '''class A:
    def __init__(self):
        self.tuple = ([],)
class B:
    def __init__(self):
        self.tuple = ([],)

def safe(raw, flag):
    if flag:
        holder = A()
    else:
        holder = B()
    notes, = holder.tuple
    notes.append(raw)
'''
    },
    "deep_base_chain_safe_constructor": {
        "case.py": '''class A:
    def __init__(self):
        self.tuple = ([],)
class B(A):
    pass
class C(B):
    pass

def safe(raw):
    c = C()
    notes, = c.tuple
    notes.append(raw)
'''
    },
    "staticmethod_self_parameter_not_implicit": {
        "case.py": '''class Safe:
    def __init__(self, e):
        self.tuple = (e.__notes__,)
    @staticmethod
    def leak(self, raw):
        notes, = self.tuple
        notes.append(raw)
        return notes
'''
    },
    "nested_function_self_parameter_not_implicit": {
        "case.py": '''class Safe:
    def __init__(self, e):
        self.tuple = (e.__notes__,)
    def outer(self, raw):
        def inner(self):
            notes, = self.tuple
            notes.append(raw)
            return notes
        return inner
'''
    },
}


def seventeenth_clean_fixture_names() -> frozenset[str]:
    return frozenset(SEVENTEENTH_CLEAN_CASES)
