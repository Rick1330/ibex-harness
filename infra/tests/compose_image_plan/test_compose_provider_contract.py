"""Contract tests for the podman-compose image-name separator.

The journey plans project-prefixed build images, so a wrong separator names a
different image than the provider builds. These cases compare
``compose_image_plan.separator`` against an independent oracle transcribed from
podman-compose v1.6.0 (``podman_compose.py`` SHA-256
``10df1662477a673dc803c03e89c1bc1fba6c8c091e716fb6c7dd09c0081e1255``):

- ``try_parse_bool`` (lines 553-567)
- ``_parse_x_podman_settings`` (lines 2459-2501): compose ``x-podman`` first,
  then ``PODMAN_COMPOSE_*`` environment keys override it, then a truthy
  ``docker_compose_compat`` fills ``name_separator_compat=True`` only when the
  key is absent (an explicit null is preserved and selects ``_``)
- ``join_name_parts`` (lines 2444-2451): ``try_parse_bool(NAME_SEPARATOR_COMPAT)``
  selects ``-``, anything else selects ``_``
- ``--env-file`` parsing (lines 2941-2946) is a single ``type=str`` value, so
  only the last flag is loaded; lines 2542-2557 overlay that one file's
  ``PODMAN_*`` keys over the process environment (rootless), while a rootful
  transport drops the operator environment. ``dev-tool`` merges all env files
  into one temp file before invoking standalone podman-compose, so the single
  layer passed here is already the merged effective layer.

Every case carries its own expected separator, and both the module and the
independent oracle are asserted against it. Comparing the two only to each other
would let a change made to both slip through.

There is deliberately no ``podman-compose config`` live case: v1.6.0 prints
``compose.merged_yaml`` (line 2659) before ``_parse_x_podman_settings`` (line
2670) and before a build-only service's image name is synthesized in
``normalize_final`` (line 2780), so the rendered output never carries the name
the build would produce. The pinned source above is the observable contract; a
real-binary check needs a fake-engine build harness and is recorded as not
supported here.
"""

from __future__ import annotations

import importlib.util
import pathlib
import unittest

_REPO = pathlib.Path(__file__).resolve().parents[3]
_MODULE = _REPO / "infra/scripts/lib/compose_image_plan.py"
_spec = importlib.util.spec_from_file_location("compose_image_plan", _MODULE)
assert _spec is not None
assert _spec.loader is not None
plan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan)

_KNOWN_KEYS = frozenset(
    {
        "docker_compose_compat",
        "default_net_name_compat",
        "default_net_behavior_compat",
        "name_separator_compat",
        "in_pod",
        "pod_args",
    }
)
_EXCLUDED_ENV = frozenset({"PODMAN_COMPOSE_PROVIDER", "PODMAN_COMPOSE_WARNING_LOGS"})
_STRING_BOOL = {"true": True, "1": True, "false": False, "0": False}


def _try_parse_bool(value):
    """Transcription of podman-compose v1.6.0 ``try_parse_bool``."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return _STRING_BOOL.get(value.lower(), False)
    if isinstance(value, int):
        return value == 1
    return False


def _overlay_known(target: dict, source: dict) -> dict:
    for key, value in source.items():
        if key in _KNOWN_KEYS:
            target[key] = value
    return target


def _provider_settings(doc: dict, environ: dict) -> dict:
    """Transcription of podman-compose v1.6.0 effective ``x-podman`` settings."""
    settings = _overlay_known({}, doc.get("x-podman") or {})
    env = {
        key.removeprefix("PODMAN_COMPOSE_").lower(): value
        for key, value in environ.items()
        if key.startswith("PODMAN_COMPOSE_") and key not in _EXCLUDED_ENV
    }
    _overlay_known(settings, env)
    if settings.get("docker_compose_compat", False):
        settings.setdefault("name_separator_compat", True)
    return settings


def _provider_separator(doc: dict, environ: dict) -> str:
    """Transcription of podman-compose v1.6.0's effective separator."""
    setting = _provider_settings(doc, environ).get("name_separator_compat", False)
    return "-" if _try_parse_bool(setting) else "_"


