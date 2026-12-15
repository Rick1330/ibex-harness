"""Exception class detection and constructor contracts."""

from __future__ import annotations

import ast

from .ast_utils import (
    bindings_map,
    function_params,
    iter_scope_nodes,
    keyword_only_param_names,
    parameter_defaults,
    positional_param_names,
    unparse,
)
from .expressions import evaluate
from .models import (
    BUILTIN_EXCEPTIONS,
    BUILTIN_MODULE,
    EXCEPTION_NAME_SUFFIXES,
    MESSAGE_PARAM_NAMES,
    ExceptionContract,
    Module,
    ScanState,
    Scope,
    Site,
    Symbol,
)
from .resolver import (
    callee_symbol,
    external_name_is_exception,
    module_has_name,
    symbol,
)
from .scopes import Bindings, Frame, merge_frames, parents_map, visible_frames

_BUILTIN_BASE_NAMES = BUILTIN_EXCEPTIONS | {
    "Exception",
    "BaseException",
    "HTTPException",
}


def _base_reference_key(base: ast.AST) -> str | None:
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return unparse(base)
    return None


def _base_leaf_name(base: ast.AST) -> str | None:
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    return None


def _base_symbol(
    state: ScanState, module: Module, base: ast.AST
) -> Symbol | None:
    if isinstance(base, ast.Name):
        return symbol(state, module, base.id)
    if isinstance(base, ast.Attribute):
        scope = Scope(module=module, fn=None, bindings={})
        return callee_symbol(state, scope, base)
    return None


def _base_looks_like_exception(base: ast.AST) -> bool:
    name = _base_leaf_name(base)
    if name is None:
        return False
    return name in _BUILTIN_BASE_NAMES or name.endswith(EXCEPTION_NAME_SUFFIXES)


def is_exception_symbol(state: ScanState, symbol_value: Symbol | None) -> bool:
    if symbol_value is None:
        return False
    if symbol_value.kind == "external":
        return external_name_is_exception(symbol_value.name)
    if symbol_value.kind != "class":
        return False
    return class_is_exception(
        state, symbol_value.module, symbol_value.name, set()
    )


def _name_base_is_exception(
    state: ScanState,
    module: Module,
    base_name: str,
    seen: set[str],
) -> bool:
    if base_name in _BUILTIN_BASE_NAMES:
        return True
    base_symbol = symbol(state, module, base_name)
    if base_symbol is None:
        return base_name.endswith(EXCEPTION_NAME_SUFFIXES)
    if base_symbol.kind == "external":
        return external_name_is_exception(base_symbol.name)
    if base_symbol.kind == "class":
        return class_is_exception(
            state, base_symbol.module, base_symbol.name, seen
        )
    return False


def _attribute_base_is_exception(
    state: ScanState,
    module: Module,
    base: ast.Attribute,
    seen: set[str],
) -> bool:
    base_symbol = _base_symbol(state, module, base)
    if base_symbol is not None:
        if base_symbol.kind == "class":
            return class_is_exception(
                state, base_symbol.module, base_symbol.name, seen
            )
        if base_symbol.kind == "external":
            return external_name_is_exception(base_symbol.name)
    return base.attr == "HTTPException" or base.attr.endswith(
        EXCEPTION_NAME_SUFFIXES
    )


def _base_is_exception(
    state: ScanState,
    module: Module,
    base: ast.AST,
    seen: set[str],
) -> bool:
    if isinstance(base, ast.Name):
        return _name_base_is_exception(state, module, base.id, seen)
    if isinstance(base, ast.Attribute):
        return _attribute_base_is_exception(state, module, base, seen)
    return False


def class_is_exception(
    state: ScanState,
    relative: str,
    name: str,
    seen: set[str],
) -> bool:
    key = f"{relative}:{name}"
    if key in seen:
        return False
    seen.add(key)
    module = state.by_relative.get(relative)
    if module is None:
        return False
    classes = module.classes.get(name, [])
    if len(classes) != 1:
        return False
    return any(
        _base_is_exception(state, module, base, seen)
        for base in classes[0].bases
    )


def _own_inits(cls: ast.ClassDef) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [
        item
        for item in cls.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        and item.name == "__init__"
    ]


def _class_scope_nodes(group: list[ast.stmt] | tuple[ast.AST, ...]):
    for node in group:
        if isinstance(node, (ast.ClassDef, ast.Lambda)):
            continue
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        yield from _class_scope_nodes(tuple(ast.iter_child_nodes(node)))


def _abnormal_initializer_function(
    node: ast.AST, direct_inits: list[ast.AST]
) -> bool:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    if node.name == "__new__":
        return True
    if node.name != "__init__":
        return False
    return all(node is not item for item in direct_inits)


