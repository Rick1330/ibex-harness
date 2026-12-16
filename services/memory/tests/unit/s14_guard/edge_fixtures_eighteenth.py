"""Eighteenth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations


def _nested_tuple_source(depth: int) -> str:
    lines = [
        "def target(value, *rest):",
        "    return value",
        "",
        "def leak(raw):",
        "    a0 = (1,)",
    ]
    lines.extend(
        f"    a{index} = (*a{index - 1},)"
        for index in range(1, depth + 1)
    )
    lines.append(f"    return target(*a{depth})")
    return "\n".join(lines) + "\n"


def _nested_dict_source(depth: int) -> str:
    lines = [
        "def target(value, **rest):",
        "    return value",
        "",
        "def leak(raw):",
        '    d0 = {"value": 1}',
    ]
    lines.extend(
        f"    d{index} = {{**d{index - 1}}}"
        for index in range(1, depth + 1)
    )
    lines.append(f"    return target(**d{depth})")
    return "\n".join(lines) + "\n"


EIGHTEENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    "builtin_getattr_three_arg_still_flags": (
        {
            "case.py": '''import builtins
def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    getattr(builtins, "setattr", print)(*(e, "args", (raw,)))
    return e
'''
        },
        "case.py",
        "exception_mutation",
        None,
        ("setattr:starred",),
    ),
    "two_constructor_calls_second_binding_checked": (
        {
            "case.py": '''class Holder:
    def __init__(self, value):
        self.tuple = (value,)

def leak(raw, flag):
    e = ValueError("fixed")
    e.add_note("fixed")
    if flag:
        holder = Holder(1)
    else:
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
    "dictionary_key_sensitive_method": (
        {
            "case.py": '''def leak(mutate):
    e = ValueError("fixed")
    e.add_note("fixed")
    mutate({e.__notes__.append: "fixed"})
    return e
'''
        },
        "case.py",
        "exception_mutation",
        "{e.__notes__.append: 'fixed'}",
        ("container_escape",),
    ),
    "dictionary_value_sensitive_method": (
        {
            "case.py": '''def leak(mutate):
    e = ValueError("fixed")
    e.add_note("fixed")
    mutate({"fixed": e.__notes__.append})
    return e
'''
        },
        "case.py",
        "exception_mutation",
        "{'fixed': e.__notes__.append}",
        ("container_escape",),
    ),
    "opts_aug_update_incomplete_mapping": (
        {
            "case.py": '''class A:
    def __init__(self):
        self.tuple = ([],)
class B:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def inspect(box, raw):
    notes, = box.tuple
    notes.append(raw)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    opts = {"box": A()}
    opts |= {"box": B(e)}
    inspect(**opts)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "forward_unpack_caller_alias": (
        {
            "case.py": '''def identity(value):
    return value

def forward(pack):
    box = []
    return identity(*pack)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    box = e.__notes__
    pack = (box,)
    notes, = forward(pack)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "forward_dict_caller_alias": (
        {
            "case.py": '''def identity(value):
    return value

def forward(pack):
    box = []
    return identity(**pack)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    box = e.__notes__
    pack = {"value": box}
    notes = forward(pack)
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "positional_only_keyword_does_not_override": (
        {
            "case.py": '''class Safe:
    def __init__(self):
        self.tuple = ([],)
class Unsafe:
    def __init__(self, e):
        self.tuple = (e.__notes__,)

def inspect(box, /, raw, **options):
    notes, = box.tuple
    notes.append(raw)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    inspect(Unsafe(e), raw, box=Safe())
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "unresolved_spread_scalar_still_flagged": (
        {
            "case.py": '''def show(text):
    text.upper()
    print(text)

def leak(args):
    show(*args)
'''
        },
        "case.py",
        "exception_mutation",
        "text",
        ("container_escape",),
    ),
    "derived_super_init_maps_items": (
        {
            "case.py": '''class Base:
    def __init__(self, items):
        self.items = items

class Derived(Base):
    def __init__(self, debug, items):
        super().__init__(items)

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = Derived(False, (e.__notes__,))
    notes, = holder.items
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "dataclass_chain_sensitive_c": (
        {
            "case.py": '''from dataclasses import dataclass
@dataclass
class A:
    a: int
@dataclass
class B(A):
    b: int
@dataclass
class C(B):
    c: tuple

def leak(raw):
    e = ValueError("fixed")
    e.add_note("fixed")
    holder = C(0, 0, (e.__notes__,))
    notes, = holder.c
    notes.append(raw)
    raise e
'''
        },
        "case.py",
        "exception_mutation",
        "raw",
        ("raw",),
    ),
    "dataclass_kw_only_layout_fails_closed": (
        {
            "case.py": '''from dataclasses import dataclass
@dataclass(kw_only=True)
class Box:
    items: list

def leak(label):
    box = Box(items=[])
    box.items.append(label)
'''
        },
        "case.py",
        "exception_mutation",
        "label",
        ("label",),
    ),
}


def eighteenth_fixture_names() -> frozenset[str]:
    return frozenset(EIGHTEENTH_CASES)
