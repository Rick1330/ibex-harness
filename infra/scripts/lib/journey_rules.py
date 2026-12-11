"""Pure decisions extracted from the C2b journey script.

Each function here is a decision the journey makes that has nothing to do with
Docker, curl or the filesystem, so it can be executed directly with controlled
inputs and asserted. The journey keeps its orchestration: stack lifecycle, the
auth flow, teardown and the evidence artifact format stay in
``infra/scripts/v1-b2-journey.sh``.

Nothing in this module reads the environment, a file or a clock.
"""

from __future__ import annotations

from typing import Any, Iterable


def classify_provenance(mode: str, services: int, built: Iterable[str]) -> str:
    """Return the provenance binding for a run's images.

    ``services`` is the whole build plan and ``built`` only what this run built,
    so a partial build cannot satisfy the equality test and claim the reused
    images as built here.
    """
    built_names = list(built)
    if mode == "forced":
        return "built-this-run"
    if mode == "built-missing" and services and len(built_names) == services:
        return "built-this-run"
    return "unknown"


def parse_http_meta(meta: str) -> dict[str, Any]:
    """Split curl's ``http_code|content_type|size_download`` output.

    ``|`` is used as the separator because tab is IFS whitespace: with tabs an
    empty content type collapses and the byte count slides into the type field.
    An absent or malformed line yields status ``000`` so the caller fails rather
    than reading a plausible-looking zero.
    """
    line = (meta or "").split("\n", 1)[0]
    parts = line.split("|")
    while len(parts) < 3:
        parts.append("")
    status = parts[0].strip() or "000"
    return {
        "status": status,
        "content_type": parts[1],
        "bytes": parts[2].strip(),
    }


def scope_establishes(legs: dict[str, Any]) -> list[str]:
    """Derive what the record may claim from the legs this run actually reached.

    A run stopped before a leg (a missing environment file, ``--through
    chunk-A``, a failed leg) must not credit that leg's capability.
    """
    legs = legs or {}
    write_leg = legs.get("write") or {}
    search_leg = legs.get("search") or {}
    chat_leg = legs.get("chat") or {}
    console_leg = legs.get("console") or {}

    establishes = [
        "edge TLS termination and path routing",
        "PAT authentication and tenant scoping on the exercised routes",
    ]
    if write_leg.get("status") == 201 and (search_leg.get("exact") or {}).get("found"):
        establishes.append(
            "memory write and search plumbing, including embedding retrieval and the semantic paraphrase"
        )
    if chat_leg.get("status") == 200:
        establishes.append(
            "chat transport through the proxy with context assembly, response headers and durable evidence attribution"
        )
    if console_leg.get("login_status") == 200 and console_leg.get("detail_status") == 200:
        establishes.append("console BFF session login and operator memory read")

    negatives: list[str] = []
    if write_leg.get("negative_no_token_status") == 401:
        negatives.append("401")
    if search_leg.get("negative_org_status") == 403:
        negatives.append("403 cross-org agent")
    if console_leg.get("negative_no_cookie_status") == 401:
        negatives.append("no-cookie 401")
    if chat_leg.get("negative_skip_status") == 200:
        negatives.append("skip-memory")
    if negatives:
        establishes.append("the exercised negative paths (" + ", ".join(negatives) + ")")

    return establishes


def leak_scan(
    doc: Any, memory_id: str, org_id: str, agent_id: str
) -> dict[str, Any]:
    """Scan a response body for another tenant's identifiers.

    The only exemption is the **top-level** ``url`` field, which echoes the
    request this caller itself sent. A nested ``url`` (``data.url``, ``error.url``)
    is not that echo, so the memory id appearing there is a real disclosure.
    """
    hits: set[str] = set()

    def walk(node: Any, in_echo: bool, depth: int) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, in_echo or (depth == 0 and key == "url"), depth + 1)
        elif isinstance(node, list):
            for item in node:
                walk(item, in_echo, depth + 1)
        elif isinstance(node, str):
            if org_id and org_id in node:
                hits.add("org_id")
            if agent_id and agent_id in node:
                hits.add("agent_id")
            if not in_echo and memory_id and memory_id in node:
                hits.add("memory_id")

    walk(doc, False, 0)
    url_value = doc.get("url") if isinstance(doc, dict) else None
    return {
        "leak": bool(hits),
        "hits": sorted(hits),
        "url_field_present": isinstance(url_value, str),
        "url_echoes_requested_id": bool(memory_id)
        and isinstance(url_value, str)
        and memory_id in url_value,
    }


def application_plane_bytes(services: dict[str, Any], complete: bool) -> int | None:
    """Return the measured application-plane total, or None for an incomplete sample.

    ``complete`` is false when any running service's cgroup read (or the
    container inspect that names the services) failed. A partial sum would
    understate the footprint and overstate the headroom, so the caller must
    publish "unknown" instead.
    """
    if not complete:
        return None
    return sum(int(v) for name, v in (services or {}).items() if name != "tei")


def _main(argv: list[str]) -> int:
    """Tiny CLI so the shell calls the same implementation the tests exercise."""
    import json
    import sys

    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "parse-http-meta":
        got = parse_http_meta(argv[2] if len(argv) > 2 else "")
        print(f"{got['status']}|{got['content_type']}|{got['bytes']}")
        return 0
    if cmd == "classify-provenance":
        mode = argv[2] if len(argv) > 2 else ""
        services = int(argv[3]) if len(argv) > 3 else 0
        print(classify_provenance(mode, services, argv[4:]))
        return 0
    if cmd == "scope-establishes":
        # The CLI reads the evidence document and hands the function its `legs`
        # object, which is the shape the journey and the unit tests both pass.
        doc = json.load(sys.stdin)
        print(json.dumps(scope_establishes((doc or {}).get("legs") or {})))
        return 0
    if cmd == "leak-scan":
        memory_id = argv[2] if len(argv) > 2 else ""
        org_id = argv[3] if len(argv) > 3 else ""
        agent_id = argv[4] if len(argv) > 4 else ""
        print(json.dumps(leak_scan(json.load(sys.stdin), memory_id, org_id, agent_id)))
        return 0
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    import sys as _sys

    raise SystemExit(_main(_sys.argv))
