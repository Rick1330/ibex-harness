"""Shared data types and constants for the S14 message guard."""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SKIP_DIRECTORIES = frozenset(
    {".git", ".venv", "__pycache__", "node_modules", "site-packages"}
)
APPROVED_HELPERS = frozenset(
    {"uuid_metadata_label", "int_metadata_label", "field_metadata_label"}
)
APPROVED_HELPER_MODULE = "error_metadata.py"
MESSAGE_PARAM_NAMES = frozenset({"message", "msg"})
EXCEPTION_ATTRS = frozenset(
    {"args", "__cause__", "__context__", "__notes__", "__dict__", "detail"}
)
CONTAINER_ATTRS = frozenset({"args", "__notes__", "__dict__", "detail"})
EXCEPTION_NAME_SUFFIXES = ("Error", "Exception", "Warning")
HTTP_CONFIG_KEYWORDS = frozenset({"status_code", "headers"})
BUILTIN_MODULE = "builtins"
MAX_DEPTH = 12
UNSAFE_NODE_TYPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Lambda,
    ast.ClassDef,
)
MUTATING_METHODS = frozenset(
    {
        "append",
        "extend",
        "insert",
        "update",
        "setdefault",
        "add",
        "discard",
        "remove",
        "pop",
        "clear",
        "__setitem__",
        "__set__",
    }
)
BUILTIN_EXCEPTIONS = frozenset(
    {
        "BaseException",
        "BaseExceptionGroup",
        "GeneratorExit",
        "KeyboardInterrupt",
        "SystemExit",
        "Exception",
        "ExceptionGroup",
        "StopAsyncIteration",
        "StopIteration",
        "ArithmeticError",
        "FloatingPointError",
        "OverflowError",
        "ZeroDivisionError",
        "AssertionError",
        "AttributeError",
        "BufferError",
        "EOFError",
        "EnvironmentError",
        "IOError",
        "ImportError",
        "ModuleNotFoundError",
        "LookupError",
        "IndexError",
        "KeyError",
        "MemoryError",
        "NameError",
        "UnboundLocalError",
        "OSError",
        "BlockingIOError",
        "ChildProcessError",
        "ConnectionError",
        "BrokenPipeError",
        "ConnectionAbortedError",
        "ConnectionRefusedError",
        "ConnectionResetError",
        "FileExistsError",
        "FileNotFoundError",
        "InterruptedError",
        "IsADirectoryError",
        "NotADirectoryError",
        "PermissionError",
        "ProcessLookupError",
        "TimeoutError",
        "ReferenceError",
        "RuntimeError",
        "NotImplementedError",
        "RecursionError",
        "SyntaxError",
        "IndentationError",
        "TabError",
        "SystemError",
        "TypeError",
        "ValueError",
        "UnicodeError",
        "UnicodeDecodeError",
        "UnicodeEncodeError",
        "UnicodeTranslateError",
        "Warning",
        "UserWarning",
        "DeprecationWarning",
        "RuntimeWarning",
        "FutureWarning",
        "PendingDeprecationWarning",
        "SyntaxWarning",
        "BytesWarning",
        "ResourceWarning",
        "EncodingWarning",
        "ImportWarning",
        "UnicodeWarning",
    }
)
Binding = tuple[ast.AST | None, str]


@dataclass(frozen=True)
class Symbol:
    """A resolved module-level name."""

    kind: str
    module: str
    name: str
    node: ast.AST | None = None
    external_module: str | None = None


@dataclass
class Module:
    """Parsed source module and its module-level symbol tables."""

    path: Path
    relative: str
    name: str
    tree: ast.Module
    functions: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = field(
        default_factory=lambda: defaultdict(list)
    )
    classes: dict[str, list[ast.ClassDef]] = field(
        default_factory=lambda: defaultdict(list)
    )
    constants: dict[str, list[ast.AST]] = field(
        default_factory=lambda: defaultdict(list)
    )
    import_bindings: dict[str, tuple[int, str | None, str, bool]] = field(
        default_factory=dict
    )
    module_aliases: dict[str, str] = field(default_factory=dict)
    star_imports: bool = False
    ambiguous: set[str] = field(default_factory=set)
    unsupported_classes: set[str] = field(default_factory=set)
    global_bindings: dict[str, list[tuple[ast.AST | None, str]]] = field(
        default_factory=dict
    )
    dynamic_globals: bool = False


@dataclass(frozen=True)
class ExceptionContract:
    """Constructor contract derived from a class's own ``__init__``."""

    kind: str
    param_order: tuple[str, ...] = ()
    keyword_params: frozenset[str] = frozenset()
    message_params: frozenset[str] = frozenset()
    class_message: bool = False


@dataclass(frozen=True)
class Scope:
    """Lexical evaluation scope for one function (or module)."""

    module: Module
    fn: ast.AST | None
    bindings: dict[str, list[Binding]]
    depth: int = 0
    origins: dict[str, Scope] = field(
        default_factory=dict, repr=False, compare=False
    )
    entry_origins: dict[int, Scope] = field(
        default_factory=dict, repr=False, compare=False
    )


@dataclass(frozen=True)
class Violation:
    """A reported message-construction violation."""

    file: str
    line: int
    kind: str
    function: str
    message_expr: str
    unresolved: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "line": self.line,
            "kind": self.kind,
            "function": self.function,
            "message_expr": self.message_expr,
            "unresolved": list(self.unresolved),
        }


@dataclass(frozen=True)
class Site:
    """Source location and violation kind for one check."""

    file: str
    line: int
    kind: str
    function: str

    def violation(
        self, expr: str, unresolved: tuple[str, ...]
    ) -> Violation:
        return Violation(
            file=self.file,
            line=self.line,
            kind=self.kind,
            function=self.function,
            message_expr=expr,
            unresolved=unresolved,
        )


@dataclass
class ScanState:
    """Mutable caches and results shared by one scanner run."""

    root: Path
    modules: dict[str, Module] = field(default_factory=dict)
    by_relative: dict[str, Module] = field(default_factory=dict)
    export_cache: dict[tuple[str, int], Symbol | None] = field(default_factory=dict)
    export_active: set[tuple[str, str]] = field(default_factory=set)
    contract_cache: dict[tuple[str, str], ExceptionContract | None] = field(
        default_factory=dict
    )
    helper_cache: dict[str, set[str]] = field(default_factory=dict)
    helper_work_cache: dict[str, int] = field(default_factory=dict)
    helper_in_progress: set[str] = field(default_factory=set)
    expression_work: int = 0
    expression_nesting: int = 0
    helper_call_depth: int = 0
    exception_return_cache: dict[str, bool] = field(default_factory=dict)
    nonlocal_mutated: set[str] = field(default_factory=set)
    attribute_field_cache: dict[tuple[int, str], object] = field(
        default_factory=dict
    )
    enclosing_class_cache: dict[object, object] = field(
        default_factory=dict
    )
    call_receiver_cache: dict[object, object] = field(
        default_factory=dict
    )
    violations: list[Violation] = field(default_factory=list)
    sites: int = 0

    def report(self, violation: Violation) -> None:
        self.violations.append(violation)


@dataclass(frozen=True)
class ScanResult:
    """Public scan result consumed by tests."""

    root: str
    scanned_files: list[str]
    sites: int
    violations: list[dict[str, Any]]
