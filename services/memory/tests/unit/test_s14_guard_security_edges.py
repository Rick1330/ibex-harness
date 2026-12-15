"""Security-review edge fixtures for the S14 message guard.

Each entry is a concrete fail-open probe that must produce at least one
violation on the final guard.  These fixtures complement the smaller unit
matrices in ``test_exception_message_hygiene.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.s14_message_guard import ScanResult, scan


def _write_case(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name, source in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return root


def _scan_case(tmp_path: Path, name: str, files: dict[str, str]) -> ScanResult:
    return scan(_write_case(tmp_path / name, files))


CASES: dict[str, dict[str, str]] = {
    's14-probes_cases__base_setattr_args': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\ndef leak():\n    err = ValueError("fixed")\n    BaseException.__setattr__(err, "args", (MARKER,))\n    raise err\n',
    },
    's14-probes_cases__dict_assign_notes': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\ndef leak():\n    err = ValueError("fixed")\n    err.__dict__ = {"__notes__": [MARKER]}\n    raise err\n',
    },
    's14-probes_cases__docstring_super': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\nclass DocError(Exception):\n    def __init__(self, message):\n        """documented constructor"""\n        super().__init__(MARKER)\n\ndef leak():\n    raise DocError("fixed")\n',
    },
    's14-probes_cases__hidden_super_fstring': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\nclass E(Exception):\n    def __init__(self, message):\n        super().__init__(message)\n        self.tag = 1\n        if True:\n            super().__init__(f"prefix {MARKER}")\n\ndef leak():\n    raise E("fixed")\n',
    },
    's14-probes_cases__http_detail_mutation': {
        'case.py': 'from fastapi import HTTPException\n\ndef leak(raw):\n    err = HTTPException(status_code=400, detail="fixed")\n    err.detail = raw\n    raise err\n',
    },
    's14-probes_cases__http_starred_args': {
        'case.py': 'from fastapi import HTTPException\n\ndef leak(raw):\n    raise HTTPException(*[400, raw])\n',
    },
    's14-probes_cases__local_alias_exception_helper': {
        'case.py': 'def make(raw):\n    Error = ValueError\n    return Error(raw)\n\ndef leak(raw):\n    raise make(raw)\n',
    },
    's14-probes_cases__local_from_builtins_setattr': {
        'case.py': 'def leak(raw):\n    from builtins import setattr as s\n    err = ValueError("fixed")\n    s(err, "__notes__", [raw])\n    raise err\n',
    },
    's14-probes_cases__local_import_builtins_setattr': {
        'case.py': 'def leak(raw):\n    import builtins as b\n    err = ValueError("fixed")\n    b.setattr(err, "__notes__", [raw])\n    raise err\n',
    },
    's14-probes_cases__local_import_exception_helper': {
        'case.py': 'def make(raw):\n    from builtins import ValueError\n    return ValueError(raw)\n\ndef leak(raw):\n    raise make(raw)\n',
    },
    's14-probes_cases__module_augassign': {
        'case.py': 'import os\nMESSAGE = "fixed"\nMESSAGE += os.environ["S14_MARKER"]\n\ndef leak():\n    raise ValueError(MESSAGE)\n',
    },
    's14-probes_cases__module_for_rebind': {
        'case.py': 'MESSAGE = "fixed"\nfor MESSAGE in ("S14-MARKER",):\n    pass\n\ndef leak():\n    raise ValueError(MESSAGE)\n',
    },
    's14-probes_cases__module_if_rebind': {
        'case.py': 'MESSAGE = "fixed"\nif True:\n    MESSAGE = "S14-MARKER"\n\ndef leak():\n    raise ValueError(MESSAGE)\n',
    },
    's14-probes_cases__module_tuple_rebind': {
        'case.py': 'MESSAGE = "fixed"\nMESSAGE, OTHER = "S14-MARKER", 1\n\ndef leak():\n    raise ValueError(MESSAGE)\n',
    },
    's14-probes_cases__nested_module_httpexception_helper': {
        'case.py': 'import fastapi.exceptions\n\ndef make(raw):\n    return fastapi.exceptions.HTTPException(status_code=400, detail=raw)\n\ndef leak(raw):\n    raise make(raw)\n',
    },
    's14-probes_cases__object_setattr_notes': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\ndef leak():\n    err = ValueError("fixed")\n    object.__setattr__(err, "__notes__", [MARKER])\n    raise err\n',
    },
    's14-probes_cases__reinit_class_init': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\ndef leak():\n    err = ValueError("fixed")\n    ValueError.__init__(err, MARKER)\n    raise err\n',
    },
    's14-probes_cases__reinit_instance_init': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\ndef leak():\n    err = ValueError("fixed")\n    err.__init__(MARKER)\n    raise err\n',
    },
    's14-probes_cases__second_super_after_if': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\nclass E(Exception):\n    def __init__(self, message):\n        super().__init__("fixed")\n        if message:\n            super().__init__(MARKER)\n\ndef leak():\n    raise E("fixed")\n',
    },
    's14-probes_cases__setattr_dict_notes': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\ndef leak():\n    err = ValueError("fixed")\n    setattr(err, "__dict__", {"__notes__": [MARKER]})\n    raise err\n',
    },
    's14-probes_cases__two_arg_super': {
        'case.py': 'import os\nMARKER = os.environ["S14_MARKER"]\n\nclass E(Exception):\n    def __init__(self, message):\n        super(E, self).__init__(MARKER)\n\ndef leak():\n    raise E("fixed")\n',
    },
    's14-probes_cases2__duplicate_init_second_leaks': {
        'case.py': 'class E(Exception):\n    def __init__(self, message, *, field=None):\n        super().__init__(message)\n    def __init__(self, message, *, field=None):\n        super().__init__(field)\n\ndef leak(request):\n    raise E("fixed", field=request.query)\n',
    },
    's14-probes_cases2__duplicate_own_init_docstring': {
        'case.py': 'class E(Exception):\n    def __init__(self, message, *, field=None):\n        """doc"""\n        super().__init__(field)\n\ndef leak(request):\n    raise E("fixed", field=request.query)\n',
    },
    's14-probes_cases2__globals_rebind': {
        'case.py': 'MESSAGE = "fixed"\ndef mutate(raw):\n    globals()["MESSAGE"] = raw\ndef leak():\n    raise ValueError(MESSAGE)\n',
    },
    's14-probes_cases2__import_exceptions_submodule_helper': {
        'case.py': 'from fastapi import exceptions as ex\n\ndef make(raw):\n    return ex.HTTPException(status_code=400, detail=raw)\n\ndef leak(raw):\n    raise make(raw)\n',
    },
    's14-probes_cases2__local_alias_httpexception_helper': {
        'case.py': 'from fastapi import HTTPException\n\ndef make(raw):\n    cls = HTTPException\n    return cls(status_code=400, detail=raw)\n\ndef leak(raw):\n    raise make(raw)\n',
    },
    's14-probes_cases2__local_import_httpexception_helper': {
        'case.py': 'def make(raw):\n    from fastapi import HTTPException\n    return HTTPException(status_code=400, detail=raw)\n\ndef leak(raw):\n    raise make(raw)\n',
    },
    's14-probes_cases2__module_level_httpexception_alias_helper': {
        'case.py': 'from fastapi import HTTPException\nH = HTTPException\n\ndef make(raw):\n    return H(status_code=400, detail=raw)\n\ndef leak(raw):\n    raise make(raw)\n',
    },
    's14-probes_cases2__new_sets_args_leaks': {
        'case.py': 'class E(Exception):\n    def __new__(cls, message):\n        return super().__new__(cls, message[1:])\n\ndef leak(request):\n    raise E("x" + request.query)\n',
    },
    's14-probes_cases2__structured_field_hidden_super': {
        'case.py': 'class E(Exception):\n    def __init__(self, message, *, field=None):\n        super().__init__(message)\n        if field is not None:\n            super().__init__(field)\n\ndef leak(request):\n    raise E("fixed", field=request.query)\n',
    },
    'adv_cases__base_init_in_if_branch': {
        'case.py': 'class IfError(Exception):\n    def __init__(self, raw):\n        if raw:\n            super().__init__("fixed")\n        else:\n            pass\n\ndef f(raw):\n    raise IfError(raw)\n',
    },
    'adv_cases__dict_assignment_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    err.__dict__ = {"__notes__": [request.query]}\n    raise err\n',
    },
    'adv_cases__dynamic_getattr_raise_helper': {
        'case.py': 'import builtins\n\ndef make(value):\n    return getattr(builtins, "ValueError")(value)\n\ndef f(request):\n    raise make(request.query)\n',
    },
    'adv_cases__dynamic_setattr_bypass': {
        'case.py': 'import builtins\n\ndef f(request):\n    err = ValueError("fixed")\n    getattr(builtins, "setattr")(err, "args", (request.query,))\n    raise err\n',
    },
    'adv_cases__globals_mutation_bypass': {
        'case.py': 'M = "fixed"\n\ndef f(request):\n    globals()["M"] = request.query\n    raise ValueError(M)\n',
    },
    'adv_cases__helper_return_one_unsafe_branch': {
        'case.py': 'def helper(request):\n    if request:\n        return "safe"\n    return f"bad {request.query}"\n\ndef f(request):\n    raise ValueError(helper(request))\n',
    },
    'adv_cases__mixed_safe_then_dynamic_getattr': {
        'case.py': 'import builtins\n\ndef f(request):\n    err = ValueError("fixed")\n    err = getattr(builtins, "ValueError")(request.query)\n    raise err\n',
    },
    'adv_cases__mixed_safe_then_external_unknown': {
        'case.py': 'import httpx\n\ndef f(request):\n    err = ValueError("fixed")\n    err = httpx.make_error(request.query)\n    raise err\n',
    },
    'adv_cases__module_global_raise_unknown': {
        'case.py': 'import builtins\n\nERR = getattr(builtins, "ValueError")("fixed")\n\ndef f():\n    raise ERR\n',
    },
    'adv_cases__module_rebind_via_import_attr': {
        'b.py': 'import a\n\ndef g(request):\n    a.M = request.query\n',
        'a.py': 'M = "fixed"\n\ndef f():\n    raise ValueError(M)\n',
    },
    'adv_cases__raise_from_unknown_call_control': {
        'case.py': 'import builtins\n\ndef f(request):\n    raise getattr(builtins, "ValueError")(request.query)\n',
    },
    'adv_cases__term_clean_nonexception_attr': {
        'case.py': 'class Thing:\n    pass\n\ndef f(request):\n    thing = Thing()\n    thing.args = request.query\n    return thing\n',
    },
    'adv_cases__uuid_unpack_rebind': {
        'case.py': 'from uuid import UUID\n\ndef f(values, memory_id: UUID):\n    a, memory_id = values\n    raise ValueError(f"record {memory_id}")\n',
    },
    'adv_cases__vars_mutation': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    vars(err)["__notes__"] = [request.query]\n    raise err\n',
    },
    'adv_cases2__class_method_init_call': {
        'case.py': 'class OwnedError(Exception):\n    def __init__(self, payload):\n        self.__init__("fixed")\n\ndef leak(raw):\n    raise OwnedError(raw)\n',
    },
    'adv_cases2__http_extra_unknown_kwarg': {
        'case.py': 'from fastapi import HTTPException\n\ndef f(request):\n    raise HTTPException(status_code=400, detail="fixed", extra=request.query)\n',
    },
    'adv_cases2__local_exception_alias_helper_mixed': {
        'case.py': 'def make(value):\n    cls = ValueError\n    return cls(value)\n\ndef f(request):\n    err = ValueError("fixed")\n    err = make(request.query)\n    raise err\n',
    },
    'adv_cases2__local_exception_alias_helper_raise': {
        'case.py': 'def make(value):\n    cls = ValueError\n    return cls(value)\n\ndef f(request):\n    raise make(request.query)\n',
    },
    'adv_cases2__mutation_delattr_args': {
        'case.py': 'def f():\n    err = ValueError("fixed")\n    delattr(err, "args")\n    raise err\n',
    },
    'adv_cases2__mutation_dict_merge_assign': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    err.__dict__ |= {"__notes__": [request.query]}\n    raise err\n',
    },
    'adv_cases2__mutation_dict_update': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    err.__dict__.update({"__notes__": [request.query]})\n    raise err\n',
    },
    'adv_cases2__mutation_insert_notes': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    err.__notes__.insert(0, request.query)\n    raise err\n',
    },
    'adv_cases2__mutation_vars_update': {
        'case.py': 'def f(request):\n    err = ValueError("fixed")\n    vars(err).update({"__notes__": [request.query]})\n    raise err\n',
    },
    'adv_cases2__security_nested_global': {
        'case.py': 'MSG = "safe"\n\ndef outer2(request):\n    def inner():\n        global MSG\n        MSG = request.query\n    inner()\n    raise ValueError(MSG)\n',
    },
    'adv_cases2__security_nested_global_nested': {
        'case.py': 'MSG = "safe"\n\ndef outer2(request):\n    def inner():\n        global MSG\n        MSG = request.query\n    inner()\n    raise ValueError(MSG)\n',
    },
    'adv_cases2__security_uuid_unpack': {
        'case.py': 'from uuid import UUID\n\ndef unpacked(values, memory_id: UUID):\n    other, memory_id = values\n    raise ValueError(f"bad {memory_id}")\n',
    },
    'adv_cases2__super_call_in_loop_own_init': {
        'case.py': 'class LoopError(Exception):\n    def __init__(self, raw, items):\n        for _ in items:\n            super().__init__("fixed")\n\ndef f(raw, items):\n    raise LoopError(raw, items)\n',
    },
    'adv_cases2__super_kw_extra_param': {
        'case.py': 'class ExtraError(Exception):\n    def __init__(self, message, raw):\n        super().__init__(message, extra=raw)\n\ndef f(raw):\n    raise ExtraError("fixed", raw)\n',
    },
    'adv_cases3__mixed_safe_then_factory': {
        'adv_cases3/case.py': 'def f(request, factory):\n    err = ValueError("fixed")\n    err = factory(request.query)\n    raise err\n',
    },
    'manual_vars_subscript_and_dict_aug': {
        'case.py': 'def leak(request):\n    err = ValueError("fixed")\n    vars(err)["__notes__"] = [request.query]\n    raise err\n',
    },
    'manual_dict_augassign': {
        'case.py': 'def leak(request):\n    err = ValueError("fixed")\n    err.__dict__ |= {"__notes__": [request.query]}\n    raise err\n',
    },
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_security_edge_probe_is_flagged(tmp_path: Path, name: str) -> None:
    result = _scan_case(tmp_path, name, CASES[name])
    assert result.violations, f"{name} unexpectedly passed clean"


def test_undecodable_source_fails_closed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "bad.py").write_bytes(b"\xff\xfe\x00broken")
    result = scan(root)
    assert any(v["kind"] == "syntax_error" for v in result.violations)


def test_verified_exception_helper_raise_is_allowed(tmp_path: Path) -> None:
    source = '''class FixedError(Exception):
    pass


def build_error():
    return FixedError("fixed message")


def safe(request):
    raise build_error()
'''
    result = scan(_write_case(tmp_path / "case", {"cases.py": source}))
    assert result.violations == []
