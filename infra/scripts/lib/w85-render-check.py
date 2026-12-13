#!/usr/bin/env python3
"""w85-render-check.py — safety proof for an isolated v1-single-node run.

`infra/scripts/w85-tenancy-profile.sh` renders the v1 profile twice with the same
Compose project name: once from the shipped file alone, once with a generated
overlay that displaces the internal network name and every path that would
otherwise mount operator material. This script proves, from the rendered JSON
only, that:

  * the project name is the run's own, and no network keeps the shipped name or
    a name that belongs to another project;
  * every file secret is sourced from exactly its own file in the run's
    secrets directory, and exists (teardown mode checks the path only);
  * the declared volumes are exactly the profile's four, each named
    `<project>_<volume>`: `down -v` deletes the volumes this render names, so a
    renamed key would remove the wrong data or none;
  * the Caddyfile mounted at its container path is the run's own copy, and that
    copy is a private inode holding exactly the committed bytes (so `:Z`
    relabels run-owned material, never the operator's shared file);
  * no service pins a fixed container name, and every service either joins the
    one `internal` network or shares `edge`'s namespace, which is on it;
  * no bind source or secret file resolves into the repository's own secret,
    bootstrap or pgBackRest directories; and
  * comparing the two renders, the *only* differences are the network name, the
    ten secret files and the three bind sources (pgBackRest, bootstrap,
    Caddyfile).

It never prints a path derived from the secret map, and never prints file
contents: a finding names the secret key, not where an unexpected source points.
It reads JSON produced by `compose config`; it never talks to the engine, so it
creates, starts and removes nothing.

Exit status is 0 when every check passes, 1 when any check fails, 2 on a usage
error. Findings are printed one per line, prefixed `render check: FAILED:`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

# The ten file names the profile mounts as secrets. They are public names, not
# values, and they are kept here rather than read from the Compose file on
# purpose: a Compose file that stops declaring one must fail the check, not
# silently shrink the set it validates.
PROFILE_FILE_NAMES = (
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
ROOT_LABEL = "<root>"

# The four named volumes the profile declares. The set is a contract, not a
# reading of the Compose file: `down -v` deletes the volumes this render names,
# so a key that was renamed (even to another name with the same project prefix)
# leaves the volume the stack filled behind and removes another.
PROFILE_VOLUME_KEYS = (
    "postgres-data",
    "redis-data",
    "tei-cache",
    "objectstore-data",
)

# The two mounts that would take operator material if the overlay did not
# replace them, keyed by service and container path. The pair matters: the
# check below requires the mount on this service, so another service binding
# the expected directory elsewhere cannot stand in for it.
PG_BACKREST_TARGET = "/etc/pgbackrest"
BOOTSTRAP_TARGET = "/run/ibex"

MATERIAL_BINDS = (("postgres", PG_BACKREST_TARGET), ("bootstrap", BOOTSTRAP_TARGET))

MATERIAL_BIND_LABELS = {
    PG_BACKREST_TARGET: "pgBackRest configuration directory",
    BOOTSTRAP_TARGET: "bootstrap credential directory",
}

# The edge service's Caddyfile. The shipped file mounts the repository's own copy
# with `:Z`, which relabels it on an enforcing SELinux host; the overlay mounts a
# run-local byte-identical copy instead. The pair is an allowed difference from
# the base render, like the two material binds.
CADDY_SERVICE = "edge"
CADDY_TARGET = "/etc/caddy/Caddyfile"
CADDY_DIR = "caddy"
CADDY_FILE = "Caddyfile"

ALLOWED_BINDS = MATERIAL_BINDS + ((CADDY_SERVICE, CADDY_TARGET),)


def material_bind_dir(target: str, args) -> str:
    """Return the run directory the material mount at TARGET must resolve to."""
    if target == PG_BACKREST_TARGET:
        return args.pgbackrest_dir
    return args.bootstrap_dir


def under(path: str, root: str) -> bool:
    """True when PATH is ROOT or lies inside it, after resolving both."""
    path = os.path.realpath(path)
    root = os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def mapping(value) -> dict:
    """VALUE when it is a JSON object, otherwise an empty one."""
    return value if isinstance(value, dict) else {}


def sequence(value) -> list:
    """VALUE when it is a JSON array, otherwise an empty one."""
    return value if isinstance(value, list) else []


def is_absolute(path: str) -> bool:
    return bool(path) and path.startswith("/")


def has_absolute_source(source: str) -> bool:
    """True when SOURCE is a non-empty absolute path.

    An empty source must not reach `under()`: realpath("") is the working
    directory, which would make the answer depend on where teardown ran.
    """
    if not source:
        return False
    return is_absolute(source)


def load(path: str) -> dict:
    # The path is the operator's own command-line argument, to a local analysis
    # tool that reads only the two files it was told to read.
    with open(path, "r", encoding="utf-8") as handle:  # NOSONAR(S8707)
        return json.load(handle)


def first_difference(left, right, path: str = "") -> str | None:
    """Return the path of the first difference between two JSON values."""
    if type(left) is not type(right):
        return path or ROOT_LABEL
    if isinstance(left, dict):
        return first_dict_difference(left, right, path)
    if isinstance(left, list):
        return first_list_difference(left, right, path)
    return None if left == right else (path or ROOT_LABEL)


def first_dict_difference(left: dict, right: dict, path: str) -> str | None:
    for key in sorted(set(left) | set(right)):
        child = f"{path}.{key}" if path else key
        if key not in left or key not in right:
            return child
        found = first_difference(left[key], right[key], child)
        if found is not None:
            return found
    return None


def first_list_difference(left: list, right: list, path: str) -> str | None:
    if len(left) != len(right):
        return path or ROOT_LABEL
    for index, (left_item, right_item) in enumerate(zip(left, right)):
        found = first_difference(left_item, right_item, f"{path}[{index}]")
        if found is not None:
            return found
    return None


def own_network(name: str, args) -> bool:
    """True when NAME is this run's network or belongs to its project."""
    return name == args.network or name.startswith((args.project + "-", args.project + "_"))


