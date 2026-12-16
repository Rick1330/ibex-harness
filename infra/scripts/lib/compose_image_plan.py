"""Compose image-name decisions shared by dev-tool and its tests.

Standalone podman-compose uses a provider-specific separator for
project-prefixed build images. The effective value is, in order:

1. the explicit ``PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT`` environment value;
2. the explicit ``x-podman.name_separator_compat`` compose field;
3. the aggregate ``PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT`` environment value,
   then the aggregate ``x-podman.docker_compose_compat`` field (``-``);
4. the standalone default ``_``.

Docker Compose's native JSON config already names images with ``-``; the
separator is only consulted for the non-native podman-compose render.

The ``name_separator_compat`` knob (and ``x-podman`` handling of it) exists
from podman-compose 1.3.0. Releases before that always join with ``_`` and
ignore both switches, so the pinned provider must be >= 1.3.0 for this plan to
name the same image the build produces.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

PROVIDER_ENV_KEYS = (
    "PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT",
    "PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT",
)


def _merge_provider_keys(target: dict[str, str], source: Mapping[str, str]) -> None:
    target.update({key: source[key] for key in PROVIDER_ENV_KEYS if key in source})


def provider_environ(
    env_file_layers: Iterable[Mapping[str, str]],
    process_environ: Mapping[str, str],
    rootful: bool,
) -> dict[str, str]:
    """Return the naming variables the selected provider actually sees.

    ``--env-file`` values are applied in argument order, so a later file wins.
    A rootless provider inherits the operator process environment, which
    overrides every env file; a rootful ``sudo -n podman`` transport drops the
    operator environment, leaving only the env-file values. Only the two
    compatibility variables are returned, never arbitrary environment values.
    """
    effective: dict[str, str] = {}
    for layer in env_file_layers:
        _merge_provider_keys(effective, layer)
    if not rootful:
        _merge_provider_keys(effective, process_environ)
    return effective


def _parse_bool(value: Any) -> bool:
    """Mirror podman-compose v1.6.0 ``try_parse_bool`` exactly.

    Only ``true``/``1`` and ``false``/``0`` parse; the string is lowercased but
    not stripped, and an int counts only when it is exactly 1 or 0. Anything the
    provider cannot parse is falsy, which selects the underscore separator.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.lower()
        if low in ("true", "1"):
            return True
        if low in ("false", "0"):
            return False
    if isinstance(value, int):
        return value == 1
    return False


def separator(native: bool, doc: Mapping[str, Any], environ: Mapping[str, str]) -> str:
    """Return the separator the selected provider uses for build images."""
    if native:
        return "-"
    podman = doc.get("x-podman") or {}
    # Presence, not non-null: podman-compose records an explicit null and then
    # refuses to fill it from the aggregate switch, so a present null selects
    # the underscore separator instead of falling through.
    if "PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT" in environ:
        return "-" if _parse_bool(environ["PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT"]) else "_"
    if "name_separator_compat" in podman:
        return "-" if _parse_bool(podman["name_separator_compat"]) else "_"
    if "PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT" in environ:
        # podman-compose applies a raw truthiness test to the aggregate switch;
        # any non-empty string (including "false" or "0") enables compatibility.
        return "-" if environ["PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT"] else "_"
    return "-" if podman.get("docker_compose_compat") else "_"


def plan(
    doc: Mapping[str, Any],
    project: str,
    native: bool,
    environ: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Return one row per compose service with the image name the provider builds."""
    sep = separator(native, doc, environ)
    rows: list[dict[str, Any]] = []
    for name, svc in sorted((doc.get("services") or {}).items()):
        service = svc or {}
        build = "build" in service
        image = service.get("image") or (f"{project}{sep}{name}" if build else "")
        rows.append({"name": name, "image": image, "build": build})
    return rows
