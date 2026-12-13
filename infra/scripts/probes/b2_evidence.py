"""Evidence assembly, scrubbing and rendering for the C2B probe.

The evidence records observed values only: statuses, booleans, counts, ids, ranks
and digests. Every secret the probe holds is scrubbed from the structure before
it is written, and the Markdown view is a projection of the same structure.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import timezone
from pathlib import Path
from typing import Any

import b2_constants as const


def _read_bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"exceeds the {limit}-byte size cap")
    return data


def file_digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(_read_bounded(path, const.MAX_INVENTORY_BYTES)).hexdigest()
    except (OSError, ValueError):
        return None


def _declared_item_count(parsed: Any) -> int:
    if not isinstance(parsed, dict):
        return 0
    source = parsed.get("services")
    if not isinstance(source, list):
        source = parsed.get("images")
    return len(source) if isinstance(source, list) else 0


def declared_inventory(path: Path) -> dict[str, Any]:
    """Record a declared inventory as a file digest and an item count.

    The input file is operator-declared, not observed. Nothing from its
    contents is copied into the evidence: only the digest, the number of
    declared items and the declared/not-observed provenance are recorded. An
    observed runtime image id belongs in the separate preparation record, not
    here, so a credential pasted into any declared field never reaches the
    evidence, the Markdown view or a log.
    """
    data = _read_bounded(path, const.MAX_INVENTORY_BYTES)
    record: dict[str, Any] = {
        "status": "declared",
        "sha256": hashlib.sha256(data).hexdigest(),
        "provenance": "declared_by_input_file; not observed by this probe",
    }
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        record["parse_error"] = "invalid JSON"
        return record
    record["item_count"] = _declared_item_count(parsed)
    return record


def scrub(value: Any, secrets: list[str]) -> Any:
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[redacted]")
        return value
    if isinstance(value, list):
        return [scrub(item, secrets) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item, secrets) for key, item in value.items()}
    return value


def assemble_evidence(probe, *, identity: dict[str, Any], run_status: str, elapsed: float) -> dict[str, Any]:
    evidence = {
        "schema": const.SCHEMA,
        "generated_at": probe.started_at.astimezone(timezone.utc).isoformat(),
        "command": probe.command,
        "source": identity,
        "image_inventory": probe.inventory_record,
        "ca_sha256": file_digest(Path(probe.config["ca_file"])),
        "input": {
            "edge_origin": probe.config["edge_origin"],
            "timeout_seconds": probe.config["timeout_seconds"],
            "poll_seconds": probe.config["poll_seconds"],
            "orgs": {
                key: {"org_id": org.org_id, "agent_id": org.agent_id} for key, org in probe.orgs.items()
            },
            "inventory_file": probe.config.get("inventory_file"),
            # The memory adapter selects its Compose project from this ambient
            # variable. Recording it binds the observation to the install it was
            # actually pointed at, rather than to whatever the reader assumes.
            "compose_project_env": os.environ.get("COMPOSE_PROJECT_NAME"),
        },
        "identity": probe.identity_record,
        "legs": probe.legs,
        "runStatus": run_status,
        "failure": probe.failure,
        "elapsed_seconds": elapsed,
    }
    return scrub(evidence, probe.secrets)


def _exclusive_write(path: Path, text: str) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_evidence(root: Path, started_at, evidence: dict[str, Any], run_id: str) -> Path:
    """Write one run under a unique directory with exclusive file creation.

    The directory carries sub-second time and the run's unique identifier and is
    created with ``exist_ok=False``; both files are opened with ``O_EXCL``. Two
    runs therefore cannot overwrite each other even when they start in the same
    second.
    """
    commit = (evidence.get("source") or {}).get("commit") or "unknown"
    stamp = started_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    directory = root / f"{stamp}-{commit[:12]}-{run_id}"
    directory.mkdir(parents=True, exist_ok=False)
    json_path = directory / "run.json"
    _exclusive_write(json_path, json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    _exclusive_write(directory / "run.md", markdown(evidence))
    return json_path


def markdown(evidence: dict[str, Any]) -> str:
    lines = _header_lines(evidence)
    lines.append(_inventory_line(evidence))
    lines.extend(_identity_lines(evidence))
    lines.extend(_leg_lines(evidence))
    lines.extend(_failure_lines(evidence))
    lines.append("")
    return "\n".join(lines)


def _header_lines(evidence: dict[str, Any]) -> list[str]:
    return [
        "# C2B probe run",
        "",
        f"- status: **{evidence['runStatus']}**",
        f"- generated: {evidence['generated_at']}",
        f"- elapsed: {evidence['elapsed_seconds']} s",
        f"- command: `{evidence['command']}`",
        f"- source commit: {evidence['source'].get('commit')}",
        f"- source dirty: {evidence['source'].get('dirty')}",
        f"- source dirty path-set digest: {evidence['source'].get('dirty_path_digest')}",
        f"- CA sha256: {evidence['ca_sha256']}",
    ]


def _inventory_line(evidence: dict[str, Any]) -> str:
    inventory = evidence.get("image_inventory") or {}
    if inventory.get("status") == "declared":
        return (
            f"- image inventory: declared, sha256 {inventory.get('sha256')}, "
            f"items {inventory.get('item_count', 0)}"
        )
    return "- image inventory: not provided"


def _identity_lines(evidence: dict[str, Any]) -> list[str]:
    identity = evidence.get("identity") or {}
    lines = ["", "## Identity", ""]
    for key in const.ORG_KEYS:
        entry = identity.get(key) or {}
        lines.append(
            f"- org {key}: org_id_matches={entry.get('org_id_matches')} "
            f"agent_id_matches={entry.get('agent_id_matches')}"
        )
    return lines


def _leg_lines(evidence: dict[str, Any]) -> list[str]:
    lines = ["", "## Legs", "", "| leg | status | observation |", "|---|---|---|"]
    for name, leg in evidence.get("legs", {}).items():
        lines.append(_leg_row(name, leg))
    return lines


def _leg_row(name: str, leg: dict[str, Any]) -> str:
    observation = leg.get("message") if leg.get("status") == "fail" else observation_for(leg)
    return f"| {name} | {leg.get('status')} | {observation} |"


def _failure_lines(evidence: dict[str, Any]) -> list[str]:
    failure = evidence.get("failure")
    if not failure:
        return []
    return [
        "",
        "## Failure",
        "",
        f"- step: {failure.get('step')}",
        f"- message: {failure.get('message')}",
    ]


def observation_for(leg: dict[str, Any]) -> str:
    fields = []
    for key in (
        "http_status",
        "memory_id",
        "paraphrase_rank",
        "paraphrase_similarity",
        "run_id",
        "attributed_candidates",
        "final_rank",
        "foreign_status",
        "unauthenticated_status",
        "cross_org_status",
        "own_agent_status",
    ):
        value = leg.get(key)
        if value is not None:
            fields.append(f"{key}={value}")
    return ", ".join(fields) if fields else "-"