def _is_initializer_name(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id in {"__init__", "__new__"}


def _target_mentions_initializer(target: ast.AST) -> bool:
    if _is_initializer_name(target):
        return True
    if isinstance(target, ast.Starred):
        return _target_mentions_initializer(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return any(_target_mentions_initializer(item) for item in target.elts)
    return False


def _initializer_assignment(node: ast.AST) -> bool:
    if isinstance(node, ast.Assign):
        return any(
            _target_mentions_initializer(target) for target in node.targets
        )
    if isinstance(node, ast.AnnAssign):
        return _target_mentions_initializer(node.target)
    return False


def _initializer_is_nonstandard(cls: ast.ClassDef) -> bool:
    direct_inits = _own_inits(cls)
    if len(direct_inits) > 1:
        return True
    for node in _class_scope_nodes(cls.body):
        if _abnormal_initializer_function(node, list(direct_inits)):
            return True
        if _initializer_assignment(node):
            return True
    return False


def _super_is_unshadowed(
    module: Module, own_init: ast.FunctionDef | ast.AsyncFunctionDef
) -> bool:
    if module_has_name(module, "super"):
        return False
    if "super" in function_params(own_init):
        return False
    return not bindings_map(own_init).get("super")


def _is_super_receiver(receiver: ast.AST, allow_super: bool) -> bool:
    if not allow_super:
        return False
    if not isinstance(receiver, ast.Call):
        return False
    if not isinstance(receiver.func, ast.Name):
        return False
    return receiver.func.id == "super"


def _is_base_init_target(
    receiver: ast.AST, bases: set[str], allow_super: bool
) -> bool:
    if _is_super_receiver(receiver, allow_super):
        return True
    if isinstance(receiver, ast.Name):
        return receiver.id in bases | _BUILTIN_BASE_NAMES
    if isinstance(receiver, ast.Attribute):
        return unparse(receiver) in bases
    return False


def _is_base_init_call(
    call: ast.Call, bases: set[str], allow_super: bool
) -> bool:
    if not isinstance(call.func, ast.Attribute):
        return False
    if call.func.attr != "__init__":
        return False
    return _is_base_init_target(call.func.value, bases, allow_super)


def _init_scope_base_calls(
    own_init: ast.FunctionDef | ast.AsyncFunctionDef,
    bases: set[str],
    allow_super: bool,
) -> list[ast.Call]:
    calls: list[ast.Call] = []
    for node in iter_scope_nodes(own_init):
        if isinstance(node, ast.Call) and _is_base_init_call(
            node, bases, allow_super
        ):
            calls.append(node)
    return calls


def _prefix_continues(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Pass)):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        return isinstance(stmt.value.value, str)
    return False


def _prefix_call_for_statement(
    stmt: ast.stmt, bases: set[str], allow_super: bool
) -> ast.Call | None:
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return None
    if _is_base_init_call(stmt.value, bases, allow_super):
        return stmt.value
    return None


def _prefix_base_call(
    own_init: ast.FunctionDef | ast.AsyncFunctionDef,
    bases: set[str],
    allow_super: bool,
) -> ast.Call | None:
    for stmt in own_init.body:
        if _prefix_continues(stmt):
            continue
        return _prefix_call_for_statement(stmt, bases, allow_super)
    return None


def _class_base_init_calls(
    cls: ast.ClassDef,
    own_init: ast.FunctionDef | ast.AsyncFunctionDef,
    module: Module,
) -> list[ast.Call] | None:
    bases = {
        key
        for base in cls.bases
        if (key := _base_reference_key(base)) is not None
    }
    allow_super = _super_is_unshadowed(module, own_init)
    scope_calls = _init_scope_base_calls(own_init, bases, allow_super)
    if not scope_calls:
        return []
    prefix_call = _prefix_base_call(own_init, bases, allow_super)
    if len(scope_calls) != 1 or prefix_call is None:
        return None
    return [prefix_call]


def _is_super_init_call(call: ast.Call) -> bool:
    if not isinstance(call.func, ast.Attribute):
        return False
    return _is_super_receiver(call.func.value, True)


def _is_receiver_arg(arg: ast.AST, receiver: str) -> bool:
    if not isinstance(arg, ast.Name):
        return False
    return arg.id == receiver


def _base_call_args(
    call: ast.Call, receiver: str | None
) -> list[ast.AST]:
    args = list(call.args)
    keywords = [kw.value for kw in call.keywords]
    if _is_super_init_call(call):
        return args + keywords
    if not args:
        return keywords
    if _is_receiver_arg(args[0], receiver or "self"):
        args = args[1:]
    return args + keywords


def _flatten_base_args(
    calls: list[ast.Call], receiver: str | None
) -> list[ast.AST]:
    return [arg for call in calls for arg in _base_call_args(call, receiver)]


def _is_message_parameter(
    arg: ast.AST,
    params: list[str],
    init_bindings: dict[str, list[tuple[ast.AST | None, str]]],
) -> bool:
    if not isinstance(arg, ast.Name):
        return False
    if arg.id not in params:
        return False
    return not init_bindings.get(arg.id)


def _positional_shape(
    own_init: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[str | None, tuple[str, ...]]:
    positional = positional_param_names(own_init)
    receiver = positional[0] if positional else None
    params = tuple(positional[1:]) if receiver is not None else tuple(positional)
    return receiver, params


class _OwnInitContractBuilder:
    """Build a constructor contract from one own ``__init__``."""

    def __init__(
        self,
        state: ScanState,
        module: Module,
        cls: ast.ClassDef,
        own_init: ast.FunctionDef | ast.AsyncFunctionDef,
    ) -> None:
        self.state = state
        self.module = module
        self.cls = cls
        self.own_init = own_init
        self.receiver, self.positional = _positional_shape(own_init)
        self.keyword_only = frozenset(keyword_only_param_names(own_init))
        self.params = [*self.positional, *sorted(self.keyword_only)]
        self.bindings = bindings_map(own_init)
        self.defaults = parameter_defaults(own_init)
        self.message_params: set[str] = set()

    def build(self, base_calls: list[ast.Call]) -> ExceptionContract:
        if not base_calls:
            return ExceptionContract(
                kind="app",
                param_order=self.positional,
                keyword_params=self.keyword_only,
                class_message=True,
            )
        for arg in _flatten_base_args(base_calls, self.receiver):
            self._check_arg(arg)
        return ExceptionContract(
            kind="app",
            param_order=self.positional,
            keyword_params=self.keyword_only,
            message_params=frozenset(self.message_params),
        )

    def _check_arg(self, arg: ast.AST) -> None:
        if _is_message_parameter(arg, self.params, self.bindings):
            self._record_parameter(arg)
            return
        scope = Scope(module=self.module, fn=self.own_init, bindings=self.bindings)
        unresolved = evaluate(self.state, scope, arg)
        if not unresolved:
            return
        site = Site(
            file=self.module.relative,
            line=arg.lineno,
            kind="class_base_init",
            function=self.own_init.name,
        )
        self._report(site, unparse(arg)[:200], tuple(sorted(unresolved)))

    def _record_parameter(self, arg: ast.AST) -> None:
        assert isinstance(arg, ast.Name)
        if arg.id in MESSAGE_PARAM_NAMES:
            self.message_params.add(arg.id)
            self._check_message_default(arg.id)
            return
        site = Site(
            file=self.module.relative,
            line=arg.lineno,
            kind="class_message_contract",
            function=self.own_init.name,
        )
        detail = f"{arg.id}: non-message parameter"
        self._report(site, unparse(arg), (detail,))

    def _class_prefix_bindings(self) -> Bindings:
        own_init = self.own_init
        prefix: list[ast.stmt] = []
        for statement in self.cls.body:
            if statement is own_init:
                break
            prefix.append(statement)
        if not prefix:
            return {}
        synthetic = ast.Module(body=prefix, type_ignores=[])
        raw = bindings_map(synthetic)
        return {name: list(entries) for name, entries in raw.items()}

    def _default_bindings(self) -> Bindings:
        parents = parents_map(self.module.tree)
        cache: dict[ast.AST, Bindings] = {}
        frames = visible_frames(self.module, self.cls, parents, cache)
        selected: list[Frame] = []
        for boundary, bindings in frames:
            if boundary is None:
                continue
            if boundary is self.cls:
                selected.append(
                    (boundary, self._class_prefix_bindings())
                )
            else:
                selected.append((boundary, bindings))
        return merge_frames(selected, include_parameters=True)

    def _check_message_default(self, name: str) -> None:
        default = self.defaults.get(name)
        if default is None:
            return
        scope = Scope(
            module=self.module, fn=None, bindings=self._default_bindings()
        )
        unresolved = evaluate(self.state, scope, default)
        if not unresolved:
            return
        site = Site(
            file=self.module.relative,
            line=default.lineno,
            kind="class_message_default",
            function=self.own_init.name,
        )
        self._report(site, unparse(default)[:200], tuple(sorted(unresolved)))

    def _report(
        self, site: Site, expr: str, unresolved: tuple[str, ...]
    ) -> None:
        self.state.report(site.violation(expr, unresolved))


def _variadic_init(own_init: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    args = own_init.args
    return args.vararg is not None or args.kwarg is not None


def _own_init_contract(
    state: ScanState,
    module: Module,
    cls: ast.ClassDef,
    own_init: ast.FunctionDef | ast.AsyncFunctionDef,
) -> ExceptionContract | None:
    if _variadic_init(own_init):
        return None
    builder = _OwnInitContractBuilder(state, module, cls, own_init)
    base_calls = _class_base_init_calls(cls, own_init, module)
    if base_calls is None:
        return None
    return builder.build(base_calls)


def _builtin_base_contract(base: ast.AST) -> ExceptionContract | None:
    if _base_leaf_name(base) in _BUILTIN_BASE_NAMES:
        return ExceptionContract(kind="app", class_message=True)
    return None


def _external_base_result(
    base_symbol: Symbol,
) -> tuple[bool, ExceptionContract | None]:
    if not external_name_is_exception(base_symbol.name):
        return False, None
    if base_symbol.external_module == BUILTIN_MODULE or base_symbol.name in {
        "Exception",
        "BaseException",
        "HTTPException",
    }:
        return True, ExceptionContract(kind="app", class_message=True)
    return True, None


def _inherit_contract(contract: ExceptionContract) -> ExceptionContract:
    return ExceptionContract(
        kind="app",
        param_order=contract.param_order,
        keyword_params=contract.keyword_params,
        message_params=contract.message_params,
        class_message=contract.class_message,
    )


def _base_contract_result(
    state: ScanState,
    module: Module,
    base: ast.AST,
    seen: set[str],
) -> tuple[bool, ExceptionContract | None]:
    if not isinstance(base, (ast.Name, ast.Attribute)):
        return False, None
    base_symbol = _base_symbol(state, module, base)
    if base_symbol is not None:
        if base_symbol.kind == "class":
            base_contract = class_contract(
                state, base_symbol.module, base_symbol.name, seen
            )
            if base_contract is None:
                return True, None
            return True, _inherit_contract(base_contract)
        if base_symbol.kind == "external":
            return _external_base_result(base_symbol)
    builtin = _builtin_base_contract(base)
    if builtin is not None:
        return True, builtin
    if _base_looks_like_exception(base):
        return True, None
    return False, None


def _inherited_contract(
    state: ScanState,
    module: Module,
    cls: ast.ClassDef,
    seen: set[str],
) -> ExceptionContract | None:
    if not cls.bases:
        return ExceptionContract(kind="app", class_message=True)
    if len(cls.bases) != 1:
        return None
    matched, contract = _base_contract_result(
        state, module, cls.bases[0], seen
    )
    return contract if matched else None


def _verified_init_call(
    state: ScanState,
    module: Module,
    cls: ast.ClassDef,
    fn_node: tuple[ast.AST, ast.Call],
) -> bool:
    fn, node = fn_node
    if not any(item is fn for item in cls.body):
        return False
    if _initializer_is_nonstandard(cls):
        return False
    if not class_is_exception(state, module.relative, cls.name, set()):
        return False
    calls = _class_base_init_calls(cls, fn, module)  # type: ignore[arg-type]
    if calls is None:
        return False
    if len(calls) != 1:
        return False
    return calls[0] is node


def is_verified_own_init_base_call(
    state: ScanState,
    module: Module,
    fn: ast.AST | None,
    node: ast.Call,
) -> bool:
    if fn is None:
        return False
    if getattr(fn, "name", None) != "__init__":
        return False
    for classes in module.classes.values():
        for cls in classes:
            if _verified_init_call(state, module, cls, (fn, node)):
                return True
    return False


def _contract_for_class(
    state: ScanState,
    module: Module,
    cls: ast.ClassDef,
    seen: set[str],
) -> ExceptionContract | None:
    own_inits = _own_inits(cls)
    if _initializer_is_nonstandard(cls):
        return None
    if own_inits:
        return _own_init_contract(state, module, cls, own_inits[0])
    return _inherited_contract(state, module, cls, seen)


def _compute_class_contract(
    state: ScanState, relative: str, name: str, seen: set[str]
) -> ExceptionContract | None:
    module = state.by_relative.get(relative)
    if module is None:
        return None
    if name in module.unsupported_classes:
        state.contract_cache[(relative, name)] = None
        return None
    classes = module.classes.get(name, [])
    if len(classes) != 1:
        return None
    result = _contract_for_class(state, module, classes[0], seen)
    state.contract_cache[(relative, name)] = result
    return result


def class_contract(
    state: ScanState,
    relative: str,
    name: str,
    seen: set[str] | None = None,
) -> ExceptionContract | None:
    if seen is None:
        seen = set()
    key = f"{relative}:{name}"
    if key in seen:
        return None
    seen.add(key)
    cache_key = (relative, name)
    if cache_key in state.contract_cache:
        return state.contract_cache[cache_key]
    return _compute_class_contract(state, relative, name, seen)
