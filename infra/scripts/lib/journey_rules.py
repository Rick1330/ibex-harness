"""Pure decisions extracted from the C2b journey script.

Each function here is a decision the journey makes that has nothing to do with
Docker, curl or the filesystem, so it can be executed directly with controlled
inputs and asserted. The journey keeps its orchestration: stack lifecycle, the
auth flow, teardown and the evidence artifact format stay in
``infra/scripts/v1-b2-journey.sh``.

Nothing in this module reads the environment, a file or a clock.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Iterable

_EDGE_BASE_CLAIM = "edge TLS termination and path routing"
_PAT_BASE_CLAIM = "PAT authentication and tenant scoping on the exercised routes"
_NEGATIVE_CHECKS = (
    ("write", "negative_no_token_status", 401, "401"),
    ("search", "negative_org_status", 403, "403 cross-org agent"),
    ("console", "negative_no_cookie_status", 401, "no-cookie 401"),
    ("chat", "negative_skip_status", 200, "skip-memory"),
)


def classify_provenance(mode: str, services: int, built: Iterable[str]) -> str:
    """Return the provenance binding for a run's images.

    ``services`` is the whole build plan and ``built`` only what this run built,
    so a partial build cannot satisfy the equality test and claim the reused
    images as built here.
    """
    built_names = list(built)
    if mode == "forced":
        return "built-this-run"
    if mode != "built-missing" or not services:
        return "unknown"
    return "built-this-run" if len(built_names) == services else "unknown"


def parse_http_meta(meta: str) -> dict[str, Any]:
    """Split curl's ``http_code|content_type|size_download`` output.

    ``|`` is used as the separator because tab is IFS whitespace: with tabs an
    empty content type collapses and the byte count slides into the type field.
    A line without exactly three pipe-separated fields is malformed: an absent or
    malformed line yields status ``000`` with empty type and bytes so the caller
    fails rather than reading a plausible-looking status.
    """
    line = (meta or "").split("\n", 1)[0]
    parts = line.split("|")
    if len(parts) != 3:
        return {"status": "000", "content_type": "", "bytes": ""}
    status = parts[0].strip() or "000"
    return {
        "status": status,
        "content_type": parts[1],
        "bytes": parts[2].strip(),
    }


def _leg(legs: dict[str, Any], name: str) -> dict[str, Any]:
    value = legs.get(name) or {}
    return value


def _write_search_established(write_leg: dict[str, Any], search_leg: dict[str, Any]) -> bool:
    exact = search_leg.get("exact") or {}
    if write_leg.get("status") != 201:
        return False
    return bool(exact.get("found"))


def _console_established(console_leg: dict[str, Any]) -> bool:
    if console_leg.get("login_status") != 200:
        return False
    return console_leg.get("detail_status") == 200


def _second_org_edge_established(second_org_leg: dict[str, Any]) -> bool:
    # The second-org leg writes through the memory loopback, so only its edge
    # console login and detail read prove an edge request completed.
    return (
        second_org_leg.get("login_status") == 200
        and second_org_leg.get("own_read_status") == 200
    )


def _edge_request_completed(legs: dict[str, Any]) -> bool:
    if _leg(legs, "chat").get("status") == 200:
        return True
    if _console_established(_leg(legs, "console")):
        return True
    return _second_org_edge_established(_leg(legs, "second_org"))


def _observed_negatives(legs: dict[str, Any]) -> list[str]:
    negatives: list[str] = []
    for leg_name, field, expected, label in _NEGATIVE_CHECKS:
        leg = _leg(legs, leg_name)
        if leg.get(field) == expected:
            negatives.append(label)
    return negatives


def _has_recorded_leg(legs: dict[str, Any]) -> bool:
    names = ("write", "search", "chat", "console", "second_org")
    return any(bool(_leg(legs, name)) for name in names)


def _capability_claims(legs: dict[str, Any]) -> list[str]:
    claims: list[str] = []
    if _edge_request_completed(legs):
        claims.append(_EDGE_BASE_CLAIM)
    claims.append(_PAT_BASE_CLAIM)
    if _write_search_established(_leg(legs, "write"), _leg(legs, "search")):
        claims.append(
            "memory write and search plumbing, including embedding retrieval and the semantic paraphrase"
        )
    if _leg(legs, "chat").get("status") == 200:
        claims.append(
            "chat transport through the proxy with context assembly, response headers and durable evidence attribution"
        )
    if _console_established(_leg(legs, "console")):
        claims.append("console BFF session login and operator memory read")
    return claims


def scope_establishes(legs: dict[str, Any]) -> list[str]:
    """Derive what the record may claim from the legs this run actually reached.

    A run stopped before a leg (a missing environment file, ``--through
    chunk-A``, a failed leg) must not credit that leg's capability. Even the
    baseline claims require at least one recorded leg or evidence mapping: a
    run that reached no leg establishes nothing. The edge TLS/routing claim is
    credited only when an actual edge request completed; a leg that reached
    only the in-container memory loopback keeps the PAT/tenant-scoping claim
    without claiming edge routing.
    """
    legs = legs or {}
    if not _has_recorded_leg(legs):
        return []
    establishes = _capability_claims(legs)
    negatives = _observed_negatives(legs)
    if negatives:
        establishes.append("the exercised negative paths (" + ", ".join(negatives) + ")")
    return establishes


class _LeakWalker:
    """Walk a JSON body once, collecting the tenant identifiers it discloses."""

    def __init__(
        self,
        identifiers: tuple[tuple[str, str], ...],
        expected_url: str | None = None,
    ) -> None:
        self.identifiers = identifiers
        self.expected_url = expected_url
        self.hits: set[str] = set()

    def walk(self, node: Any, in_echo: bool, depth: int) -> None:
        if isinstance(node, dict):
            self._walk_dict(node, depth)
        elif isinstance(node, list):
            self._walk_list(node, depth)
        elif isinstance(node, str):
            self._record_string(node, in_echo)

    def _walk_dict(self, node: dict[Any, Any], depth: int) -> None:
        for key, value in node.items():
            # Object member names are untrusted body content too. They never get
            # the request-url echo exemption: only a verified top-level `url`
            # string value is the caller's own request echo.
            if isinstance(key, str):
                self._record_string(key, False)
            child_echo = (
                depth == 0
                and key == "url"
                and isinstance(value, str)
                and _url_matches_expected(value, self.expected_url)
            )
            self.walk(value, child_echo, depth + 1)

    def _walk_list(self, node: list[Any], depth: int) -> None:
        for item in node:
            self.walk(item, False, depth + 1)

    def _record_string(self, text: str, in_echo: bool) -> None:
        for name, value in self.identifiers:
            if not _identifier_hits(name, value, text, in_echo):
                continue
            self.hits.add(name)


def _url_matches_expected(value: str, expected: str | None) -> bool:
    if not expected:
        return False
    return value == expected or value.endswith(expected)


def _identifier_hits(name: str, value: str, text: str, in_echo: bool) -> bool:
    if not value or value not in text:
        return False
    if name == "memory_id" and in_echo:
        return False
    return True


def _url_echo_fields(
    doc: Any, memory_id: str, expected_url: str | None
) -> tuple[bool, bool]:
    url_value = doc.get("url") if isinstance(doc, dict) else None
    present = isinstance(url_value, str)
    if not memory_id or not present:
        return present, False
    if not _url_matches_expected(url_value, expected_url):
        return present, False
    return present, memory_id in url_value


def leak_scan(
    doc: Any,
    identifiers: dict[str, str],
    expected_url: str | None = None,
) -> dict[str, Any]:
    """Scan a response body for another tenant's identifiers.

    ``identifiers`` carries the ``memory_id``, ``org_id`` and ``agent_id`` to
    look for. Both JSON values and object member names are scanned. The only
    exemption is a **top-level** ``url`` string that matches the caller's
    ``expected_url`` request URL/path. Without an expected path, or when the
    field differs, the memory id there is a leak; a nested ``url``
    (``data.url``, ``error.url``) is never that echo, and a member name never
    gets the exemption.
    """
    memory_id = identifiers.get("memory_id", "")
    ordered = (
        ("org_id", identifiers.get("org_id", "")),
        ("agent_id", identifiers.get("agent_id", "")),
        ("memory_id", memory_id),
    )
    walker = _LeakWalker(ordered, expected_url)
    walker.walk(doc, False, 0)
    present, echoes = _url_echo_fields(doc, memory_id, expected_url)
    return {
        "leak": bool(walker.hits),
        "hits": sorted(walker.hits),
        "url_field_present": present,
        "url_echoes_requested_id": echoes,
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


def _argv_value(argv: list[str], index: int) -> str:
    return argv[index] if len(argv) > index else ""


def _cli_parse_http_meta(argv: list[str]) -> int:
    got = parse_http_meta(_argv_value(argv, 2))
    print(f"{got['status']}|{got['content_type']}|{got['bytes']}")
    return 0


def _cli_classify_provenance(argv: list[str]) -> int:
    mode = _argv_value(argv, 2)
    services = int(argv[3]) if len(argv) > 3 else 0
    print(classify_provenance(mode, services, argv[4:]))
    return 0


def _cli_scope_establishes(argv: list[str]) -> int:
    # The CLI reads the evidence document and hands the function its `legs`
    # object, which is the shape the journey and the unit tests both pass.
    del argv
    doc = json.load(sys.stdin)
    print(json.dumps(scope_establishes((doc or {}).get("legs") or {})))
    return 0


def _cli_leak_scan(argv: list[str]) -> int:
    identifiers = {
        "memory_id": _argv_value(argv, 2),
        "org_id": _argv_value(argv, 3),
        "agent_id": _argv_value(argv, 4),
    }
    expected_url = _argv_value(argv, 5) or None
    print(json.dumps(leak_scan(json.load(sys.stdin), identifiers, expected_url)))
    return 0


_CLI_COMMANDS = {
    "parse-http-meta": _cli_parse_http_meta,
    "classify-provenance": _cli_classify_provenance,
    "scope-establishes": _cli_scope_establishes,
    "leak-scan": _cli_leak_scan,
}


def _main(argv: list[str]) -> int:
    """Tiny CLI so the shell calls the same implementation the tests exercise."""
    cmd = argv[1] if len(argv) > 1 else ""
    handler = _CLI_COMMANDS.get(cmd)
    if handler is None:
        print(f"unknown command: {cmd}", file=sys.stderr)
        return 2
    return handler(argv)


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