def check_network(key: str, network: dict, args, problems: list[str]) -> None:
    name = network.get("name") or key
    if name == args.shipped_network:
        problems.append(
            f"network '{key}' renders the shipped network name; "
            "a second project on that bridge can resolve the operator's services"
        )
    elif not own_network(name, args):
        problems.append(
            f"network '{key}' renders a name that belongs to neither this run nor its project"
        )
    if network.get("external"):
        problems.append(f"network '{key}' is external; the run must own its network")


def check_networks(render: dict, args, problems: list[str]) -> None:
    for key, network in mapping(render.get("networks")).items():
        check_network(key, network, args, problems)


def check_secret_path(name: str, path: str, args, problems: list[str]) -> None:
    """Validate where one secret is sourced from, naming the file only.

    Echoing the path would put a value derived from the secret map into a log,
    which is what the check exists to keep out.
    """
    if not is_absolute(path):
        problems.append(f"secret '{name}' source is not an absolute path")
    elif not under(path, args.secrets_dir):
        problems.append(f"secret '{name}' source is outside the run directory")
    # Existence only, after the path was proven inside the run's own secrets
    # directory and named after its entry; no content is read.
    elif not args.skip_secret_existence and not os.path.isfile(path):  # NOSONAR(S6549)
        problems.append(f"secret '{name}' source does not exist")
    # One exact source: <secrets-dir>/<name>. A nested path, a same-basename
    # alias elsewhere in the tree and a symbolic link all resolve to another
    # file. A link is tested explicitly because a loop resolves to its own
    # path, which the realpath comparison alone would accept.
    expected = os.path.join(args.secrets_dir, name)
    # Path identity only, after the source was proven under the run's secrets
    # directory; the one-bit answer reads no file content.
    if os.path.islink(path) or os.path.realpath(path) != os.path.realpath(expected):  # NOSONAR(S6549)
        problems.append(
            f"secret '{name}' is not sourced from its exact file in the run's secrets directory"
        )
    if under(path, args.repo_secrets_dir):
        problems.append(f"secret '{name}' still resolves into the repository")


