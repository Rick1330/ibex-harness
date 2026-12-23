"""Unit tests for infra/scripts/lib/compose_image_plan.py.

The journey builds project-prefixed images, so a wrong separator plans a
different name than podman-compose builds. These cases pin the provider's
precedence directly, with no provider or YAML dependency.
"""

from __future__ import annotations

import importlib.util
import pathlib
import unittest

_MODULE = pathlib.Path(__file__).resolve().parents[3] / "infra/scripts/lib/compose_image_plan.py"
_spec = importlib.util.spec_from_file_location("compose_image_plan", _MODULE)
assert _spec is not None
assert _spec.loader is not None
plan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan)


class SeparatorTest(unittest.TestCase):
    def test_native_json_uses_dash(self) -> None:
        self.assertEqual(plan.separator(True, {}, {}), "-")

    def test_env_explicit_overrides_xpodman_false(self) -> None:
        doc = {"x-podman": {"name_separator_compat": False}}
        self.assertEqual(
            plan.separator(False, doc, {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "true"}),
            "-",
        )

    def test_env_explicit_false_overrides_xpodman_true(self) -> None:
        doc = {"x-podman": {"name_separator_compat": True}}
        self.assertEqual(
            plan.separator(False, doc, {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "false"}),
            "_",
        )

    def test_unparseable_env_is_false_like_podman_compose(self) -> None:
        doc = {"x-podman": {"name_separator_compat": True}}
        self.assertEqual(
            plan.separator(False, doc, {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "yes"}),
            "_",
        )

    def test_xpodman_explicit_used_when_env_absent(self) -> None:
        self.assertEqual(
            plan.separator(False, {"x-podman": {"name_separator_compat": True}}, {}), "-"
        )
        self.assertEqual(
            plan.separator(False, {"x-podman": {"name_separator_compat": False}}, {}), "_"
        )

    def test_aggregate_env_enables_dash(self) -> None:
        self.assertEqual(
            plan.separator(False, {}, {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": "true"}),
            "-",
        )

    def test_aggregate_env_nonempty_false_string_is_truthy(self) -> None:
        self.assertEqual(
            plan.separator(False, {}, {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": "false"}),
            "-",
        )

    def test_aggregate_env_empty_is_underscore(self) -> None:
        self.assertEqual(
            plan.separator(False, {}, {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": ""}), "_"
        )

    def test_aggregate_xpodman_enables_dash(self) -> None:
        self.assertEqual(
            plan.separator(False, {"x-podman": {"docker_compose_compat": "1"}}, {}), "-"
        )

    def test_default_is_underscore(self) -> None:
        self.assertEqual(plan.separator(False, {}, {}), "_")


class PlanTest(unittest.TestCase):
    def test_build_service_uses_project_prefix(self) -> None:
        rows = plan.plan({"services": {"web": {"build": "."}}}, "p", False, {})
        self.assertEqual(rows, [{"name": "web", "image": "p_web", "build": True}])

    def test_explicit_image_wins(self) -> None:
        rows = plan.plan(
            {"services": {"web": {"build": ".", "image": "img:tag"}}}, "p", False, {}
        )
        self.assertEqual(rows[0]["image"], "img:tag")

    def test_non_build_without_image_is_empty(self) -> None:
        rows = plan.plan({"services": {"x": {}}}, "p", False, {})
        self.assertEqual(rows, [{"name": "x", "image": "", "build": False}])

    def test_native_uses_dash(self) -> None:
        rows = plan.plan({"services": {"web": {"build": "."}}}, "p", True, {})
        self.assertEqual(rows[0]["image"], "p-web")


if __name__ == "__main__":
    unittest.main()
