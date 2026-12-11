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

from typing import Any, Mapping

def _parse_bool(value: Any) -> bool:
    """Mirror podman-compose's try_parse_bool: only true/1 and false/0 parse.

    A value the provider cannot parse is treated as false, which selects the
    underscore separator, exactly as podman-compose's truthiness check does.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1"):
            return True
        if low in ("false", "0"):
            return False
    return False


def separator(native: bool, doc: Mapping[str, Any], environ: Mapping[str, str]) -> str:
    """Return the separator the selected provider uses for build images."""
    if native:
        return "-"
    podman = doc.get("x-podman") or {}
    env_explicit = environ.get("PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT")
    if env_explicit is not None:
        return "-" if _parse_bool(env_explicit) else "_"
    file_explicit = podman.get("name_separator_compat")
    if file_explicit is not None:
        return "-" if _parse_bool(file_explicit) else "_"
    env_aggregate = environ.get("PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT")
    if env_aggregate is not None:
        # podman-compose applies a raw truthiness test to the aggregate switch;
        # any non-empty string (including "false" or "0") enables compatibility.
        return "-" if env_aggregate else "_"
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