# (label, compose document, environment, expected separator)
_CONTRACT_CASES = (
    ("default", {}, {}, "_"),
    ("file explicit true", {"x-podman": {"name_separator_compat": True}}, {}, "-"),
    ("file explicit false", {"x-podman": {"name_separator_compat": False}}, {}, "_"),
    ("file explicit null", {"x-podman": {"name_separator_compat": None}}, {}, "_"),
    ("file explicit int one", {"x-podman": {"name_separator_compat": 1}}, {}, "-"),
    ("file explicit int zero", {"x-podman": {"name_separator_compat": 0}}, {}, "_"),
    ("file explicit int two is not true", {"x-podman": {"name_separator_compat": 2}}, {}, "_"),
    (
        "file explicit null is not filled by file aggregate",
        {"x-podman": {"name_separator_compat": None, "docker_compose_compat": True}},
        {},
        "_",
    ),
    (
        "file explicit null is not filled by env aggregate",
        {"x-podman": {"name_separator_compat": None}},
        {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": "true"},
        "_",
    ),
    (
        "env explicit overrides file false",
        {"x-podman": {"name_separator_compat": False}},
        {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "true"},
        "-",
    ),
    (
        "env explicit one overrides file false",
        {"x-podman": {"name_separator_compat": False}},
        {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "1"},
        "-",
    ),
    (
        "env explicit false overrides file true",
        {"x-podman": {"name_separator_compat": True}},
        {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "false"},
        "_",
    ),
    (
        "env explicit empty overrides file true",
        {"x-podman": {"name_separator_compat": True}},
        {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": ""},
        "_",
    ),
    (
        "env unparseable is false",
        {"x-podman": {"name_separator_compat": True}},
        {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "yes"},
        "_",
    ),
    (
        "env value is not stripped",
        {"x-podman": {"name_separator_compat": True}},
        {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": " true "},
        "_",
    ),
    ("aggregate env true", {}, {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": "true"}, "-"),
    (
        "aggregate env false string is truthy",
        {},
        {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": "false"},
        "-",
    ),
    ("aggregate env empty is false", {}, {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": ""}, "_"),
    ("aggregate file one", {"x-podman": {"docker_compose_compat": "1"}}, {}, "-"),
    (
        "aggregate file false string is truthy",
        {"x-podman": {"docker_compose_compat": "false"}},
        {},
        "-",
    ),
    ("aggregate file false bool", {"x-podman": {"docker_compose_compat": False}}, {}, "_"),
    (
        "aggregate does not override explicit false",
        {"x-podman": {"name_separator_compat": False, "docker_compose_compat": True}},
        {},
        "_",
    ),
    (
        "aggregate does not override env explicit zero",
        {"x-podman": {"docker_compose_compat": True}},
        {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "0"},
        "_",
    ),
    (
        "aggregate does not override env explicit empty",
        {"x-podman": {"docker_compose_compat": True}},
        {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": ""},
        "_",
    ),
    (
        "env aggregate does not override file explicit false",
        {"x-podman": {"name_separator_compat": False}},
        {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": "true"},
        "_",
    ),
    (
        "aggregate env empty overrides file aggregate true",
        {"x-podman": {"docker_compose_compat": True}},
        {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": ""},
        "_",
    ),
    (
        "aggregate env overrides file aggregate",
        {"x-podman": {"docker_compose_compat": False}},
        {"PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT": "1"},
        "-",
    ),
)


def _planned_image(file_layers: list[dict], process_environ: dict, rootful: bool) -> str:
    doc = {"services": {"proxy": {"build": {"context": "."}}}}
    environ = plan.provider_environ(file_layers, process_environ, rootful)
    rows = plan.plan(doc, "ibex", False, environ)
    return rows[0]["image"]


class ProviderContractTest(unittest.TestCase):
    def test_matches_provider_oracle(self) -> None:
        for label, doc, environ, expected in _CONTRACT_CASES:
            with self.subTest(label):
                self.assertEqual(plan.separator(False, doc, environ), expected, label)
                self.assertEqual(_provider_separator(doc, environ), expected, label)

    def test_env_file_separator_selects_provider_dash(self) -> None:
        # The profile env file is the only source of the setting here; the
        # planned build image must match the provider oracle's dash name.
        for key in (
            "PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT",
            "PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT",
        ):
            with self.subTest(key=key):
                file_layers = [{"IBEX_EDGE_PORT": "8443", key: "true"}]
                doc = {"services": {"proxy": {"build": {"context": "."}}}}
                environ = plan.provider_environ(file_layers, {}, False)
                self.assertEqual(_planned_image(file_layers, {}, False), "ibex-proxy")
                self.assertEqual(plan.separator(False, doc, environ), _provider_separator(doc, environ))
                self.assertEqual(plan.separator(False, doc, environ), "-")

    def test_rootful_ignores_process_separator_but_honours_env_file(self) -> None:
        process = {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "true"}
        self.assertEqual(_planned_image([{}], process, True), "ibex_proxy")
        self.assertEqual(
            plan.separator(
                False,
                {},
                plan.provider_environ([{}], process, True),
            ),
            _provider_separator({}, {}),
        )
        # An env-file setting still crosses the sudo boundary even when the
        # operator process environment carries a conflicting value.
        self.assertEqual(
            _planned_image(
                [{"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "true"}],
                {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "false"},
                True,
            ),
            "ibex-proxy",
        )
        # Rootless env-file PODMAN_* values override the process environment.
        self.assertEqual(
            _planned_image(
                [{"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "true"}],
                {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "false"},
                False,
            ),
            "ibex-proxy",
        )

    def test_only_the_last_env_file_layer_is_loaded(self) -> None:
        process = {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "false"}
        # The provider contract accepts one effective layer; when given multiple
        # layers it keeps only the last, matching podman-compose's single
        # --env-file flag. dev-tool merges files into that layer before calling
        # both the provider and this planner.
        self.assertEqual(
            _planned_image(
                [{"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "true"}, {}],
                process,
                False,
            ),
            "ibex_proxy",
        )
        # The last layer's key wins over the process environment.
        self.assertEqual(
            _planned_image(
                [{}, {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "true"}],
                process,
                False,
            ),
            "ibex-proxy",
        )
        # Rootful drops the process environment and still sees only the last
        # env file, so an empty trailing layer selects the underscore form.
        self.assertEqual(
            _planned_image(
                [{"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "true"}, {}],
                {},
                True,
            ),
            "ibex_proxy",
        )

    def test_native_provider_always_uses_dash(self) -> None:
        # Docker Compose's native JSON config names images itself; the separator
        # is only consulted for the standalone podman-compose render, so it wins
        # over every explicit and aggregate setting.
        self.assertEqual(plan.separator(True, {}, {}), "-")
        self.assertEqual(
            plan.separator(
                True,
                {"x-podman": {"name_separator_compat": False}},
                {"PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT": "false"},
            ),
            "-",
        )


if __name__ == "__main__":
    unittest.main()