def check_secret(name: str, entry: dict | None, args, problems: list[str]) -> None:
    if entry is None:
        problems.append(f"secret '{name}' is not rendered")
        return
    path = entry.get("file")
    if not path:
        problems.append(f"secret '{name}' has no file source")
        return
    check_secret_path(name, path, args, problems)


def check_secrets(render: dict, args, problems: list[str]) -> None:
    secrets = mapping(render.get("secrets"))
    for name in PROFILE_FILE_NAMES:
        check_secret(name, secrets.get(name), args, problems)
    # The key is not echoed: it comes from the render, and a message must never
    # be the place a name taken from the secret map is printed.
    for name in secrets:
        if name not in PROFILE_FILE_NAMES:
            problems.append("the render declares a secret that is not part of the profile")


def config_source_ok(config: dict, args) -> bool:
    """True when the config's file is an absolute path inside the run."""
    source = config.get("file") or ""
    if not has_absolute_source(source):
        return False
    return under(source, args.run_root)


def check_configs(render: dict, args, problems: list[str]) -> None:
    """Every top-level config must come from inside the run.

    The shipped profile declares none. Without a base diff an added config would
    otherwise mount an arbitrary host file once the stack starts.
    """
    for name, config in mapping(render.get("configs")).items():
        if config.get("external"):
            problems.append(f"config '{name}' is external; the run must supply its own")
            continue
        if not config_source_ok(config, args):
            problems.append(f"config '{name}' is sourced outside the run directory")



def check_volume(key: str, volume: dict, project: str, problems: list[str]) -> None:
    """Validate one declared volume against the profile contract."""
    if key not in PROFILE_VOLUME_KEYS:
        problems.append("the render declares a volume that is not part of the profile")
        return
    if volume.get("external"):
        problems.append(f"volume '{key}' is external; the run must own its volumes")
        return
    expected = f"{project}_{key}"
    name = volume.get("name") or key
    if name != expected:
        problems.append(f"volume '{key}' resolves to '{name}', not this run's own '{expected}'")


def check_volumes(render: dict, project: str, problems: list[str]) -> None:
    volumes = mapping(render.get("volumes"))
    for key in PROFILE_VOLUME_KEYS:
        if key not in volumes:
            problems.append(f"the render does not declare the profile volume '{key}'")
    for key, volume in volumes.items():
        check_volume(key, volume, project, problems)



def check_service(name: str, service: dict, problems: list[str]) -> None:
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
        return
    if not attached:
        problems.append(
            f"service '{name}' declares no networks, so it would join the implicit default network"
        )
        return
    if set(attached) != {NETWORK_TARGET}:
        problems.append(
            f"service '{name}' joins {sorted(attached)}, expected only '{NETWORK_TARGET}'"
        )


def check_services(render: dict, problems: list[str]) -> None:
    services = mapping(render.get("services"))
    if not services:
        problems.append("the render declares no services")
        return
    for name, service in services.items():
        check_service(name, service, problems)
    edge = services.get("edge")
    if edge is None:
        problems.append("the render has no 'edge' service")
    elif NETWORK_TARGET not in mapping(edge.get("networks")):
        problems.append(
            "'edge' does not join the internal network, so network_mode: service:edge leaves its "
            "clients unattached"
        )


def bind_mounts(render: dict):
    for service_name, service in mapping(render.get("services")).items():
        for volume in sequence(service.get("volumes")):
            if volume.get("type") == "bind":
                yield service_name, volume


FORBIDDEN_BIND_LABELS = (
    "the repository secrets directory",
    "the profile bootstrap directory",
    "the repository pgBackRest directory",
    "the profile .env file",
    "the profile TLS certificate directory",
)


