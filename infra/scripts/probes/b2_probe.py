"""Two-tenant C2B observation probe.

This program takes a prepared ``v1-single-node`` installation and observes it.
It does not build, start, stop, restart, tear down, back up, reconcile
credentials, infer ownership, recover a service, or arbitrate a launcher: there
is no such verb here and no code path for one. Preparation and teardown belong
to the operator; see ``engineering/DEPLOYMENT.md``.

Input is one JSON file named on argv. Credentials are read only from the PAT
files that file names, and are never placed in argv, the environment, a log, or
the evidence. The probe verifies each credential's org and agent identity
through authenticated reads before it observes any leg.

Transports:

* ``EdgeTransport`` - HTTPS to the edge origin with a CA file (hostname
  checking on, certificate verification required). Used for chat and the
  Console BFF.
* ``MemoryTransport`` - drives the fixed ``dev-tool.sh v1 memory-http`` adapter,
  which runs ``b2_memory_client.py`` inside the memory container. Used for the
  memory write and search legs, which are not published at the edge.

Evidence is written under ``engineering/evidence/c2b/<UTC>-<short-sha>/`` as
``run.json`` and ``run.md``. It records observed values only: statuses, booleans,
counts, ids, ranks and digests. Tokens, cookies, keys, DSNs and memory content
are never written.
"""

from __future__ import annotations

import json
import shlex
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import b2_constants as const
import b2_evidence
import b2_legs
import b2_transports
from b2_config import OrgConfig, load_config
from b2_errors import ProbeFailure, TransportError
from b2_provenance import source_identity
from b2_transports import EdgeTransport, MemoryTransport, Response, SubprocessExecutor

SCHEMA = const.SCHEMA
DEFAULT_TIMEOUT_SECONDS = const.DEFAULT_TIMEOUT_SECONDS
DEFAULT_POLL_SECONDS = const.DEFAULT_POLL_SECONDS
POLL_INTERVAL_SECONDS = const.POLL_INTERVAL_SECONDS
MAX_RESPONSE_BYTES = const.MAX_RESPONSE_BYTES
ORG_KEYS = const.ORG_KEYS
REPO_ROOT = const.REPO_ROOT
DEV_TOOL = const.DEV_TOOL
EVIDENCE_ROOT = const.EVIDENCE_ROOT

_LEGS = (
    ("write", b2_legs.leg_write),
    ("search", b2_legs.leg_search),
    ("chat", b2_legs.leg_chat),
    ("console", b2_legs.leg_console),
    ("skip", b2_legs.leg_skip),
    ("auth", b2_legs.leg_auth),
)


def _default_edge_factory(edge_origin: str, ca_file: str | None, timeout: float) -> EdgeTransport:
    return EdgeTransport(edge_origin, ca_file, timeout)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class ProbeDeps:
    """Collaborators the probe needs but does not own.

    Grouped so the constructor takes one dependency object instead of a dozen
    keyword arguments; every field defaults to its production value and tests
    replace only the fields they observe.
    """

    edge_factory: Callable[[str, str | None, float], Any] = _default_edge_factory
    memory_transport: Any | None = None
    executor: Any | None = None
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    utcnow: Callable[[], datetime] = _utcnow
    identity: dict[str, Any] | None = None
    evidence_root: Path = const.EVIDENCE_ROOT
    skip_recheck_seconds: float = const.SKIP_RECHECK_SECONDS


