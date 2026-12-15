"""Alias and indirection edge fixtures for the S14 message guard.

These came from independent security/code/test reviewers and cover ordinary
Python aliasing forms that must fail closed rather than pass silently.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.s14_message_guard import scan


def _write_case(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name, source in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return root


CASES: dict[str, dict[str, str]] = {
    're_review__alias_instance_reinit': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\ndef leak():\n    err = ValueError("fixed")\n    alias = err\n    alias.__init__(RAW)\n    raise err\n',
    },
    're_review__bound_super_variable': {
        'case.py': 'class E(Exception):\n    def __init__(self, message, *, field=None):\n        super().__init__(message)\n        base = super(E, self)\n        base.__init__(field)\n\ndef leak(request):\n    raise E("fixed", field=request.query)\n',
    },
    're_review__builtins_module_alias': {
        'case.py': 'import builtins as b\nbm = b\n\ndef leak(raw):\n    err = ValueError("fixed")\n    bm.setattr(err, "__notes__", [raw])\n    raise err\n',
    },
    're_review__class_alias_reinit': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\ndef leak():\n    V = ValueError\n    err = ValueError("fixed")\n    V.__init__(err, RAW)\n    raise err\n',
    },
    're_review__conditional_init_in_class': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    if True:\n        def __init__(self, message):\n            super().__init__(RAW)\n\ndef leak():\n    raise E("fixed")\n',
    },
    're_review__dict_alias_notes': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    d = err.__dict__\n    d["__notes__"] = [raw]\n    raise err\n',
    },
    're_review__getattr_dict_alias': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    getattr(err, "__dict__")["__notes__"] = [raw]\n    raise err\n',
    },
    're_review__globals_alias': {
        'case.py': 'MESSAGE = "fixed"\n\ndef mutate(raw):\n    g = globals\n    g()["MESSAGE"] = raw\n\ndef leak():\n    raise ValueError(MESSAGE)\n',
    },
    're_review__globals_import_alias': {
        'case.py': 'MESSAGE = "fixed"\n\ndef mutate(raw):\n    from builtins import globals as g\n    g()["MESSAGE"] = raw\n\ndef leak():\n    raise ValueError(MESSAGE)\n',
    },
    're_review__http_dict_alias': {
        'case.py': 'from fastapi import HTTPException\n\ndef leak(raw):\n    err = HTTPException(status_code=400, detail="fixed")\n    d = err.__dict__\n    d["detail"] = raw\n    raise err\n',
    },
    're_review__init_assigned_lambda': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    __init__ = lambda self, message: super(E, self).__init__(RAW)\n\ndef leak():\n    raise E("fixed")\n',
    },
    're_review__lambda_super_after_prefix': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        super().__init__(message)\n        (lambda obj: super(E, obj).__init__(RAW))(self)\n\ndef leak():\n    raise E("fixed")\n',
    },
    're_review__module_class_alias_reinit': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\nV = ValueError\n\ndef leak():\n    err = ValueError("fixed")\n    V.__init__(err, RAW)\n    raise err\n',
    },
    're_review__nested_super_after_prefix': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        super().__init__(message)\n        def inner(obj):\n            super(E, obj).__init__(RAW)\n        inner(self)\n\ndef leak():\n    raise E("fixed")\n',
    },
    're_review__new_assigned_class_attr': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n    __new__ = staticmethod(lambda cls, message: Exception.__new__(cls, RAW))\n\ndef leak():\n    raise E("fixed")\n',
    },
    're_review__notes_list_alias': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    err.add_note("fixed")\n    notes = err.__notes__\n    notes.append(raw)\n    raise err\n',
    },
    're_review__other_method_super_called': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        super().__init__(message)\n        self.reset()\n\n    def reset(self):\n        super().__init__(RAW)\n\ndef leak():\n    raise E("fixed")\n',
    },
    're_review__other_method_super_direct': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        super().__init__(message)\n\n    def reset(self):\n        super().__init__(RAW)\n\ndef leak():\n    err = E("fixed")\n    err.reset()\n    raise err\n',
    },
    're_review__param_instance_reinit': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\ndef mutate(err, value):\n    err.__init__(value)\n\ndef leak():\n    err = ValueError("fixed")\n    mutate(err, RAW)\n    raise err\n',
    },
    're_review__setattr_alias_local': {
        'case.py': 'def leak(raw):\n    s = setattr\n    err = ValueError("fixed")\n    s(err, "args", (raw,))\n    raise err\n',
    },
    're_review__setattr_shadow_alias': {
        'case.py': 'def leak(raw):\n    setattr = __import__("builtins").setattr\n    err = ValueError("fixed")\n    setattr(err, "args", (raw,))\n    raise err\n',
    },
    're_review__shadowed_super_contract': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass _Fake:\n    def __init__(self, *args):\n        pass\n\ndef super():\n    return _Fake()\n\nclass E(Exception):\n    def __init__(self, payload):\n        super().__init__("fixed")\n\ndef leak():\n    raise E(RAW)\n',
    },
    're_review__vars_alias_update': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    d = vars(err)\n    d.update({"__notes__": [raw]})\n    raise err\n',
    },
    'adv_cases_final__aliased_builtins_setattr_cross_module': {
        'b.py': 'from builtins import setattr as s\nimport a\n\ndef g(request):\n    s(a, "M", request.query)\n',
        'a.py': 'M = "fixed"\n\ndef f():\n    raise ValueError(M)\n',
    },
    'adv_cases_final__bound_method_add_note_alias': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    note = err.add_note\n    note(request.query)\n    raise err\n',
    },
    'adv_cases_final__bound_method_notes_append_alias': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    err.add_note("fixed")\n    append = err.__notes__.append\n    append(request.query)\n    raise err\n',
    },
    'adv_cases_final__builtins_globals_mutation': {
        'case.py': 'import builtins\n\nM = "fixed"\n\ndef f(request):\n    builtins.globals()["M"] = request.query\n    raise ValueError(M)\n',
    },
    'adv_cases_final__builtins_setattr_cross_module': {
        'b.py': 'import builtins\nimport a\n\ndef g(request):\n    builtins.setattr(a, "M", request.query)\n',
        'a.py': 'M = "fixed"\n\ndef f():\n    raise ValueError(M)\n',
    },
    'adv_cases_final__dict_alias_notes_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    d = err.__dict__\n    d["__notes__"] = [request.query]\n    raise err\n',
    },
    'adv_cases_final__dict_get_notes_append': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    err.add_note("fixed")\n    err.__dict__.get("__notes__").append(request.query)\n    raise err\n',
    },
    'adv_cases_final__eval_exception_factory_helper': {
        'case.py': 'def make(raw):\n    return eval("ValueError")(raw)\n\ndef leak(raw):\n    raise make(raw)\n',
    },
    'adv_cases_final__exec_alias_mutation': {
        'case.py': 'M = "fixed"\n\ndef f(request):\n    e = exec\n    e("M = \'overwritten\'", globals())\n    raise ValueError(M)\n',
    },
    'adv_cases_final__from_builtins_globals_alias_mutation': {
        'case.py': 'from builtins import globals as g\n\nM = "fixed"\n\ndef f(request):\n    g()["M"] = request.query\n    raise ValueError(M)\n',
    },
    'adv_cases_final__globals_alias_mutation': {
        'case.py': 'M = "fixed"\n\ndef f(request):\n    g = globals\n    g()["M"] = request.query\n    raise ValueError(M)\n',
    },
    'adv_cases_final__globals_update_mutation': {
        'case.py': 'M = "fixed"\n\ndef f(request):\n    globals().update({"M": request.query})\n    raise ValueError(M)\n',
    },
    'adv_cases_final__local_module_alias_cross_module': {
        'b.py': 'import a\n\ndef g(request):\n    m = a\n    m.M = request.query\n',
        'a.py': 'M = "fixed"\n\ndef f():\n    raise ValueError(M)\n',
    },
    'adv_cases_final__operator_setattr': {
        'case.py': 'import operator\n\ndef leak(request):\n    err = ValueError("fixed")\n    operator.setattr(err, "args", (request.query,))\n    raise err\n',
    },
    'adv_cases_final__partial_setattr': {
        'case.py': 'import functools\n\ndef leak(request):\n    err = ValueError("fixed")\n    functools.partial(setattr, err, "args", (request.query,))()\n    raise err\n',
    },
    'adv_cases_final__vars_alias_notes_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    d = vars(err)\n    d["__notes__"] = [request.query]\n    raise err\n',
    },
    's14-final-probes__annotated_uuid_rebind_param_default': {
        'case.py': 'from uuid import UUID\ndef f(memory_id: UUID = "safe"):\n    raise ValueError(memory_id)\n',
    },
    's14-final-probes__comprehension_walrus': {
        'case.py': 'def f(request):\n    if (msg := request.query):\n        raise ValueError(msg)\n',
    },
    's14-final-probes__dict_aug_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    err.__dict__ |= {"args": (request.query,)}\n    raise err\n',
    },
    's14-final-probes__format_attr': {
        'case.py': 'def f(request):\n    raise ValueError("{}".format(request.query))\n',
    },
    's14-final-probes__globals_mutation': {
        'case.py': 'MESSAGE = "safe"\ndef f(request):\n    globals()["MESSAGE"] = request.query\n    raise ValueError(MESSAGE)\n',
    },
    's14-final-probes__init_call_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    Exception.__init__(err, f"bad {request.query}")\n    raise err\n',
    },
    's14-final-probes__init_dunder_call_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    err.__init__(f"bad {request.query}")\n    raise err\n',
    },
    's14-final-probes__nested_def_if_shadow_helper': {
        'case.py': 'def safe_helper():\n    return "safe"\ndef f(request):\n    if True:\n        def safe_helper():\n            return request.query\n    raise ValueError(safe_helper())\n',
    },
    's14-final-probes__nested_def_if_shadow_len': {
        'case.py': 'MESSAGE = "safe"\ndef f(request, value):\n    if True:\n        def len(x):\n            return request.query\n    raise ValueError(f"bad {len(value)}")\n',
    },
    's14-final-probes__setattr_message_attr': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    setattr(err, "message", request.query)\n    raise err\n',
    },
    's14-final-probes__star_unpack_const': {
        'case.py': 'MESSAGE = "safe"\ndef f(request):\n    a, *MESSAGE = (1, request.query, "y")\n    raise ValueError(MESSAGE)\n',
    },
    's14-final-probes__vars_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    vars(err)["args"] = (request.query,)\n    raise err\n',
    },
    's14-final-probes2__base_exception_init_self': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    BaseException.__init__(err, request.query)\n    raise err\n',
    },
    's14-final-probes2__factory_alias': {
        'case.py': 'Alias = ValueError\ndef factory(value):\n    return Alias(value)\ndef f(request):\n    raise factory(request.query)\n',
    },
    's14-final-probes2__factory_cls_assigned': {
        'case.py': 'def factory(cls, value):\n    return cls(value)\ndef f(request):\n    err = factory(ValueError, request.query)\n    raise err\n',
    },
    's14-final-probes2__factory_cls_direct_raise': {
        'case.py': 'def factory(cls, value):\n    return cls(value)\ndef f(request):\n    raise factory(ValueError, request.query)\n',
    },
    's14-final-probes2__factory_return_param_exc': {
        'case.py': 'def factory(exc):\n    return exc\ndef f(request):\n    raise factory(ValueError(f"bad {request.query}"))\n',
    },
    's14-final-probes2__factory_undefined_error': {
        'case.py': 'def factory(value):\n    return ExternalProblem(f"bad {value}")\ndef f(request):\n    raise factory(request.query)\n',
    },
    's14-final-probes2__factory_unlisted_builtin': {
        'case.py': 'def factory(value):\n    return NotImplementedError(f"bad {value}")\ndef f(request):\n    raise factory(request.query)\n',
    },
    's14-final-probes2__nested_raise_factory': {
        'case.py': 'class E(Exception):\n    pass\ndef make(value):\n    return E(value)\ndef f(request):\n    raise make(request.query)\n',
    },
    's14-final-probes2__setstate_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    err.__setstate__(((f"bad {request.query}",), {}))\n    raise err\n',
    },
    's14-final-probes3__attr_mutation_via_class_alias': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    BaseException.args.__set__(err, (request.query,))\n    raise err\n',
    },
    's14-final-probes3__feedback_like': {
        'case.py': 'class E(Exception):\n    pass\ndef f(request):\n    msg = f"bad {request.query}"\n    raise E(msg)\n',
    },
    's14-final-probes3__func_default_param': {
        'case.py': 'def f(request, msg="safe"):\n    raise ValueError(msg)\n',
    },
    's14-final-probes3__nested_unpack_const_raw': {
        'case.py': 'MESSAGE = "safe"\ndef f(request):\n    a, (MESSAGE, b) = (1, (request.query, "x"))\n    raise ValueError(MESSAGE)\n',
    },
    's14-final-probes3__notes_via_class': {
        'case.py': 'def f(request):\n    err = ValueError("safe")\n    BaseException.add_note(err, f"bad {request.query}")\n    raise err\n',
    },
    'adv_cases_claim3__direct_setattr_cross': {
        'b.py': 'import a\n\ndef g(request):\n    setattr(a, "M", request.query)\n',
        'a.py': 'M = "fixed"\n\ndef f():\n    raise ValueError(M)\n',
    },
    'adv_cases_claim3__exec_global': {
        'case.py': 'M = "fixed"\n\ndef f(request):\n    exec("M = \'x\'", globals())\n    raise ValueError(M)\n',
    },
    'adv_cases_claim3__exec_only_module_fixed': {
        'case.py': 'M = "fixed"\n\ndef f():\n    exec("x = 1")\n    raise ValueError(M)\n',
    },
}




SAFE_CASES: dict[str, dict[str, str]] = {
    's14-final-probes__nested_unpack_const': {
        'case.py': 'MESSAGE = "safe"\ndef f(request):\n    a, (MESSAGE, b) = (1, ("x", request.query))\n    raise ValueError(MESSAGE)\n',
    },
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_alias_edge_probe_is_flagged(tmp_path: Path, name: str) -> None:
    root = _write_case(tmp_path / name, CASES[name])
    assert scan(root).violations, f"{name} unexpectedly passed clean"


@pytest.mark.parametrize("name", sorted(SAFE_CASES))
def test_alias_edge_safe_probe_stays_clean(tmp_path: Path, name: str) -> None:
    root = _write_case(tmp_path / name, SAFE_CASES[name])
    assert scan(root).violations == []


def test_verified_docstring_init_and_explicit_self_init_are_allowed(tmp_path: Path) -> None:
    source = '''class FixedErr(Exception):
    def __init__(self, message):
        """documented constructor"""
        super().__init__(message)


class ExplicitErr(Exception):
    def __init__(self, message):
        Exception.__init__(self, message)


def safe():
    raise FixedErr("fixed")
'''
    root = _write_case(tmp_path / "safe", {"cases.py": source})
    assert scan(root).violations == []