def forbidden_bind_roots(args) -> tuple:
    return (
        args.repo_secrets_dir,
        args.repo_bootstrap_dir,
        args.repo_pgbackrest_dir,
        args.repo_env_file,
        args.repo_certs_dir,
    )


def note_forbidden_bind(mount: tuple, roots: tuple, problems: list[str]) -> None:
    service_name, source, target = mount
    for index, root in enumerate(roots):
        if under(source, root):
            label = FORBIDDEN_BIND_LABELS[index]
            problems.append(
                f"service '{service_name}' bind-mounts {label}: {source} -> {target}"
            )


def collect_bind_targets(render: dict, args, problems: list[str]) -> dict:
    roots = forbidden_bind_roots(args)
    targets = {}
    for service_name, volume in bind_mounts(render):
        source = volume.get("source") or ""
        target = volume.get("target") or ""
        # Keyed by the pair: a mount only proves anything for the service that
        # is supposed to carry it.
        targets[(service_name, target)] = source
        note_forbidden_bind((service_name, source, target), roots, problems)
    return targets


def check_material_bind(targets: dict, spec: tuple, problems: list[str]) -> None:
    service_name, target, expected = spec
    label = MATERIAL_BIND_LABELS[target]
    source = targets.get((service_name, target))
    if source is None:
        problems.append(
            f"service '{service_name}' does not bind-mount the {label} at {target}"
        )
        return
    if os.path.realpath(source) != os.path.realpath(expected):
        problems.append(
            f"service '{service_name}' mounts {source} at {target}, expected this run's own directory"
        )


def same_bytes(left: str, right: str) -> bool:
    """True when both files hold identical bytes. Nothing read is ever printed."""
    try:
        with open(left, "rb") as first, open(right, "rb") as second:  # NOSONAR(S8707)
            return first.read() == second.read()
    except OSError:
        return False


def link_finding(copy: str, committed: str) -> str | None:
    """Return a finding when COPY is not a private inode of its own.

    A hard link is a regular file with identical bytes whose realpath is the
    run's own path, so the content and path checks accept it — yet it is the
    operator's inode, and `:Z` would relabel it. A copy with a second link is
    refused for the same reason: this run cannot prove it owns the inode.
    """
    try:
        copied = os.stat(copy)  # NOSONAR(S8707)
        source = os.stat(committed)  # NOSONAR(S8707)
    except OSError:
        return "the run's Caddyfile copy cannot be inspected"
    if (copied.st_dev, copied.st_ino) == (source.st_dev, source.st_ino):
        return "the run's Caddyfile copy is the committed file itself (a hard link)"
    if copied.st_nlink != 1:
        return "the run's Caddyfile copy has more than one hard link"
    return None


def check_caddy_copy(args, problems: list[str]) -> None:
    """Prove the run's Caddyfile is a byte-identical copy of the committed one.

    The overlay mounts a run-local copy so that `:Z` relabels material the run
    owns instead of the operator's shared file. A copy that is missing, a link or
    edited would mount something the committed file does not say.
    """
    copy = os.path.join(args.run_root, CADDY_DIR, CADDY_FILE)
    if os.path.islink(copy):
        problems.append("the run's Caddyfile copy is a symbolic link; it must be a real file")
        return
    if not os.path.isfile(copy):
        problems.append(
            "the run has no Caddyfile copy of its own; re-rendering the run "
            "(--render-only with the same run id) restages it from the committed file"
        )
        return
    shared = link_finding(copy, args.repo_caddyfile)
    if shared is not None:
        problems.append(shared)
        return
    if not same_bytes(copy, args.repo_caddyfile):
        problems.append(
            "the run's Caddyfile copy is not byte-identical to the committed file; "
            "re-rendering the run (--render-only with the same run id) restages it "
            "from the committed file"
        )


def caddy_source_ok(source: str, expected: str) -> bool:
    """True when SOURCE is an absolute path that resolves to EXPECTED."""
    if not has_absolute_source(source):
        return False
    return os.path.realpath(source) == expected


