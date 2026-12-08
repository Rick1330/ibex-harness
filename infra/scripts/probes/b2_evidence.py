"""Evidence assembly, scrubbing and rendering for the C2B probe.

The evidence records observed values only: statuses, booleans, counts, ids, ranks
and digests. Every secret the probe holds is scrubbed from the structure before
it is written, and the Markdown view is a projection of the same structure.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timezone
from pathlib import Path
from typing import Any

import b2_constants as const


def file_digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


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
        },
        "identity": probe.identity_record,
        "legs": probe.legs,
        "runStatus": run_status,
        "failure": probe.failure,
        "elapsed_seconds": elapsed,
    }
    return scrub(evidence, probe.secrets)


def write_evidence(root: Path, started_at, evidence: dict[str, Any]) -> Path:
    commit = (evidence.get("source") or {}).get("commit") or "unknown"
    stamp = started_at.strftime("%Y%m%dT%H%M%SZ")
    directory = root / f"{stamp}-{commit[:12]}"
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / "run.json"
    json_path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (directory / "run.md").write_text(markdown(evidence), encoding="utf-8")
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
        f"- source dirty digest: {evidence['source'].get('dirty_digest')}",
        f"- CA sha256: {evidence['ca_sha256']}",
    ]


def _inventory_line(evidence: dict[str, Any]) -> str:
    inventory = evidence.get("image_inventory") or {}
    if inventory.get("status") == "declared":
        return f"- image inventory: declared, sha256 {inventory.get('sha256')}"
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
