#!/usr/bin/env python3
"""w85-render-check.py — safety proof for an isolated v1-single-node run.

`infra/scripts/w85-tenancy-profile.sh` renders the v1 profile twice with the same
Compose project name: once from the shipped file alone, once with a generated
overlay that displaces the internal network name and every path that would
otherwise mount operator material. This script proves, from the rendered JSON
only, that:

  * the project name is the run's own, and no network keeps the shipped name;
  * every file secret resolves inside the run's directory and exists;
  * every declared volume carries the run's project prefix (a Compose volume is
    project-scoped; a global one would be shared with the operator's profile);
  * no service pins a fixed container name, and every service either joins the
    one `internal` network or shares `edge`'s namespace, which is on it;
  * no bind source or secret file resolves into the repository's own secret,
    bootstrap or pgBackRest directories; and
  * comparing the two renders, the *only* differences are the network name, the
    ten secret files and the two operator-material bind sources.

It never prints a path it cannot attribute, and never prints file contents. It
reads JSON produced by `compose config`; it never talks to the engine, so it
creates, starts and removes nothing.

Exit status is 0 when every check passes, 1 when any check fails, 2 on a usage
error. Findings are printed one per line, prefixed `render check: FAILED:`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

# The ten file secrets the profile declares. Kept here rather than read from the
# Compose file on purpose: a Compose file that stops declaring one must fail the
# check, not silently shrink the set it validates.
SECRET_KEYS = (
    "auth.crt",
    "auth.key",
    "ca.crt",
    "edge.crt",
    "edge.key",
    "jwt_private.pem",
    "jwt_public.pem",
    "policy_private.pem",
    "policy_public_keys.json",
    "redis.conf",
)

NETWORK_TARGET = "internal"


def under(path: str, root: str) -> bool:
    """True when PATH is ROOT or lies inside it, after resolving both."""
    path = os.path.realpath(path)
    root = os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def is_absolute(path: str) -> bool:
    return bool(path) and path.startswith("/")


def load(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def first_difference(left, right, path: str = "") -> str | None:
    """Return the path of the first difference between two JSON values."""
    if type(left) is not type(right):
        return path or "<root>"
    if isinstance(left, dict):
        for key in sorted(set(left) | set(right)):
            child = f"{path}.{key}" if path else key
            if key not in left or key not in right:
                return child
            found = first_difference(left[key], right[key], child)
            if found is not None:
                return found
        return None
    if isinstance(left, list):
        if len(left) != len(right):
            return path or "<root>"
        for index, (litem, ritem) in enumerate(zip(left, right)):
            found = first_difference(litem, ritem, f"{path}[{index}]")
            if found is not None:
                return found
        return None
    return None if left == right else (path or "<root>")


def check_no_shipped_network(render: dict, args, problems: list[str]) -> None:
    """Every network must be this run's, by name.

    `down -v` removes networks by the names the rendered model declares, so a
    foreign name is a blast-radius problem even when it is not the shipped one:
    it could name another run's network. The rule mirrors the volume rule.
    """
    for key, network in (render.get("networks") or {}).items():
        name = network.get("name") or key
        if name == args.shipped_network:
            problems.append(
                f"network '{key}' renders the shipped name '{args.shipped_network}'; "
                "a second project on that bridge can resolve the operator's services"
            )
        elif name != args.network and not name.startswith((args.project + "-", args.project + "_")):
            problems.append(
                f"network '{key}' renders '{name}', which belongs to neither this run nor its project"
            )
        if network.get("external"):
            problems.append(f"network '{key}' is external; the run must own its network")


def check_secrets(render: dict, args, problems: list[str]) -> None:
    secrets = render.get("secrets") or {}
    for key in SECRET_KEYS:
        entry = secrets.get(key)
        if entry is None:
            problems.append(f"secret '{key}' is not rendered")
            continue
        path = entry.get("file")
        if not path:
            problems.append(f"secret '{key}' has no file source")
            continue
        if not is_absolute(path):
            problems.append(f"secret '{key}' source is not absolute: {path}")
            continue
        if not under(path, args.secrets_dir):
            problems.append(f"secret '{key}' source is outside the run directory: {path}")
        elif not args.skip_secret_existence and not os.path.isfile(path):
            problems.append(f"secret '{key}' source does not exist: {path}")
        if os.path.basename(path) != key:
            problems.append(
                f"secret '{key}' is sourced from '{os.path.basename(path)}'; "
                "each secret must come from its own file"
            )
        if under(path, args.repo_secrets_dir):
            problems.append(f"secret '{key}' still resolves into the repository: {path}")


def check_volumes(render: dict, project: str, problems: list[str]) -> None:
    volume_prefix = project + "_"
    for key, volume in (render.get("volumes") or {}).items():
        if volume.get("external"):
            problems.append(f"volume '{key}' is external; the run must own its volumes")
            continue
        name = volume.get("name") or key
        if not name.startswith(volume_prefix):
            problems.append(
                f"volume '{key}' resolves to '{name}', which is not scoped to project '{project}'"
            )


def check_services(render: dict, problems: list[str]) -> None:
    services = render.get("services") or {}
    if not services:
        problems.append("the render declares no services")
        return
    for name, service in services.items():
        if service.get("container_name"):
            problems.append(
                f"service '{name}' pins container_name '{service['container_name']}'; "
                "a fixed name collides with another project"
            )
        mode = service.get("network_mode")
        attached = service.get("networks")
        if mode:
            if mode != "service:edge":
                problems.append(f"service '{name}' uses network_mode '{mode}'")
            if attached:
                problems.append(f"service '{name}' declares both network_mode and networks")
            continue
        if not attached:
            problems.append(
                f"service '{name}' declares no networks, so it would join the implicit default network"
            )
            continue
        if set(attached) != {NETWORK_TARGET}:
            problems.append(
                f"service '{name}' joins {sorted(attached)}, expected only '{NETWORK_TARGET}'"
            )
    edge = services.get("edge")
    if edge is None:
        problems.append("the render has no 'edge' service")
    elif NETWORK_TARGET not in (edge.get("networks") or {}):
        problems.append(
            "'edge' does not join the internal network, so network_mode: service:edge leaves its "
            "clients unattached"
        )


def bind_mounts(render: dict):
    for service_name, service in (render.get("services") or {}).items():
        for volume in service.get("volumes") or []:
            if volume.get("type") == "bind":
                yield service_name, volume


def check_binds(render: dict, args, problems: list[str]) -> None:
    forbidden = {
        "the repository secrets directory": args.repo_secrets_dir,
        "the profile bootstrap directory": args.repo_bootstrap_dir,
        "the repository pgBackRest directory": args.repo_pgbackrest_dir,
    }
    targets = {}
    for service_name, volume in bind_mounts(render):
        source = volume.get("source") or ""
        target = volume.get("target") or ""
        targets[target] = (service_name, source)
        for label, root in forbidden.items():
            if under(source, root):
                problems.append(
                    f"service '{service_name}' bind-mounts {label}: {source} -> {target}"
                )
    for target, expected, label in (
        ("/run/ibex", args.bootstrap_dir, "bootstrap credential directory"),
        ("/etc/pgbackrest", args.pgbackrest_dir, "pgBackRest configuration directory"),
    ):
        found = targets.get(target)
        if found is None:
            problems.append(f"no service bind-mounts the {label} at {target}")
            continue
        service_name, source = found
        if os.path.realpath(source) != os.path.realpath(expected):
            problems.append(
                f"service '{service_name}' mounts {source} at {target}, expected the run's {expected}"
            )
    caddy = targets.get("/etc/caddy/Caddyfile")
    if caddy is None:
        problems.append("the Caddyfile bind is missing from the render")
    elif not under(caddy[1], args.repo_profile_dir):
        problems.append(
            f"the Caddyfile bind source {caddy[1]} is not the repository's committed file"
        )


def check_against_base(base: dict, render: dict, args, problems: list[str]) -> None:
    # Premise checks: without these the "only these changed" proof would compare
    # two renders that already share a defect.
    base_network = ((base.get("networks") or {}).get("internal") or {}).get("name")
    if base_network != args.shipped_network:
        problems.append(
            f"the shipped render does not use '{args.shipped_network}' (got {base_network}); "
            "the overlay's premise no longer holds"
        )
    for key in SECRET_KEYS:
        base_file = ((base.get("secrets") or {}).get(key) or {}).get("file")
        if not base_file or not under(base_file, args.repo_secrets_dir):
            problems.append(
                f"the shipped render does not take secret '{key}' from the repository: {base_file}"
            )

    if set((base.get("services") or {})) != set((render.get("services") or {})):
        problems.append("the overlay changes the set of services")

    normalised = json.loads(json.dumps(render))

    # The network name: the one field the overlay exists to change. A render
    # that dropped the network entirely is already reported above, so the
    # normalisation only runs when both sides have it.
    base_networks = base.get("networks") or {}
    render_networks = normalised.setdefault("networks", {})
    if NETWORK_TARGET in base_networks and NETWORK_TARGET in render_networks:
        render_networks[NETWORK_TARGET]["name"] = base_networks[NETWORK_TARGET].get("name")

    # The ten secret files. A missing entry is already a finding; restoring it
    # from the base here keeps the structural diff from reporting it twice.
    render_secrets = normalised.setdefault("secrets", {})
    for key in SECRET_KEYS:
        base_entry = (base.get("secrets") or {}).get(key)
        if base_entry is None:
            continue
        render_secrets.setdefault(key, {})["file"] = base_entry.get("file")

    # The two operator-material binds, matched by target so a reordering fails.
    render_services = normalised.setdefault("services", {})
    base_services = base.get("services") or {}
    for service_name, target in (("postgres", "/etc/pgbackrest"), ("bootstrap", "/run/ibex")):
        if service_name not in base_services or service_name not in render_services:
            continue
        base_volumes = base_services[service_name].get("volumes") or []
        render_volumes = render_services[service_name].get("volumes") or []
        if len(base_volumes) != len(render_volumes):
            problems.append(
                f"service '{service_name}' changes its mount count "
                f"({len(base_volumes)} -> {len(render_volumes)})"
            )
            continue
        for base_volume, render_volume in zip(base_volumes, render_volumes):
            if base_volume.get("target") != render_volume.get("target"):
                problems.append(
                    f"service '{service_name}' changes mount targets "
                    f"({base_volume.get('target')} -> {render_volume.get('target')})"
                )
                break
            if render_volume.get("target") == target:
                render_volume["source"] = base_volume.get("source")

    difference = first_difference(base, normalised)
    if difference is not None:
        problems.append(
            f"the overlay changes '{difference}', which is not a run-isolation field"
        )


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Validate the rendered configuration of an isolated v1-single-node run.",
    )
    parser.add_argument("--render", required=True, help="rendered JSON, overlay applied")
    parser.add_argument("--base", help="rendered JSON of the shipped file alone")
    parser.add_argument("--project", required=True)
    parser.add_argument("--network", required=True)
    parser.add_argument("--run-root", required=True)
    parser.add_argument("--secrets-dir", required=True)
    parser.add_argument("--bootstrap-dir", required=True)
    parser.add_argument("--pgbackrest-dir", required=True)
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--shipped-project", required=True)
    parser.add_argument("--shipped-network", required=True)
    parser.add_argument(
        "--skip-secret-existence",
        action="store_true",
        help="teardown mode: validate identity and paths, not the files about to be removed",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    profile_dir = os.path.join(args.repo_root, "infra", "compose", "v1-single-node")
    args.repo_profile_dir = profile_dir
    args.repo_secrets_dir = os.path.join(profile_dir, "secrets")
    args.repo_bootstrap_dir = os.path.join(profile_dir, "bootstrap")
    args.repo_pgbackrest_dir = os.path.join(args.repo_root, "infra", "backup", "pgbackrest")

    try:
        render = load(args.render)
        base = load(args.base) if args.base else None
    except (OSError, json.JSONDecodeError) as error:
        print(f"render check: FAILED: cannot read a render: {error}", file=sys.stderr)
        return 1

    problems: list[str] = []

    if render.get("name") != args.project:
        problems.append(
            f"project name is {render.get('name')!r}, expected {args.project!r}"
        )
    if args.project == args.shipped_project:
        problems.append("the run must not reuse the shipped project name")
    internal = (render.get("networks") or {}).get(NETWORK_TARGET) or {}
    if internal.get("name") != args.network:
        problems.append(
            f"network 'internal' is {internal.get('name')!r}, expected {args.network!r}"
        )

    check_no_shipped_network(render, args, problems)
    check_secrets(render, args, problems)
    check_volumes(render, args.project, problems)
    check_services(render, problems)
    check_binds(render, args, problems)
    if base is not None:
        check_against_base(base, render, args, problems)

    if problems:
        for problem in problems:
            print(f"render check: FAILED: {problem}", file=sys.stderr)
        return 1
    checked = 1 if base is None else 2
    print(
        f"render check: OK ({checked} render(s), project {args.project}, network {args.network})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