def check_caddy_bind(targets: dict, args, problems: list[str]) -> None:
    """Every bind at the Caddyfile target must be the run's own copy.

    All of them are checked, not just the first: a second service that binds a
    foreign source at the same target would otherwise be accepted.
    """
    expected = os.path.realpath(os.path.join(args.run_root, CADDY_DIR, CADDY_FILE))
    binds = [(service, source) for (service, target), source in targets.items()
             if target == CADDY_TARGET]
    if not binds:
        problems.append("the Caddyfile bind is missing from the render")
        return
    for service_name, source in binds:
        if not caddy_source_ok(source, expected):
            problems.append(
                f"service '{service_name}' binds a Caddyfile that is not the run's own copy"
            )


def check_unexpected_binds(render: dict, args, problems: list[str]) -> None:
    """Every bind must stay inside the run.

    The overlay replaces both shipped binds, so nothing legitimate points outside
    the run directory. Identity checks alone cannot tell an added mount from the
    shipped ones; this rule refuses a bind to anywhere else (a home directory,
    /etc, a host socket) even when the overlay was mutated without changing a name.
    """
    for service_name, volume in bind_mounts(render):
        source = volume.get("source") or ""
        if not has_absolute_source(source):
            problems.append(f"service '{service_name}' binds no absolute source")
            continue
        if under(source, args.run_root):
            continue
        problems.append(
            f"service '{service_name}' binds a path outside the run directory: {source}"
        )


def check_binds(render: dict, args, problems: list[str]) -> None:
    targets = collect_bind_targets(render, args, problems)
    for service_name, target in MATERIAL_BINDS:
        spec = (service_name, target, material_bind_dir(target, args))
        check_material_bind(targets, spec, problems)
    check_caddy_bind(targets, args, problems)
    check_caddy_copy(args, problems)
    check_unexpected_binds(render, args, problems)


def service_names(render: dict) -> set:
    return set(mapping(render.get("services")))


def takes_repository_secret(base: dict, key: str, args) -> bool:
    base_file = mapping(mapping(base.get("secrets")).get(key)).get("file")
    return bool(base_file) and under(base_file, args.repo_secrets_dir)


def check_base_secrets(base: dict, args, problems: list[str]) -> None:
    for name in PROFILE_FILE_NAMES:
        if not takes_repository_secret(base, name, args):
            problems.append(
                f"the shipped render does not take secret '{name}' from the repository"
            )


def check_base_premise(base: dict, render: dict, args, problems: list[str]) -> None:
    """Prove the shipped render really is the shipped one.

    Without these, the "only these fields changed" proof would compare two
    renders that already share a defect.
    """
    base_network = mapping(mapping(base.get("networks")).get("internal")).get("name")
    if base_network != args.shipped_network:
        problems.append(
            "the shipped render does not use the shipped network name; "
            "the overlay's premise no longer holds"
        )
    check_base_secrets(base, args, problems)
    if service_names(base) != service_names(render):
        problems.append("the overlay changes the set of services")


def pair_volumes(service_name: str, base_service: dict, render_service: dict):
    """Pair two mount lists by position, refusing a changed count or target."""
    base_volumes = sequence(base_service.get("volumes"))
    render_volumes = sequence(render_service.get("volumes"))
    if len(base_volumes) != len(render_volumes):
        return None, [
            f"service '{service_name}' changes its mount count "
            f"({len(base_volumes)} -> {len(render_volumes)})"
        ]
    for base_volume, render_volume in zip(base_volumes, render_volumes):
        if base_volume.get("target") != render_volume.get("target"):
            return None, [
                f"service '{service_name}' changes mount targets "
                f"({base_volume.get('target')} -> {render_volume.get('target')})"
            ]
    return list(zip(base_volumes, render_volumes)), []


