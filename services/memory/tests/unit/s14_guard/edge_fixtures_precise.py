"""Precise edge fixture data for the S14 guard tests."""

from __future__ import annotations

_CONDITIONAL_PATCH_CASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

class F(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch(flag):
    setattr(E if flag else F, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_CONDITIONAL_ATTR_PATCH_CASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

class F(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch(flag):
    (E if flag else F).__init__ = Exception.__init__

def leak(raw):
    raise E(raw)
'''

_LOCAL_CONDITIONAL_ALIAS_PATCH_CASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

class F(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch(flag):
    Alias = E if flag else F
    setattr(Alias, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_CONDITIONAL_SETTER_ALIAS_CASE = '''S = setattr if True else delattr

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

S(E, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_WRITE_MODULES = {
    "module_a.py": '''TEXT = "fixed"
def leak_a():
    raise ValueError(TEXT)
''',
    "module_b.py": '''TEXT = "fixed"
def leak_b():
    raise ValueError(TEXT)
''',
}

_PARTIAL_PATCH_CASE = '''from functools import partial

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

partial(setattr, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_PARTIAL_ALIAS_PATCH_CASE = '''import functools as ft

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

ft.partial(setattr, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_UNPACK_ALIAS_PATCH_CASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    Alias, = (E,)
    setattr(Alias, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_LOCAL_DOT_MODULE_CASE = '''def make(raw):
    from . import errors
    return errors.LocalError(raw)
'''

_LOCAL_DOT_MODULE_RAISE_CASE = '''def leak(raw):
    from . import errors
    raise errors.LocalError(raw)
'''

_LOCAL_DOT_MODULE_INVALID_CASE = '''def leak(raw):
    from ... import errors
    return errors.LocalError(raw)
'''

PRECISE_CASES: dict[
    str, tuple[dict[str, str], str, str, str, tuple[str, ...], str | None]
] = {
    "conditional_setter_target": (
        {"case.py": _CONDITIONAL_PATCH_CASE},
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "conditional_attribute_target": (
        {"case.py": _CONDITIONAL_ATTR_PATCH_CASE},
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "local_conditional_alias_target": (
        {"case.py": _LOCAL_CONDITIONAL_ALIAS_PATCH_CASE},
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "conditional_setter_alias": (
        {"case.py": _CONDITIONAL_SETTER_ALIAS_CASE},
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "module_conditional_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_a
import module_b
target = module_b if True else module_a
target.TEXT = "raw"
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "module_global_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_b
target = module_b
def g(raw):
    global target
    target.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "class_body_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_b
class C:
    target = module_b
    target.TEXT = "raw"
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "lambda_closure_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_b
def second(raw):
    t = module_b
    (lambda: setattr(t, "TEXT", raw))()
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "parameter_shadow_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_a as target
import module_b
def second(raw, target):
    target.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "nested_function_closure": (
        {
            "case.py": '''msg = "fixed"
def factory(raw):
    msg = raw
    def inner():
        raise ValueError(msg)
    return inner
''',
        },
        "case.py",
        "exception_call",
        "msg",
        ("raw",),
        None,
    ),
    "local_class_method_closure": (
        {
            "case.py": '''msg = "fixed"
def factory(raw):
    msg = raw
    class C:
        def m(self):
            raise ValueError(msg)
    return C
''',
        },
        "case.py",
        "exception_call",
        "msg",
        ("raw",),
        None,
    ),
    "class_body_default_shadow": (
        {
            "case.py": '''import os
raw = "fixed"
class E(Exception):
    raw = os.environ.get("S14_MARKER", "")
    def __init__(self, message=raw):
        super().__init__(message)
def leak():
    raise E()
''',
        },
        "case.py",
        "class_message_default",
        "raw",
        ("call-method:os.environ.get",),
        None,
    ),
    "partial_setter_patch": (
        {"case.py": _PARTIAL_PATCH_CASE},
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "partial_alias_setter_patch": (
        {"case.py": _PARTIAL_ALIAS_PATCH_CASE},
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "tuple_unpack_alias_patch": (
        {"case.py": _UNPACK_ALIAS_PATCH_CASE},
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "local_dot_module_import": (
        {
            "__init__.py": "",
            "errors.py": '''class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)
''',
            "case.py": _LOCAL_DOT_MODULE_CASE,
        },
        "case.py",
        "exception_call",
        "raw",
        ("raw",),
        "app",
    ),
    "local_dot_module_import_raise": (
        {
            "__init__.py": "",
            "errors.py": '''class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)
''',
            "case.py": _LOCAL_DOT_MODULE_RAISE_CASE,
        },
        "case.py",
        "exception_call",
        "raw",
        ("raw",),
        "app",
    ),
    "local_dot_module_invalid_level": (
        {
            "__init__.py": "",
            "errors.py": '''class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)
''',
            "case.py": _LOCAL_DOT_MODULE_INVALID_CASE,
        },
        "case.py",
        "exception_call",
        "raw",
        ("raw",),
        "app",
    ),
    "outer_parameter_closure_direct": (
        {
            "case.py": '''raw = "safe"

def factory(raw):
    def inner():
        raise ValueError(raw)
    return inner
''',
        },
        "case.py",
        "exception_call",
        "raw",
        ("raw",),
        None,
    ),
    "outer_parameter_closure_via_msg": (
        {
            "case.py": '''raw = "safe"

def factory(raw):
    msg = raw
    def inner():
        raise ValueError(msg)
    return inner
''',
        },
        "case.py",
        "exception_call",
        "msg",
        ("raw",),
        None,
    ),
    "outer_parameter_method_closure": (
        {
            "case.py": '''raw = "safe"

def factory(raw):
    class C:
        def m(self):
            raise ValueError(raw)
    return C
''',
        },
        "case.py",
        "exception_call",
        "raw",
        ("raw",),
        None,
    ),
    "imported_setter_direct_module": (
        {
            "setters.py": "S = setattr\n",
            "case.py": '''from setters import S

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    S(E, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "imported_setter_module_alias_call": (
        {
            "setters.py": "from builtins import setattr as S\n",
            "case.py": '''import setters

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    setters.S(E, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "imported_setter_module_attr": (
        {
            "setters.py": "import builtins\nS = builtins.setattr\n",
            "case.py": '''from setters import S

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    S(E, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "partial_imported_setter": (
        {
            "setters.py": "from builtins import setattr as S\n",
            "case.py": '''from functools import partial
from setters import S

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

partial(S, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "global_len_shadow": (
        {
            "case.py": '''def setup(raw):
    global len
    len = lambda value: raw

def leak(raw):
    raise ValueError(f"count {len(raw)}")
''',
        },
        "case.py",
        "exception_call",
        "f'count {len(raw)}'",
        ("call-shadowed:len",),
        None,
    ),
    "global_type_shadow": (
        {
            "case.py": '''def setup(raw):
    global type
    type = lambda value: raw

def leak(raw):
    raise ValueError(f"{type(raw).__name__}")
''',
        },
        "case.py",
        "exception_call",
        "f'{type(raw).__name__}'",
        ("type(raw).__name__",),
        None,
    ),
    "global_tuple_shadow": (
        {
            "case.py": '''def setup(raw):
    global tuple
    tuple = lambda value: raw

def leak(raw):
    raise ValueError(tuple(("fixed",)))
''',
        },
        "case.py",
        "exception_call",
        "tuple(('fixed',))",
        ("call-shadowed:tuple",),
        None,
    ),
    "globals_len_shadow": (
        {
            "case.py": '''def setup(raw):
    globals()["len"] = lambda value: raw

def leak(raw):
    raise ValueError(f"count {len(raw)}")
''',
        },
        "case.py",
        "exception_call",
        "f'count {len(raw)}'",
        ("call-shadowed:len",),
        None,
    ),
    "exec_len_shadow": (
        {
            "case.py": '''def setup(raw):
    exec("len = lambda value: raw", globals())

def leak(raw):
    raise ValueError(f"count {len(raw)}")
''',
        },
        "case.py",
        "exception_call",
        "f'count {len(raw)}'",
        ("call-shadowed:len",),
        None,
    ),
    "global_target_assign": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_b
def setup():
    global target
    target = module_b
def g(raw):
    target.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "global_target_module_level": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_b
def setup():
    global target
    target = module_b
target.TEXT = "raw"
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "globals_target_assign": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_b
def setup():
    globals()["target"] = module_b
def g(raw):
    target.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "exec_target_assign": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_b
def setup():
    exec("target = module_b", globals())
def g(raw):
    target.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "imported_partial_from_import": (
        {
            "helper.py": "from functools import partial as P\n",
            "case.py": '''from helper import P

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

P(setattr, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "imported_partial_value_assign": (
        {
            "helper.py": "import functools\nP = functools.partial\n",
            "case.py": '''from helper import P

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

P(setattr, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "imported_partial_module_attr": (
        {
            "helper.py": "from functools import partial as P\n",
            "case.py": '''import helper

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

helper.P(setattr, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "imported_partial_chain": (
        {
            "helper.py": "from functools import partial as P\n",
            "case.py": '''from helper import P
Q = P

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

Q(setattr, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "imported_partial_conditional": (
        {
            "helper.py": "from functools import partial as P\n",
            "case.py": '''from helper import P

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

(P if True else None)(setattr, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "imported_partial_local_binding": (
        {
            "helper.py": "from functools import partial as P\n",
            "case.py": '''from helper import P

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    f = P(setattr, E, "__init__")
    f(Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "unresolved_partial_patch": (
        {
            "case.py": '''from unknown import P

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

P(setattr, E, "__init__")(Exception.__init__)

def leak(raw):
    raise E(raw)
''',
        },
        "case.py",
        "exception_contract",
        "E(raw)",
        ("unresolved_contract:E",),
        None,
    ),
    "branch_tuple_subscript_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_a
import module_b
def second(raw, flag):
    t = (module_a, module_b)[flag]
    t.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "branch_tuple_reverse_subscript_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_a
import module_b
def second(raw, flag):
    t = (module_b, module_a)[flag]
    t.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "branch_list_subscript_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_a
import module_b
def second(raw, flag):
    t = [module_a, module_b][flag]
    t.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "branch_dict_subscript_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_a
import module_b
def second(raw, flag):
    t = {True: module_b, False: module_a}[flag]
    t.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
    "unbounded_subscript_alias_write": (
        {
            **_WRITE_MODULES,
            "writer.py": '''import module_a
import module_b
def second(raw, flag, containers):
    t = containers[flag]
    t.TEXT = raw
''',
        },
        "module_b.py",
        "exception_call",
        "TEXT",
        ("TEXT",),
        None,
    ),
}


def precise_fixture_names() -> frozenset[str]:
    return frozenset(PRECISE_CASES)
