"""Static guards: the probe has no lifecycle verb and no shell-out surface."""

from __future__ import annotations

import ast
import unittest

from support_env import PROBES

LIFECYCLE_VERBS = frozenset(
    {
        "start",
        "stop",
        "restart",
        "backup",
        "restore",
        "reconcile",
        "recover",
        "arbitrate",
        "launch",
        "teardown",
        "destroy",
        "provision",
        "migrate",
        "bootstrap",
    }
)


def _defined_names(tree: ast.AST) -> list[str]:
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names.extend(_assigned_names(node))
    return names


def _assigned_names(node: ast.Assign) -> list[str]:
    names: list[str] = []
    for target in node.targets:
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, ast.Attribute):
            names.append(target.attr)
    return names


def _lifecycle_overlap(candidate: str, verbs: frozenset[str]) -> set[str]:
    segments = {segment for segment in candidate.lower().split("_") if segment}
    return verbs.intersection(segments)


def _calls(tree: ast.AST) -> list[ast.Call]:
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call)]


def _assert_plain_process_call(case: unittest.TestCase, name: str, call: ast.Call) -> None:
    if isinstance(call.func, ast.Attribute):
        _assert_plain_attribute_call(case, name, call)
    if isinstance(call.func, ast.Name):
        case.assertNotIn(call.func.id, {"Popen"})


def _assert_plain_attribute_call(case: unittest.TestCase, name: str, call: ast.Call) -> None:
    owner = call.func.value
    if isinstance(owner, ast.Name):
        _assert_named_owner(case, name, call, owner.id)


def _assert_named_owner(case: unittest.TestCase, name: str, call: ast.Call, owner: str) -> None:
    attribute = call.func.attr
    if owner == "subprocess":
        _assert_subprocess_call(case, name, call, attribute)
    elif owner == "os":
        case.assertNotIn(attribute, {"system", "popen"})


def _assert_subprocess_call(case: unittest.TestCase, name: str, call: ast.Call, attribute: str) -> None:
    case.assertEqual(attribute, "run", f"{name} calls subprocess.{attribute}")
    case.assertFalse(
        any(keyword.arg == "shell" for keyword in call.keywords),
        f"{name} calls subprocess.run with a shell keyword",
    )


class GuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.modules = sorted(PROBES.glob("*.py"))
        self.sources = {path.name: path.read_text(encoding="utf-8") for path in self.modules}

    def test_no_lifecycle_verb_in_a_definition_or_assignment(self):
        for name, source in self.sources.items():
            for candidate in _defined_names(ast.parse(source)):
                overlap = _lifecycle_overlap(candidate, LIFECYCLE_VERBS)
                self.assertFalse(overlap, f"{name}:{candidate} contains a lifecycle verb {sorted(overlap)}")

    def test_subprocess_calls_are_plain_run_only(self):
        for name, source in self.sources.items():
            for call in _calls(ast.parse(source)):
                _assert_plain_process_call(self, name, call)


if __name__ == "__main__":
    unittest.main()
