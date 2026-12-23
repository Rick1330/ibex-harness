"""Class-contract and module-alias confirmation fixtures for the S14 guard."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.unit.s14_message_guard import ScanResult, scan


def _write_sources(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for filename, source in files.items():
        ast.parse(source)
        path = root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return root


def _scan_sources(tmp_path: Path, name: str, files: dict[str, str]) -> ScanResult:
    return scan(_write_sources(tmp_path / name, files))

CASES: dict[str, dict[str, str]] = {
    'confirm__class_attribute_chain_new_patch': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n\nE.__class__.__setattr__(E, "__new__", staticmethod(lambda cls, message: Exception.__new__(cls, RAW)))\n\ndef leak():\n    raise E("fixed")\n',
    },
    'confirm__class_setattr_new_patch': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n\nsetattr(E, "__new__", staticmethod(lambda cls, message: Exception.__new__(cls, RAW)))\n\ndef leak():\n    raise E("fixed")\n',
    },
    'confirm__cross_module_class_assign_new_patch': {
        'b.py': 'import os\nimport a\nfrom a import E\nRAW = os.environ.get("S14_MARKER", "")\nE.__new__ = staticmethod(lambda cls, message: Exception.__new__(cls, RAW))\n',
        'a.py': 'class E(Exception):\n    def __init__(self, message):\n        pass\n\ndef f():\n    raise E("fixed")\n',
    },
    'confirm__cross_module_setattr_new_patch': {
        'b.py': 'import os\nimport a\nRAW = os.environ.get("S14_MARKER", "")\nsetattr(a.E, "__new__", staticmethod(lambda cls, message: Exception.__new__(cls, RAW)))\n',
        'a.py': 'RAW = ""\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n\ndef f():\n    raise E("fixed")\n',
    },
    'confirm__module_alias_chain_setattr': {
        'case.py': 'import builtins\nS = builtins.setattr\nT = S\n\ndef leak(raw):\n    err = ValueError("fixed")\n    T(err, "args", (raw,))\n    raise err\n',
    },
    'confirm__module_alias_getattr_update': {
        'case.py': 'G = getattr\n\ndef leak(raw):\n    err = ValueError("fixed")\n    G(err, "__dict__").update({"__notes__": [raw]})\n    raise err\n',
    },
    'confirm__module_alias_vars_update': {
        'case.py': 'V = vars\n\ndef leak(raw):\n    err = ValueError("fixed")\n    V(err).update({"__notes__": [raw]})\n    raise err\n',
    },
    'confirm__module_attribute_alias_setattr': {
        'case.py': 'import builtins\nS = builtins.setattr\n\ndef leak(raw):\n    err = ValueError("fixed")\n    S(err, "args", (raw,))\n    raise err\n',
    },
    'confirm__module_import_attr_alias_setattr': {
        'case.py': 'S = __import__("builtins").setattr\n\ndef leak(raw):\n    err = ValueError("fixed")\n    S(err, "args", (raw,))\n    raise err\n',
    },
    'confirm__module_tuple_unpack_setattr': {
        'case.py': 'S, = (setattr,)\n\ndef leak(raw):\n    err = ValueError("fixed")\n    S(err, "args", (raw,))\n    raise err\n',
    },
    'confirm__operator_setitem_module_dict': {
        'b.py': 'import operator\nimport a\n\ndef g(raw):\n    operator.setitem(a.__dict__, "M", raw)\n',
        'a.py': 'M = "fixed"\n\ndef f():\n    raise ValueError(M)\n',
    },
    'confirm2__nonstandard_base_subclass': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass Base(Exception):\n    def __init__(self, message):\n        pass\n    def __new__(cls, message):\n        return Exception.__new__(cls, RAW)\n\nclass Child(Base):\n    pass\n\ndef leak():\n    raise Child("fixed")\n',
    },
    'confirm2__subclass_of_patched_class': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n\nE.__new__ = staticmethod(lambda cls, message: Exception.__new__(cls, RAW))\n\nclass Child(E):\n    pass\n\ndef leak():\n    raise Child("fixed")\n',
    },
    'confirm2__subclass_of_setattr_patched_class': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n\nsetattr(E, "__new__", staticmethod(lambda cls, message: Exception.__new__(cls, RAW)))\n\nclass Child(E):\n    pass\n\ndef leak():\n    raise Child("fixed")\n',
    },
    'confirm2__type_setattr_new_patch': {
        'case.py': 'import os\nRAW = os.environ.get("S14_MARKER", "")\n\nclass E(Exception):\n    def __init__(self, message):\n        pass\n\ntype.__setattr__(E, "__new__", staticmethod(lambda cls, message: Exception.__new__(cls, RAW)))\n\ndef leak():\n    raise E("fixed")\n',
    },
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_confirm_edge_probe_is_flagged(tmp_path: Path, name: str) -> None:
    result = _scan_sources(tmp_path, name, CASES[name])
    assert result.violations, f"{name} unexpectedly passed clean"


_DUPLICATE_INIT_BASE = '''import os
RAW = os.environ.get("S14_MARKER", "")


class BaseError(Exception):
    def __init__(self, message):
        pass
    def __init__(self, message, extra=None):
        Exception.__init__(self, RAW)
'''

_ABNORMAL_NEW_BASE = '''import os
RAW = os.environ.get("S14_MARKER", "")


class BaseError(Exception):
    def __init__(self, message):
        pass
    def __new__(cls, message):
        return Exception.__new__(cls, RAW)
'''

_ASSIGNED_INIT_BASE = '''import os
RAW = os.environ.get("S14_MARKER", "")


class BaseError(Exception):
    __init__ = lambda self, message: Exception.__init__(self, RAW)
'''

_SAFE_BASE = '''class BaseError(Exception):
    def __init__(self, message):
        super().__init__(message)
'''

_ATTRIBUTE_BASE_CASE = '''import base

class Child(base.BaseError):
    pass

def leak():
    raise Child("fixed")
'''

_ATTRIBUTE_IMPORT_ALIAS_CASE = '''import base as b

class Child(b.BaseError):
    pass

def leak():
    raise Child("fixed")
'''

_ATTRIBUTE_ALIAS_CASE = '''import base
B = base.BaseError

class Child(B):
    pass

def leak():
    raise Child("fixed")
'''

_ATTRIBUTE_ALIAS_CHAIN_CASE = '''import base
A = base.BaseError
B = A

class Child(B):
    pass

def leak():
    raise Child("fixed")
'''

_CROSS_MODULE_FROM_ALIAS_CASE = '''from b import Alias

class Child(Alias):
    pass

def leak():
    raise Child("fixed")
'''

_CROSS_MODULE_ATTRIBUTE_ALIAS_CASE = '''import b

class Child(b.Alias):
    pass

def leak():
    raise Child("fixed")
'''

UNSUPPORTED_BASE_CASES: dict[str, dict[str, str]] = {
    "attribute_base_duplicate_init": {
        "base.py": _DUPLICATE_INIT_BASE,
        "case.py": _ATTRIBUTE_BASE_CASE,
    },
    "attribute_base_abnormal_new": {
        "base.py": _ABNORMAL_NEW_BASE,
        "case.py": _ATTRIBUTE_BASE_CASE,
    },
    "attribute_base_assigned_init": {
        "base.py": _ASSIGNED_INIT_BASE,
        "case.py": _ATTRIBUTE_BASE_CASE,
    },
    "attribute_import_alias_assigned_init": {
        "base.py": _ASSIGNED_INIT_BASE,
        "case.py": _ATTRIBUTE_IMPORT_ALIAS_CASE,
    },
    "attribute_value_alias_duplicate_init": {
        "base.py": _DUPLICATE_INIT_BASE,
        "case.py": _ATTRIBUTE_ALIAS_CASE,
    },
    "attribute_value_alias_chain": {
        "base.py": _DUPLICATE_INIT_BASE,
        "case.py": _ATTRIBUTE_ALIAS_CHAIN_CASE,
    },
    "cross_module_from_alias_chain": {
        "a.py": _DUPLICATE_INIT_BASE,
        "b.py": "import a\nAlias = a.BaseError\n",
        "case.py": _CROSS_MODULE_FROM_ALIAS_CASE,
    },
    "cross_module_attribute_alias": {
        "a.py": _DUPLICATE_INIT_BASE,
        "b.py": "import a\nAlias = a.BaseError\n",
        "case.py": _CROSS_MODULE_ATTRIBUTE_ALIAS_CASE,
    },
    "unresolved_name_base": {
        "case.py": '''class Child(ExternalError):
    pass

def leak():
    raise Child("fixed")
''',
    },
    "unresolved_attribute_base": {
        "base.py": "class Other(Exception):\n    pass\n",
        "case.py": '''import base

class Child(base.MissingError):
    pass

def leak():
    raise Child("fixed")
''',
    },
}


@pytest.mark.parametrize("name", sorted(UNSUPPORTED_BASE_CASES))
def test_unsupported_attribute_base_contract_fails_closed(
    tmp_path: Path, name: str
) -> None:
    result = _scan_sources(tmp_path, name, UNSUPPORTED_BASE_CASES[name])
    assert not any(v["kind"] == "syntax_error" for v in result.violations)
    leaks = [
        v
        for v in result.violations
        if v["file"] == "case.py" and v["function"] == "leak"
    ]
    assert any(
        v["kind"] == "exception_contract"
        and "unresolved_contract:Child" in v["unresolved"]
        for v in leaks
    ), f"{name} did not fail closed on Child construction"


NONSTANDARD_BASE_PROBES: dict[str, tuple[dict[str, str], dict[str, object]]] = {
    "attribute_base": (
        {
            "base.py": _DUPLICATE_INIT_BASE,
            "case.py": _ATTRIBUTE_BASE_CASE,
        },
        {
            "file": "base.py",
            "kind": "exception_call",
            "function": "__init__",
            "unresolved": ["RAW"],
        },
    ),
    "alias_base": (
        {
            "base.py": _DUPLICATE_INIT_BASE,
            "case.py": _ATTRIBUTE_ALIAS_CASE,
        },
        {
            "file": "case.py",
            "kind": "exception_contract",
            "function": "leak",
            "unresolved": ["unresolved_contract:Child"],
        },
    ),
}


@pytest.mark.parametrize("name", sorted(NONSTANDARD_BASE_PROBES))
def test_probe_nonstandard_base_is_flagged(tmp_path: Path, name: str) -> None:
    files, expected = NONSTANDARD_BASE_PROBES[name]
    result = _scan_sources(tmp_path, name, files)
    assert any(
        all(v.get(key) == value for key, value in expected.items())
        for v in result.violations
    ), f"{name} missing expected violation {expected}"


SAFE_ATTRIBUTE_BASE_CASES: dict[str, dict[str, str]] = {
    "attribute_base_verified": {
        "base.py": _SAFE_BASE,
        "case.py": _ATTRIBUTE_BASE_CASE.replace("def leak", "def safe"),
    },
    "attribute_value_alias_verified": {
        "base.py": _SAFE_BASE,
        "case.py": _ATTRIBUTE_ALIAS_CASE.replace("def leak", "def safe"),
    },
    "attribute_value_alias_chain_verified": {
        "base.py": _SAFE_BASE,
        "case.py": _ATTRIBUTE_ALIAS_CHAIN_CASE.replace("def leak", "def safe"),
    },
    "cross_module_from_alias_verified": {
        "a.py": _SAFE_BASE,
        "b.py": "import a\nAlias = a.BaseError\n",
        "case.py": _CROSS_MODULE_FROM_ALIAS_CASE.replace("def leak", "def safe"),
    },
    "cross_module_attribute_alias_verified": {
        "a.py": _SAFE_BASE,
        "b.py": "import a\nAlias = a.BaseError\n",
        "case.py": _CROSS_MODULE_ATTRIBUTE_ALIAS_CASE.replace("def leak", "def safe"),
    },
    "attribute_base_verified_own_explicit_init": {
        "base.py": _SAFE_BASE,
        "case.py": '''import base

class Child(base.BaseError):
    def __init__(self, message):
        base.BaseError.__init__(self, message)

def safe():
    raise Child("fixed")
''',
    },
}


@pytest.mark.parametrize("name", sorted(SAFE_ATTRIBUTE_BASE_CASES))
def test_verified_attribute_base_contract_stays_clean(
    tmp_path: Path, name: str
) -> None:
    result = _scan_sources(tmp_path, name, SAFE_ATTRIBUTE_BASE_CASES[name])
    assert result.violations == []


EXPLICIT_BASE_INIT_CASES: dict[str, str] = {
    "duplicate_init": '''import os
RAW = os.environ.get("S14_MARKER", "")

class BadError(Exception):
    def __init__(self, message):
        pass
    def __init__(self, message):
        Exception.__init__(self, RAW)
''',
    "abnormal_new": '''import os
RAW = os.environ.get("S14_MARKER", "")

class BadError(Exception):
    def __new__(cls, message):
        return super().__new__(cls, message)
    def __init__(self, message):
        Exception.__init__(self, RAW)
''',
    "conditional_init": '''import os
RAW = os.environ.get("S14_MARKER", "")

class BadError(Exception):
    if True:
        def __init__(self, message):
            Exception.__init__(self, RAW)
''',
    "assigned_init": '''import os
RAW = os.environ.get("S14_MARKER", "")

class BadError(Exception):
    __init__ = lambda self, message: Exception.__init__(self, RAW)
''',
    "unverified_multiple_base_calls": '''import os
RAW = os.environ.get("S14_MARKER", "")

class BadError(Exception):
    def __init__(self, message):
        Exception.__init__(self, RAW)
        if message:
            Exception.__init__(self, "fixed")
''',
}


@pytest.mark.parametrize("name", sorted(EXPLICIT_BASE_INIT_CASES))
def test_explicit_base_init_in_nonstandard_init_is_checked(
    tmp_path: Path, name: str
) -> None:
    result = _scan_sources(
        tmp_path, name, {"case.py": EXPLICIT_BASE_INIT_CASES[name]}
    )
    assert not any(v["kind"] == "syntax_error" for v in result.violations)
    assert any(
        v["file"] == "case.py"
        and v["kind"] == "exception_call"
        and "RAW" in v["unresolved"]
        for v in result.violations
    ), f"{name} did not check explicit base __init__ arguments"


def test_explicit_base_init_in_verified_init_stays_clean(tmp_path: Path) -> None:
    source = '''class FixedError(Exception):
    def __init__(self, message):
        Exception.__init__(self, message)

def safe():
    raise FixedError("fixed")
'''
    result = _scan_sources(tmp_path, "verified_explicit_init", {"case.py": source})
    assert result.violations == []