class Probe:
    """Owns run state and drives the legs. It holds no lifecycle capability."""

    def __init__(
        self,
        config: dict[str, Any],
        *,
        input_path: str,
        command: str | None = None,
        deps: ProbeDeps | None = None,
    ) -> None:
        self.deps = deps or ProbeDeps()
        self.config = config
        self.input_path = input_path
        self.command = command or _default_command()
        self.edge_factory = self.deps.edge_factory
        self.memory = self.deps.memory_transport or MemoryTransport(
            executor=self.deps.executor,
            timeout_seconds=config["timeout_seconds"],
        )
        self.sleep = self.deps.sleep
        self.monotonic = self.deps.monotonic
        self.utcnow = self.deps.utcnow
        self.identity = self.deps.identity
        self.evidence_root = self.deps.evidence_root
        self.skip_recheck_seconds = self.deps.skip_recheck_seconds
        self.orgs: dict[str, OrgConfig] = config["orgs"]
        self.transports: dict[str, Any] = {}
        self.legs: dict[str, Any] = {}
        self.failure: dict[str, str] | None = None
        self.secrets: list[str] = [org.pat for org in self.orgs.values()]
        self.started_at = self.deps.utcnow()
        self._started_monotonic = self.deps.monotonic()
        self._run_tag = uuid.uuid4().hex[:12]
        self.marker = f"c2b probe {self._run_tag}: the office pantry stocks blue ceramic mugs for coffee."
        self.b_marker = f"c2b probe {self._run_tag}: tenant b keeps a red stapler on the desk."
        self.secrets.extend((self.marker, self.b_marker))
        self.memory_id: str | None = None
        self.b_memory_id: str | None = None
        self.inventory_record: dict[str, Any] = {"status": "not_provided"}
        self.identity_record: dict[str, Any] | None = None
        self.evidence_path: Path | None = None

    def require(self, condition: bool, step: str, message: str) -> None:
        if not condition:
            raise ProbeFailure(step, message)

    def org(self, key: str) -> OrgConfig:
        return self.orgs[key]

    def edge(self, key: str) -> Any:
        return self.transports[key]

    def leg(self, name: str, body: Callable[["Probe"], dict[str, Any]]) -> dict[str, Any]:
        started = self.monotonic()
        try:
            detail = body(self)
        except ProbeFailure as exc:
            self.legs[name] = {
                "status": "fail",
                "message": exc.message,
                "elapsed_seconds": round(self.monotonic() - started, 3),
            }
            self.failure = {"step": exc.step, "message": exc.message}
            raise
        except TransportError as exc:
            message = str(exc)
            self.legs[name] = {
                "status": "fail",
                "message": message,
                "elapsed_seconds": round(self.monotonic() - started, 3),
            }
            self.failure = {"step": name, "message": message}
            raise ProbeFailure(name, message) from exc
        self.legs[name] = {
            "status": "pass",
            **detail,
            "elapsed_seconds": round(self.monotonic() - started, 3),
        }
        return detail

    def inventory(self) -> dict[str, Any]:
        inventory_file = self.config.get("inventory_file")
        if not inventory_file:
            return {"status": "not_provided"}
        path = Path(inventory_file)
        digest = b2_evidence.file_digest(path)
        if digest is None:
            raise ProbeFailure("input", "inventory_file could not be read")
        try:
            contents = json.loads(path.read_text(encoding="utf-8"))
            parse_error = None
        except ValueError:
            contents = None
            parse_error = "invalid JSON"
        record = {
            "status": "declared",
            "path": str(path),
            "sha256": digest,
            "contents": contents,
            "provenance": "declared_by_input_file; not observed by this probe",
        }
        if parse_error:
            record["parse_error"] = parse_error
        return record

    def _run_status(self) -> str:
        if self.failure is None:
            return "complete"
        if self.legs.get("write", {}).get("status") == "pass":
            return "partial"
        return "aborted"

    def _evidence(self) -> dict[str, Any]:
        elapsed = round(self.monotonic() - self._started_monotonic, 3)
        identity = self.identity if self.identity is not None else source_identity()
        return b2_evidence.assemble_evidence(
            self, identity=identity, run_status=self._run_status(), elapsed=elapsed
        )

    def run(self) -> dict[str, Any]:
        try:
            self.inventory_record = self.inventory()
        except ProbeFailure as exc:
            self.failure = {"step": exc.step, "message": exc.message}
        else:
            try:
                b2_legs.identity_step(self)
            except ProbeFailure as exc:
                self.failure = {"step": exc.step, "message": exc.message}
            except TransportError as exc:
                self.failure = {"step": "identity", "message": str(exc)}
            else:
                self._run_legs()
        evidence = self._evidence()
        self.evidence_path = b2_evidence.write_evidence(self.evidence_root, self.started_at, evidence)
        return evidence

    def _run_legs(self) -> None:
        for name, body in _LEGS:
            try:
                self.leg(name, body)
            except ProbeFailure:
                break


def _default_command() -> str:
    return " ".join([Path(sys.executable).name, *(shlex.quote(arg) for arg in sys.argv)])


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        sys.stderr.write("usage: b2_probe.py <input.json>\n")
        return 2
    try:
        config = load_config(args[0])
    except ProbeFailure as exc:
        sys.stderr.write(f"c2b probe input error: {exc.message}\n")
        return 2
    probe = Probe(config, input_path=args[0])
    evidence = probe.run()
    sys.stderr.write(f"c2b probe: {evidence['runStatus']} evidence={probe.evidence_path}\n")
    return 0 if evidence["runStatus"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