def normalise_binds(base: dict, render: dict, service_name: str, target: str) -> list[str]:
    """Restore one allowed bind source from the base render."""
    base_service = mapping(base.get("services")).get(service_name)
    render_service = mapping(render.get("services")).get(service_name)
    if base_service is None or render_service is None:
        return []
    pairs, problems = pair_volumes(service_name, base_service, render_service)
    if pairs is None:
        return problems
    for base_volume, render_volume in pairs:
        if render_volume.get("target") == target:
            render_volume["source"] = base_volume.get("source")
    return problems


def normalise_allowed(base: dict, render: dict, problems: list[str]) -> dict:
    """Copy RENDER with every field the overlay may change restored from BASE."""
    normalised = json.loads(json.dumps(render))

    base_networks = mapping(base.get("networks"))
    render_networks = normalised.setdefault("networks", {})
    if NETWORK_TARGET in base_networks and NETWORK_TARGET in render_networks:
        render_networks[NETWORK_TARGET]["name"] = base_networks[NETWORK_TARGET].get("name")

    render_secrets = normalised.setdefault("secrets", {})
    for name in PROFILE_FILE_NAMES:
        base_entry = mapping(base.get("secrets")).get(name)
        if base_entry is None:
            continue
        render_secrets.setdefault(name, {})["file"] = base_entry.get("file")

    for service_name, target in ALLOWED_BINDS:
        problems.extend(normalise_binds(base, normalised, service_name, target))
    return normalised


def check_against_base(base: dict, render: dict, args, problems: list[str]) -> None:
    check_base_premise(base, render, args, problems)
    normalised = normalise_allowed(base, render, problems)
    difference = first_difference(base, normalised)
    if difference is not None:
        if difference.startswith("secrets."):
            # The field path carries a key from the render's secret map; report
            # the fact without repeating the name.
            problems.append("the overlay changes a secret entry, which is not a run-isolation field")
        else:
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


def derive_paths(args) -> None:
    profile_dir = os.path.join(args.repo_root, "infra", "compose", "v1-single-node")
    args.repo_secrets_dir = os.path.join(profile_dir, "secrets")
    args.repo_bootstrap_dir = os.path.join(profile_dir, "bootstrap")
    args.repo_pgbackrest_dir = os.path.join(args.repo_root, "infra", "backup", "pgbackrest")
    args.repo_env_file = os.path.join(profile_dir, ".env")
    args.repo_caddyfile = os.path.join(profile_dir, "edge", "Caddyfile")
    args.repo_certs_dir = os.path.join(profile_dir, "certs")


def check_identity(render: dict, args, problems: list[str]) -> None:
    if render.get("name") != args.project:
        problems.append(
            f"the render's project name {render.get('name')!r} is not this run's project"
        )
    if args.project == args.shipped_project:
        problems.append("the run must not reuse the shipped project name")
    internal = mapping(mapping(render.get("networks")).get(NETWORK_TARGET))
    if internal.get("name") != args.network:
        problems.append(
            f"network 'internal' is {internal.get('name')!r}, not this run's network"
        )


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    derive_paths(args)

    try:
        render = load(args.render)
        base = load(args.base) if args.base else None
    except (OSError, json.JSONDecodeError):
        print("render check: FAILED: cannot read a render", file=sys.stderr)
        return 1
    if not isinstance(render, dict):
        print("render check: FAILED: the render is not a JSON object", file=sys.stderr)
        return 1
    if args.base is not None and not isinstance(base, dict):
        # A file containing `null` parses to None, which is the same value an
        # omitted --base would have: the requested comparison must not be skipped.
        print("render check: FAILED: --base is not a JSON object", file=sys.stderr)
        return 1

    problems: list[str] = []
    check_identity(render, args, problems)
    check_networks(render, args, problems)
    check_secrets(render, args, problems)
    check_volumes(render, args.project, problems)
    check_services(render, problems)
    check_binds(render, args, problems)
    check_configs(render, args, problems)
    if base is not None:
        check_against_base(base, render, args, problems)

    if problems:
        for problem in problems:
            print(f"render check: FAILED: {problem}", file=sys.stderr)
        return 1
    checked = 1 if base is None else 2
    print(f"render check: OK ({checked} render(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
