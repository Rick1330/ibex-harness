"""Seventeenth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations


def _tuple_alias_source(count: int) -> str:
    lines = ["def leak():"]
    lines.extend(f'    a{index} = "fixed"' for index in range(count))
    names = ", ".join(f"a{index}" for index in range(count))
    lines.append(f"    print(({names}))")
    return "\n".join(lines) + "\n"


def _long_alias_chain_source(depth: int) -> str:
    lines = [
        "def target(x, *rest):",
        "    return x",
        "",
        "def leak(raw):",
        '    a0 = ("fixed",)',
    ]
    lines.extend(
        f"    a{index} = a{index - 1}" for index in range(1, depth)
    )
    lines.append(f"    target(*a{depth - 1})")
    return "\n".join(lines) + "\n"


def _exponential_spread_source(depth: int) -> str:
    lines = [
        "def target(x, *rest):",
        "    return x",
        "",
        "def leak(raw):",
        "    a0 = (1,)",
    ]
    lines.extend(
        f"    a{index} = (*a{index - 1}, *a{index - 1})"
        for index in range(1, depth + 1)
    )
    lines.append(f"    target(*a{depth})")
    return "\n".join(lines) + "\n"


def _try_handler_fallthrough_source() -> str:
    return '''def make():
    try:
        pass
    except ValueError:
        pass
    else:
        return ValueError("fixed")

def leak():
    raise make()
'''


def _nested_factory_cycle_source() -> str:
    return '''def make():
    result = result
    return result

def leak():
    raise make()
'''


SEVENTEENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "getattr_three_arg_note_append": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    getattr(e, "__notes__", []).append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "getattr_three_arg_unbound_append": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    list.append(getattr(e, "__notes__", []), raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "class_comprehension_first_iterable_uses_class_scope": (
        {
            "case.py": '''LABEL = "fixed"
class C:
    LABEL = str(1)
    ERRORS = [x for x in (ValueError(LABEL),)]
'''
        },
        "case.py",
        "exception_call",
        "LABEL",
        ("call:str",),
    ),
    "comprehension_later_iterable_checked": (
        {
            "case.py": '''def leak(raw):
    label = "fixed"
    return [
        label
        for label in ("a",)
        for other in (ValueError(label), ValueError(raw))
    ]
'''
        },
        "case.py",
        "exception_call",
        "raw",
        ("raw",),
    ),
    "forward_unpack_genuine_unresolved_marker": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def consume(box, raw):
    print(box)
    notes, = box.tuple
    notes.append(raw)

def leak(raw, args):
    e = ValueError("fixed")
    e.add_note("fixed")
    consume(*args)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "box",
        ("container_escape",),
    ),
    "inherited_field_declaring_module_base_helper": (
        {
            "base.py": '''def make(e):
    return (e.__notes__,)
WRAP = make
class Base:
    def __init__(self, e):
        self.tuple = WRAP(e)
''',
            "case.py": '''import base
def make(e):
    return ([],)
WRAP = make
class Holder(base.Base):
    pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder(e)
    notes, = holder.tuple
    notes.append(raw)
    raise e
''',
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "dataclass_supplied_field_before_default": (
        {
            "case.py": '''from dataclasses import dataclass
@dataclass
class Holder:
    tuple: tuple = ()

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Holder((e.__notes__,))
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "dataclass_unresolved_constructor_binding": (
        {
            "case.py": '''from dataclasses import dataclass
@dataclass
class Holder:
    tuple: tuple = ([],)

def leak(raw, args):
    holder = Holder(*args)
    notes, = holder.tuple
    notes.append(raw)
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "merged_receiver_unknown_preserved": (
        {
            "case.py": '''class Known:
    def __init__(self):
        self.tuple = ([],)
class Unknown:
    pass

def leak(raw, flag):
    e = ValueError("fixed")
    e.add_note("fixed")
    if flag:
        holder = Known()
    else:
        holder = Unknown()
    notes, = holder.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "deep_base_chain_inherits_constructor": (
        {
            "case.py": '''class A:
    def __init__(self, e):
        self.tuple = (e.__notes__,)
class B(A):
    pass
class C(B):
    pass

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    c = C(e)
    notes, = c.tuple
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "rebound_self_uses_new_binding": (
        {
            "case.py": '''class Holder:
    def __init__(self, e):
        self.tuple = (e.__notes__,)
class Safe:
    def __init__(self):
        self.tuple = ([],)
    def leak(self, raw):
        e = ValueError("fixed")
        e.add_note("fixed")
        self = Holder(e)
        notes, = self.tuple
        notes.append(raw)
        raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "alias_augmented_assignment_retained": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    local = e.__dict__
    local += raw
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "alias_subscript_write_retained": (
        {
            "case.py": '''def leak(raw):
    e = ValueError("fixed")
    local = e.__dict__
    local["x"] = raw
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "helper_named_vars_returning_notes_still_checked": (
        {
            "case.py": '''def vars(e):
    return (e.__notes__,)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    notes, = vars(e)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "try_else_handler_fallthrough_rejected": (
        {"case.py": _try_handler_fallthrough_source()},
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
    "nested_factory_cycle_rejected": (
        {"case.py": _nested_factory_cycle_source()},
        "case.py",
        "raise_unknown_call",
        "make()",
        ("raise_call:make",),
    ),
}


def seventeenth_fixture_names() -> frozenset[str]:
    return frozenset(SEVENTEENTH_CASES)
