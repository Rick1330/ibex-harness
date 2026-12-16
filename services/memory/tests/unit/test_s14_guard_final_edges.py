"""Final-pass alias and container-escape fixtures for the S14 message guard."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.s14_message_guard import scan

CASES: dict[str, dict[str, str]] = {
    'final_pass__cross_module_getattr_dict_write': {
        'b.py': 'import a\n\ndef g(raw):\n    getattr(a, "__dict__")["M"] = raw\n',
        'a.py': 'M = "fixed"\n\ndef f():\n    raise ValueError(M)\n',
    },
    'final_pass__cross_module_vars_write': {
        'b.py': 'import a\n\ndef g(raw):\n    vars(a)["M"] = raw\n',
        'a.py': 'M = "fixed"\n\ndef f():\n    raise ValueError(M)\n',
    },
    'final_pass__dict_alias_get_append': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    err.add_note("fixed")\n    notes = err.__dict__.get("__notes__")\n    notes.append(raw)\n    raise err\n',
    },
    'final_pass__dict_alias_or_assign': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    d = err.__dict__\n    d |= {"__notes__": [raw]}\n    raise err\n',
    },
    'final_pass__dict_alias_subscript_append': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    err.add_note("fixed")\n    notes = err.__dict__["__notes__"]\n    notes.append(raw)\n    raise err\n',
    },
    'final_pass__dict_setitem_descriptor': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    dict.__setitem__(err.__dict__, "__notes__", [raw])\n    raise err\n',
    },
    'final_pass__getattr_alias_update': {
        'case.py': 'def leak(raw):\n    g = getattr\n    err = ValueError("fixed")\n    g(err, "__dict__").update({"__notes__": [raw]})\n    raise err\n',
    },
    'final_pass__import_builtins_call_getattr': {
        'case.py': 'import builtins\n\ndef leak(raw):\n    err = ValueError("fixed")\n    __import__("builtins").setattr(err, "__notes__", [raw])\n    raise err\n',
    },
    'final_pass__import_builtins_call_setattr': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    __import__("builtins").setattr(err, "__notes__", [raw])\n    raise err\n',
    },
    'final_pass__local_partial_binding': {
        'case.py': 'import functools\n\ndef leak(raw):\n    err = ValueError("fixed")\n    p = functools.partial(setattr, err, "args", (raw,))\n    p()\n    raise err\n',
    },
    'final_pass__module_setattr_alias': {
        'case.py': 'S = setattr\n\ndef leak(raw):\n    err = ValueError("fixed")\n    S(err, "args", (raw,))\n    raise err\n',
    },
    'final_pass__module_setattr_alias_from_import': {
        'case.py': 'from builtins import setattr as st\nS = st\n\ndef leak(raw):\n    err = ValueError("fixed")\n    S(err, "args", (raw,))\n    raise err\n',
    },
    'final_pass__new_tuple_unpack_class': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n    __new__, marker = (staticmethod(lambda cls, message: Exception.__new__(cls, RAW)), 1)\n\ndef leak():\n    raise E("fixed")\n',
    },
    'final_pass__notes_alias_iadd': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    err.add_note("fixed")\n    notes = err.__notes__\n    notes += [raw]\n    raise err\n',
    },
    'final_pass__param_container_update': {
        'case.py': 'def mutate(d, value):\n    d.update({"__notes__": [value]})\n\ndef leak(raw):\n    err = ValueError("fixed")\n    mutate(err.__dict__, raw)\n    raise err\n',
    },
    'final_pass__param_notes_append': {
        'case.py': 'def mutate(notes, value):\n    notes.append(value)\n\ndef leak(raw):\n    err = ValueError("fixed")\n    err.add_note("fixed")\n    mutate(err.__notes__, raw)\n    raise err\n',
    },
    'final_pass__partial_outer_args': {
        'case.py': 'import functools\n\ndef leak(raw):\n    err = ValueError("fixed")\n    functools.partial(setattr)(err, "args", (raw,))\n    raise err\n',
    },
    'final_pass__partial_partial_bound': {
        'case.py': 'import functools\n\ndef leak(raw):\n    err = ValueError("fixed")\n    functools.partial(setattr, err, "args")((raw,))\n    raise err\n',
    },
    'final_pass__post_class_new_patch': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n\nE.__new__ = staticmethod(lambda cls, message: Exception.__new__(cls, RAW))\n\ndef leak():\n    raise E("fixed")\n',
    },
    'final_pass__unbound_dict_update': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    dict.update(err.__dict__, {"__notes__": [raw]})\n    raise err\n',
    },
    'final_pass__unbound_list_append': {
        'case.py': 'def leak(raw):\n    err = ValueError("fixed")\n    err.add_note("fixed")\n    list.append(err.__notes__, raw)\n    raise err\n',
    },
    'final_pass__vars_alias_update': {
        'case.py': 'def leak(raw):\n    v = vars\n    err = ValueError("fixed")\n    v(err).update({"__notes__": [raw]})\n    raise err\n',
    },
}


EXTRA_ALIAS_CASES = {
    "tuple_unpack_setattr": (
        "def leak(raw):\n"
        "    err = ValueError('fixed')\n"
        "    s, = (setattr,)\n"
        "    s(err, 'args', (raw,))\n"
        "    raise err\n"
    ),
    "tuple_unpack_add_note": (
        "def leak(raw):\n"
        "    err = ValueError('fixed')\n"
        "    n, = (err.add_note,)\n"
        "    n(raw)\n"
        "    raise err\n"
    ),
    "conditional_alias": (
        "def leak(raw):\n"
        "    err = ValueError('fixed')\n"
        "    s = setattr if True else delattr\n"
        "    s(err, 'args', (raw,))\n"
        "    raise err\n"
    ),
    "subscript_alias": (
        "def leak(raw):\n"
        "    err = ValueError('fixed')\n"
        "    s = [setattr][0]\n"
        "    s(err, 'args', (raw,))\n"
        "    raise err\n"
    ),
    "eval_call": "def leak(raw):\n    raise eval('ValueError')(raw)\n",
    "builtins_getattr_alias": (
        "def leak(raw):\n"
        "    err = ValueError('fixed')\n"
        "    s = getattr(__import__('builtins'), 'setattr')\n"
        "    s(err, 'args', (raw,))\n"
        "    raise err\n"
    ),
}


@pytest.mark.parametrize("name", sorted(EXTRA_ALIAS_CASES))
def test_extra_alias_probe_is_flagged(tmp_path: Path, name: str) -> None:
    root = tmp_path / name
    root.mkdir(parents=True)
    (root / "case.py").write_text(EXTRA_ALIAS_CASES[name], encoding="utf-8")
    assert scan(root).violations, f"{name} unexpectedly passed clean"


@pytest.mark.parametrize("name", sorted(CASES))
def test_final_pass_probe_is_flagged(tmp_path: Path, name: str) -> None:
    root = tmp_path / name
    root.mkdir(parents=True)
    for filename, source in CASES[name].items():
        path = root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    assert scan(root).violations, f"{name} unexpectedly passed clean"
