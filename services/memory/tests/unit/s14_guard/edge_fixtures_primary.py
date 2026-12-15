"""Primary edge fixture data for the S14 guard tests."""

from __future__ import annotations

_VARIADIC_PARAMETER_CASE = '''class E(Exception):
    def __init__(self, *message, payload=None):
        super().__init__(message)

def leak(RAW):
    raise E(RAW)
'''

_PARTIAL_MULTI_CASE = '''from functools import partial

def leak(raw, flag):
    e = ValueError("fixed")
    if flag:
        put = partial(setattr, e, "other")
    else:
        put = partial(setattr, e, "args")
    put((raw,))
    raise e
'''

_LAMBDA_SCOPE_CASE = '''def leak(raw):
    msg = "fixed"
    return (lambda msg: ValueError(msg))(raw)
'''

_CLASS_BODY_SCOPE_CASE = '''def leak(raw):
    msg = "fixed"
    class C:
        msg = raw
        exc = ValueError(msg)
    return C.exc
'''

_FOR_ATTRIBUTE_STORE_CASE = '''def leak(raw):
    e = ValueError("fixed")
    for e.args in [(raw,)]:
        pass
    return e
'''

_ASYNC_FOR_ATTRIBUTE_STORE_CASE = '''async def leak(raw, items):
    e = ValueError("fixed")
    async for e.args in items:
        pass
    return e
'''

_WITH_ATTRIBUTE_STORE_CASE = '''def leak(cm):
    e = ValueError("fixed")
    with cm as e.args:
        pass
    return e
'''

_ASYNC_WITH_ATTRIBUTE_STORE_CASE = '''async def leak(cm):
    e = ValueError("fixed")
    async with cm as e.args:
        pass
    return e
'''

_COMPREHENSION_ATTRIBUTE_STORE_CASE = '''def leak(raw):
    e = ValueError("fixed")
    xs = [e.args for e.args in [raw]]
    return e, xs
'''

_DIRECT_IMPORT_PATCH_FILES = {
    "errors.py": '''class LocalError(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def leak(raw):
    raise LocalError(raw)
''',
    "patch.py": '''from errors import LocalError

def patch():
    LocalError.__init__ = Exception.__init__
''',
}

_QUALIFIED_PATCH_FILES = {
    "pkg/__init__.py": "",
    "pkg/errors.py": '''class LocalError(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def leak(raw):
    raise LocalError(raw)
''',
    "patch.py": '''import pkg.errors

def patch():
    pkg.errors.LocalError.__init__ = Exception.__init__
''',
}

_IMPORTED_ALIAS_PATCH_FILES = {
    "errors.py": '''class LocalError(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def leak(raw):
    raise LocalError(raw)
''',
    "patch.py": '''from errors import LocalError

Alias = LocalError

def patch():
    setattr(Alias, "__init__", Exception.__init__)
''',
}

_QUALIFIED_ALIAS_PATCH_FILES = {
    "pkg/__init__.py": "",
    "pkg/errors.py": '''class LocalError(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def leak(raw):
    raise LocalError(raw)
''',
    "patch.py": '''import pkg.errors

Alias = pkg.errors.LocalError

def patch():
    setattr(Alias, "__init__", Exception.__init__)
''',
}

_ALIAS_PATCH_CASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

Alias = E
setattr(Alias, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_ALIAS_ATTRIBUTE_PATCH_CASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

Alias = E
Alias.__init__ = Exception.__init__

def leak(raw):
    raise E(raw)
'''

_ALIAS_CHAIN_PATCH_CASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

Alias = E
Alias2 = Alias
setattr(Alias2, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_SETTER_ALIAS_CASE = '''S = setattr

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

S(E, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_LOCAL_SETTER_ALIAS_CASE = '''class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    S = setattr
    S(E, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_BUILTINS_SETTER_CASE = '''import builtins

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    builtins.setattr(E, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_OPERATOR_SETTER_CASE = '''import operator

class E(Exception):
    def __init__(self, payload):
        super().__init__("fixed")

def patch():
    operator.setattr(E, "__init__", Exception.__init__)

def leak(raw):
    raise E(raw)
'''

_DEFAULT_POSITIONAL_CASE = '''import os
DEFAULT = os.environ.get("S14_MARKER", "")

class E(Exception):
    def __init__(self, message=DEFAULT):
        super().__init__(message)

def leak():
    raise E()
'''

_DEFAULT_KEYWORD_ONLY_CASE = '''import os
DEFAULT = os.environ.get("S14_MARKER", "")

class E(Exception):
    def __init__(self, *, message=DEFAULT):
        super().__init__(message)

def leak():
    raise E()
'''

_DIAMOND_CASE = '''class A(Exception):
    def __init__(self, message):
        super().__init__("fixed")

class B(A):
    pass

class C(A):
    def __init__(self, message):
        super().__init__(message)

class D(B, C):
    pass

def leak(raw):
    raise D(raw)
'''

_HTTP_CLIENT_EXCEPTION_CASE = '''from http.client import HTTPException

def leak(raw):
    raise HTTPException(raw)
'''

_TYPE_STAR_CASE = '''def leak(args):
    raise ValueError(f"{type(*args).__name__}")
'''

_IMPORTED_CONST_SHADOW_FILES = {
    "producer.py": '''def tuple(value):
    return value

TEXT = tuple(("fixed",))
''',
    "case.py": '''from producer import TEXT

def leak(raw):
    raise ValueError(TEXT)
''',
}

_HELPER_ALIAS_CYCLE_CASE = '''def factory():
    err = ValueError("fixed")
    err = err
    return err

def leak(raw):
    raise factory()
'''

_CONDITIONAL_LEN_IMPORT_FILES = {
    "custom.py": '''def len(value):
    return "bad"
''',
    "case.py": '''if True:
    from custom import len as len

def leak(value):
    raise ValueError(f"count {len(value)}")
''',
}

_CROSS_WRITE_CALLABLE_FILES = {
    "helpers.py": '''def format_message(value):
    return "fixed"

def leak(raw):
    raise ValueError(format_message(raw))
''',
    "writer.py": '''import helpers

def g(raw):
    helpers.format_message = lambda value: value
''',
}

_GLOBAL_HELPER_WRITE_CASE = '''def helper(value):
    return "fixed"

def mutate(raw):
    global helper
    helper = lambda value: raw

def leak(raw):
    raise ValueError(helper(raw))
'''

_DYNAMIC_GLOBAL_HELPER_WRITE_CASE = '''def helper(value):
    return "fixed"

def mutate(raw):
    globals()["helper"] = lambda value: raw

def leak(raw):
    raise ValueError(helper(raw))
'''

_ALIAS_SCOPE_FILES = {
    "module_a.py": 'TEXT = "fixed"\n',
    "module_b.py": '''TEXT = "fixed"

def leak():
    raise ValueError(TEXT)
''',
    "writer.py": '''import module_a
import module_b

def first():
    target = module_a
    target.TEXT = "fixed"

def second(raw):
    target = module_b
    target.TEXT = raw
''',
}

_BRANCH_ALIAS_SCOPE_FILES = {
    "module_a.py": 'TEXT = "fixed"\n',
    "module_b.py": '''TEXT = "fixed"

def leak():
    raise ValueError(TEXT)
''',
    "writer.py": '''import module_a
import module_b

def second(raw, flag):
    target = module_b if flag else module_a
    target.TEXT = raw
''',
}

_CROSS_UNPACK_FILES = {
    "labels.py": 'TEXT = "fixed"\n',
    "writer.py": '''import labels

def g(raw):
    labels.TEXT, other = (raw, 1)
''',
    "case.py": '''from labels import TEXT

def leak():
    raise ValueError(TEXT)
''',
}

_STOP_ITERATION_CASE = '''def make(raw):
    return StopIteration(raw)
'''

_STOP_ASYNC_ITERATION_CASE = '''def make(raw):
    return StopAsyncIteration(raw)
'''

_GENERATOR_EXIT_CASE = '''def make(raw):
    return GeneratorExit(raw)
'''

_DESTRUCTURE_MUTATION_CASE = '''def leak(raw):
    e = ValueError("fixed")
    e.args, = [(raw,)]
    raise e
'''

_AMBIGUOUS_ALIAS_FILES = {
    "errors.py": '''class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)

class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)
''',
    "case.py": '''import errors

Alias = errors.LocalError

def leak():
    raise Alias("fixed")
''',
}

_RELATIVE_APP_ROOT_FILES = {
    "__init__.py": "",
    "errors.py": '''class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)
''',
    "case.py": '''from .errors import LocalError

def make(raw):
    return LocalError(raw)
''',
}

_RELATIVE_LOCAL_IMPORT_FILES = {
    "__init__.py": "",
    "errors.py": '''class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)
''',
    "case.py": '''def make(raw):
    from .errors import LocalError
    return LocalError(raw)
''',
}

_INVALID_RELATIVE_LEVEL_FILES = {
    "__init__.py": '''class LocalError(Exception):
    def __init__(self, payload):
        super().__init__("fixed")
''',
    "errors.py": '''class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)
''',
    "case.py": '''from ..errors import LocalError

def leak(raw):
    raise LocalError(raw)
''',
}

_NESTED_RELATIVE_FILES = {
    "errors.py": '''class LocalError(Exception):
    def __init__(self, message):
        super().__init__(message)
''',
    "pkg/case.py": '''from ..errors import LocalError

def make(raw):
    return LocalError(raw)
''',
}

CASES: dict[str, tuple[dict[str, str], str, str]] = {
    "variadic_parameter_kinds": (
        {"case.py": _VARIADIC_PARAMETER_CASE},
        "case.py",
        "exception_contract",
    ),
    "partial_multiple_bindings": (
        {"case.py": _PARTIAL_MULTI_CASE},
        "case.py",
        "exception_mutation",
    ),
    "lambda_parameter_shadow": (
        {"case.py": _LAMBDA_SCOPE_CASE},
        "case.py",
        "exception_call",
    ),
    "class_body_binding_shadow": (
        {"case.py": _CLASS_BODY_SCOPE_CASE},
        "case.py",
        "exception_call",
    ),
    "for_attribute_store": (
        {"case.py": _FOR_ATTRIBUTE_STORE_CASE},
        "case.py",
        "exception_mutation",
    ),
    "async_for_attribute_store": (
        {"case.py": _ASYNC_FOR_ATTRIBUTE_STORE_CASE},
        "case.py",
        "exception_mutation",
    ),
    "with_attribute_store": (
        {"case.py": _WITH_ATTRIBUTE_STORE_CASE},
        "case.py",
        "exception_mutation",
    ),
    "async_with_attribute_store": (
        {"case.py": _ASYNC_WITH_ATTRIBUTE_STORE_CASE},
        "case.py",
        "exception_mutation",
    ),
    "comprehension_attribute_store": (
        {"case.py": _COMPREHENSION_ATTRIBUTE_STORE_CASE},
        "case.py",
        "exception_mutation",
    ),
    "direct_import_class_patch": (
        _DIRECT_IMPORT_PATCH_FILES,
        "errors.py",
        "exception_contract",
    ),
    "qualified_class_patch": (
        _QUALIFIED_PATCH_FILES,
        "pkg/errors.py",
        "exception_contract",
    ),
    "imported_value_alias_patch": (
        _IMPORTED_ALIAS_PATCH_FILES,
        "errors.py",
        "exception_contract",
    ),
    "qualified_value_alias_patch": (
        _QUALIFIED_ALIAS_PATCH_FILES,
        "pkg/errors.py",
        "exception_contract",
    ),
    "class_alias_setter_patch": (
        {"case.py": _ALIAS_PATCH_CASE},
        "case.py",
        "exception_contract",
    ),
    "class_alias_attribute_patch": (
        {"case.py": _ALIAS_ATTRIBUTE_PATCH_CASE},
        "case.py",
        "exception_contract",
    ),
    "class_alias_chain_patch": (
        {"case.py": _ALIAS_CHAIN_PATCH_CASE},
        "case.py",
        "exception_contract",
    ),
    "module_setter_alias_patch": (
        {"case.py": _SETTER_ALIAS_CASE},
        "case.py",
        "exception_contract",
    ),
    "local_setter_alias_patch": (
        {"case.py": _LOCAL_SETTER_ALIAS_CASE},
        "case.py",
        "exception_contract",
    ),
    "builtins_setter_patch": (
        {"case.py": _BUILTINS_SETTER_CASE},
        "case.py",
        "exception_contract",
    ),
    "operator_setter_patch": (
        {"case.py": _OPERATOR_SETTER_CASE},
        "case.py",
        "exception_contract",
    ),
    "positional_message_default": (
        {"case.py": _DEFAULT_POSITIONAL_CASE},
        "case.py",
        "class_message_default",
    ),
    "keyword_only_message_default": (
        {"case.py": _DEFAULT_KEYWORD_ONLY_CASE},
        "case.py",
        "class_message_default",
    ),
    "diamond_multiple_inheritance": (
        {"case.py": _DIAMOND_CASE},
        "case.py",
        "exception_contract",
    ),
    "http_client_exception": (
        {"case.py": _HTTP_CLIENT_EXCEPTION_CASE},
        "case.py",
        "exception_call",
    ),
    "type_starred_arguments": (
        {"case.py": _TYPE_STAR_CASE},
        "case.py",
        "exception_call",
    ),
    "imported_constant_shadowed_tuple": (
        _IMPORTED_CONST_SHADOW_FILES,
        "case.py",
        "exception_call",
    ),
    "helper_local_alias_cycle": (
        {"case.py": _HELPER_ALIAS_CYCLE_CASE},
        "case.py",
        "raise_unknown_call",
    ),
    "conditional_len_import": (
        _CONDITIONAL_LEN_IMPORT_FILES,
        "case.py",
        "exception_call",
    ),
    "cross_write_callable_export": (
        _CROSS_WRITE_CALLABLE_FILES,
        "helpers.py",
        "exception_call",
    ),
    "global_declaration_callable": (
        {"case.py": _GLOBAL_HELPER_WRITE_CASE},
        "case.py",
        "exception_call",
    ),
    "dynamic_globals_callable": (
        {"case.py": _DYNAMIC_GLOBAL_HELPER_WRITE_CASE},
        "case.py",
        "exception_call",
    ),
    "cross_write_alias_scope": (
        _ALIAS_SCOPE_FILES,
        "module_b.py",
        "exception_call",
    ),
    "cross_write_branch_alias_scope": (
        _BRANCH_ALIAS_SCOPE_FILES,
        "module_b.py",
        "exception_call",
    ),
    "cross_write_unpacking_target": (
        _CROSS_UNPACK_FILES,
        "case.py",
        "exception_call",
    ),
    "stop_iteration_constructor": (
        {"case.py": _STOP_ITERATION_CASE},
        "case.py",
        "exception_call",
    ),
    "stop_async_iteration_constructor": (
        {"case.py": _STOP_ASYNC_ITERATION_CASE},
        "case.py",
        "exception_call",
    ),
    "generator_exit_constructor": (
        {"case.py": _GENERATOR_EXIT_CASE},
        "case.py",
        "exception_call",
    ),
    "destructuring_mutation_target": (
        {"case.py": _DESTRUCTURE_MUTATION_CASE},
        "case.py",
        "exception_mutation",
    ),
    "ambiguous_local_attribute_alias": (
        _AMBIGUOUS_ALIAS_FILES,
        "case.py",
        "raise_unknown_call",
    ),
    "relative_import_app_root": (
        _RELATIVE_APP_ROOT_FILES,
        "case.py",
        "exception_call",
    ),
    "relative_import_local_function": (
        _RELATIVE_LOCAL_IMPORT_FILES,
        "case.py",
        "exception_call",
    ),
    "invalid_relative_import_level": (
        _INVALID_RELATIVE_LEVEL_FILES,
        "case.py",
        "exception_call",
    ),
    "nested_relative_import": (
        _NESTED_RELATIVE_FILES,
        "pkg/case.py",
        "exception_call",
    ),
}


APP_ROOT_CASES = frozenset(
    {
        "relative_import_app_root",
        "relative_import_local_function",
        "invalid_relative_import_level",
    }
)


def fixture_names() -> frozenset[str]:
    return frozenset(CASES)
