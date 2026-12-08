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

import hashlib
import http.cookiejar
import json
import shlex
import ssl
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import subprocess

SCHEMA = "c2b.probe.v1"
DEFAULT_TIMEOUT_SECONDS = 20.0
DEFAULT_POLL_SECONDS = 30.0
POLL_INTERVAL_SECONDS = 2.0
MAX_RESPONSE_BYTES = 1 << 20
ORG_KEYS = ("a", "b")

PROBE_PATH = Path(__file__).resolve()
REPO_ROOT = PROBE_PATH.parents[3]
DEV_TOOL = PROBE_PATH.parents[1] / "dev-tool.sh"
EVIDENCE_ROOT = REPO_ROOT / "engineering" / "evidence" / "c2b"


class ProbeFailure(Exception):
    """A leg did not observe what the contract requires."""

    def __init__(self, step: str, message: str) -> None:
        super().__init__(message)
        self.step = step
        self.message = message


class TransportError(Exception):
    """The transport could not complete the observation."""


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]
    json: Any
    text: str

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())


@dataclass(frozen=True)
class OrgConfig:
    key: str
    pat: str
    org_id: str
    agent_id: str


def _parse_json(text: str) -> Any:
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def _lower_headers(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    try:
        items = headers.items()
    except AttributeError:
        return {}
    return {str(name).lower(): str(value) for name, value in items}


def _looks_like_json(headers: Any) -> bool:
    content_type = _lower_headers(headers).get("content-type", "").lower()
    return "json" in content_type


class EdgeTransport:
    """HTTPS edge client with an in-memory cookie jar.

    ``opener_factory`` exists only so unit tests can point the same client at a
    plain in-process HTTP server without weakening the production constructor:
    when it is omitted the origin must be HTTPS, the CA file must exist, and the
    context keeps hostname checking and ``CERT_REQUIRED``.
    """

    def __init__(
        self,
        edge_origin: str,
        ca_file: str | None,
        timeout_seconds: float,
        opener_factory: Callable[[http.cookiejar.CookieJar], Any] | None = None,
    ) -> None:
        parts = urllib.parse.urlsplit(edge_origin)
        if not parts.scheme or not parts.hostname:
            raise ValueError("edge_origin must be an absolute URL")
        if parts.username or parts.password:
            raise ValueError("edge_origin must not carry user information")
        self._origin = edge_origin.rstrip("/")
        self._timeout = timeout_seconds
        self.cookie_jar = http.cookiejar.CookieJar()
        if opener_factory is None:
            if parts.scheme != "https":
                raise ValueError("edge_origin must use HTTPS")
            if not ca_file or not Path(ca_file).is_file():
                raise ValueError("ca_file must name a readable CA certificate")
            context = ssl.create_default_context(cafile=ca_file)
            context.check_hostname = True
            context.verify_mode = ssl.CERT_REQUIRED
            self._opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=context),
                urllib.request.HTTPCookieProcessor(self.cookie_jar),
            )
        else:
            self._opener = opener_factory(self.cookie_jar)

    def call(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        body: Any = None,
    ) -> Response:
        request_headers = {"Accept": "application/json"}
        request_headers.update(headers or {})
        data: bytes | None = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(
            self._origin + path,
            data=data,
            headers=request_headers,
            method=method.upper(),
        )
        try:
            raw_response = self._opener.open(request, timeout=self._timeout)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read(MAX_RESPONSE_BYTES + 1)
            finally:
                exc.close()
            return self._response(exc.code, exc.headers, raw)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TransportError(f"edge request failed: {type(exc).__name__}") from exc
        try:
            raw = raw_response.read(MAX_RESPONSE_BYTES + 1)
            status = int(getattr(raw_response, "status", raw_response.getcode()))
            response_headers = raw_response.headers
        finally:
            raw_response.close()
        return self._response(status, response_headers, raw)

    @staticmethod
    def _response(status: int, headers: Any, raw: bytes) -> Response:
        if len(raw) > MAX_RESPONSE_BYTES:
            raise TransportError("edge response exceeds the size cap")
        text = raw.decode("utf-8", "replace")
        return Response(
            status=status,
            headers=_lower_headers(headers),
            json=_parse_json(text) if _looks_like_json(headers) else None,
            text=text,
        )


class SubprocessExecutor:
    """The only place the probe starts a process."""

    def run(self, argv: list[str], stdin_text: str, timeout: float) -> Any:
        return subprocess.run(
            argv,
            input=stdin_text,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )


class MemoryTransport:
    """Memory-only adapter client.

    ``executor`` is injected in tests. The default runs the tracked
    ``dev-tool.sh v1 memory-http`` adapter; the request JSON, including the
    bearer header, travels on stdin.
    """

    def __init__(
        self,
        executor: Any | None = None,
        dev_tool: Path = DEV_TOOL,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._executor = executor or SubprocessExecutor()
        # ``dev-tool.sh`` is tracked without the executable bit and the Makefile
        # invokes it through bash, so the adapter is spawned the same way.
        self._argv = ["bash", str(dev_tool), "v1", "memory-http"]
        self._timeout = timeout_seconds

    def call(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        body: Any = None,
    ) -> Response:
        request = {
            "method": method.upper(),
            "path": path,
            "headers": headers or {},
            "body": body,
            "timeout_seconds": self._timeout,
        }
        try:
            completed = self._executor.run(
                list(self._argv),
                json.dumps(request),
                self._timeout + 15.0,
            )
        except subprocess.TimeoutExpired as exc:
            raise TransportError("memory adapter timed out") from exc
        except OSError as exc:
            raise TransportError(f"memory adapter could not start: {type(exc).__name__}") from exc
        if completed.returncode != 0:
            raise TransportError(f"memory adapter exited {completed.returncode}")
        text = (completed.stdout or "").strip()
        try:
            envelope = json.loads(text)
        except ValueError as exc:
            raise TransportError("memory adapter returned no JSON envelope") from exc
        if not isinstance(envelope, dict) or "status" not in envelope:
            raise TransportError("memory adapter envelope has no status")
        status = int(envelope["status"])
        if status == 0:
            error = envelope.get("error") or {}
            kind = error.get("kind") if isinstance(error, dict) else None
            raise TransportError(f"memory adapter transport error: {kind or 'unknown'}")
        return Response(
            status=status,
            headers={str(k).lower(): str(v) for k, v in (envelope.get("headers") or {}).items()},
            json=envelope.get("json"),
            text=str(envelope.get("body_text") or ""),
        )


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ProbeFailure("input", f"cannot read {path.name}: {type(exc).__name__}") from exc
    except ValueError as exc:
        raise ProbeFailure("input", f"{path.name} is not valid JSON") from exc


def _read_secret(path: str, key: str) -> str:
    try:
        value = Path(path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ProbeFailure("input", f"cannot read the PAT file for org {key}: {type(exc).__name__}") from exc
    if not value:
        raise ProbeFailure("input", f"the PAT file for org {key} is empty")
    return value


def _normalize_uuid(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ProbeFailure("input", f"{label} must be a string")
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise ProbeFailure("input", f"{label} is not a UUID") from exc


def load_config(path: str) -> dict[str, Any]:
    raw = _read_json_file(Path(path))
    if not isinstance(raw, dict):
        raise ProbeFailure("input", "the input file must contain a JSON object")
    edge_origin = raw.get("edge_origin")
    if not isinstance(edge_origin, str) or not edge_origin:
        raise ProbeFailure("input", "edge_origin is required")
    parts = urllib.parse.urlsplit(edge_origin)
    if parts.scheme != "https" or not parts.hostname:
        raise ProbeFailure("input", "edge_origin must be an absolute https URL")
    if parts.username or parts.password:
        raise ProbeFailure("input", "edge_origin must not carry user information")
    ca_file = raw.get("ca_file")
    if not isinstance(ca_file, str) or not ca_file:
        raise ProbeFailure("input", "ca_file is required")
    if not Path(ca_file).is_file():
        raise ProbeFailure("input", "ca_file must name a readable CA certificate")
    orgs_raw = raw.get("orgs")
    if not isinstance(orgs_raw, dict):
        raise ProbeFailure("input", "orgs is required")
    orgs: dict[str, OrgConfig] = {}
    for key in ORG_KEYS:
        entry = orgs_raw.get(key)
        if not isinstance(entry, dict):
            raise ProbeFailure("input", f"orgs.{key} is required")
        pat_file = entry.get("pat_file")
        if not isinstance(pat_file, str) or not pat_file:
            raise ProbeFailure("input", f"orgs.{key}.pat_file is required")
        orgs[key] = OrgConfig(
            key=key,
            pat=_read_secret(pat_file, key),
            org_id=_normalize_uuid(entry.get("org_id"), f"orgs.{key}.org_id"),
            agent_id=_normalize_uuid(entry.get("agent_id"), f"orgs.{key}.agent_id"),
        )
    timeout = raw.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    poll = raw.get("poll_seconds", DEFAULT_POLL_SECONDS)
    try:
        timeout_seconds = float(timeout)
        poll_seconds = float(poll)
    except (TypeError, ValueError) as exc:
        raise ProbeFailure("input", "timeout_seconds and poll_seconds must be numbers") from exc
    if timeout_seconds <= 0 or poll_seconds < 0:
        raise ProbeFailure("input", "timeout_seconds must be positive and poll_seconds must not be negative")
    inventory_file = raw.get("inventory_file")
    if inventory_file is not None and not isinstance(inventory_file, str):
        raise ProbeFailure("input", "inventory_file must be a string when provided")
    return {
        "edge_origin": edge_origin,
        "ca_file": ca_file,
        "orgs": orgs,
        "timeout_seconds": timeout_seconds,
        "poll_seconds": poll_seconds,
        "inventory_file": inventory_file,
    }


def _file_digest(path: Path) -> str | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest()


def _common_git_dir(git_dir: Path) -> Path:
    common = git_dir / "commondir"
    if not common.is_file():
        return git_dir
    target = Path(common.read_text(encoding="utf-8").strip())
    return target if target.is_absolute() else (git_dir / target).resolve()


def _resolve_git_dir(repo_root: Path) -> Path:
    dotgit = repo_root / ".git"
    if dotgit.is_dir():
        return dotgit
    text = dotgit.read_text(encoding="utf-8").strip()
    if not text.startswith("gitdir:"):
        raise ValueError("unrecognised .git file")
    target = Path(text.split(":", 1)[1].strip())
    return target if target.is_absolute() else (repo_root / target).resolve()


def _read_head_commit(git_dir: Path) -> str:
    head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    if not head.startswith("ref:"):
        return head
    ref = head.split(":", 1)[1].strip()
    common = _common_git_dir(git_dir)
    for base in (git_dir, common):
        candidate = base / ref
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8").strip()
    packed = common / "packed-refs"
    if packed.is_file():
        for line in packed.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith(("#", "^")):
                continue
            sha, _, name = line.partition(" ")
            if name.strip() == ref:
                return sha
    raise ValueError("HEAD ref was not found")


def _read_index_entries(index_path: Path) -> list[tuple[str, str]] | None:
    data = index_path.read_bytes()
    if data[:4] != b"DIRC":
        raise ValueError("not a git index")
    version, count = struct.unpack(">II", data[4:12])
    if version not in (2, 3):
        return None
    entries: list[tuple[str, str]] = []
    position = 12
    for _ in range(count):
        if position + 62 > len(data):
            raise ValueError("truncated index entry")
        entry_begin = position
        sha = data[entry_begin + 40 : entry_begin + 60].hex()
        flags = struct.unpack(">H", data[entry_begin + 60 : entry_begin + 62])[0]
        path_length = flags & 0x0FFF
        cursor = entry_begin + 62
        if version == 3 and flags & 0x4000:
            cursor += 2
        if path_length == 0x0FFF:
            end = data.index(b"\0", cursor)
            raw_path = data[cursor:end]
            # The terminator is already consumed, so only alignment remains.
            padded = (end + 1 - entry_begin + 7) & ~7
        else:
            raw_path = data[cursor : cursor + path_length]
            # Git terminates a short path with at least one NUL and pads the
            # whole entry to a multiple of eight. Rounding ``62 + len`` alone is
            # wrong when that is already a multiple of eight: the terminator
            # then costs a full eight bytes and the next entry starts eight
            # bytes later than this arithmetic would say.
            padded = (cursor + path_length + 1 - entry_begin + 7) & ~7
        entries.append((raw_path.decode("utf-8", "replace"), sha))
        position = entry_begin + padded
    return entries


def source_identity(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Commit and, when tracked content differs, a digest of that difference."""
    try:
        git_dir = _resolve_git_dir(repo_root)
        commit = _read_head_commit(git_dir)
    except (OSError, ValueError) as exc:
        return {
            "commit": None,
            "dirty": None,
            "dirty_digest": None,
            "dirty_basis": f"unavailable: {type(exc).__name__}",
        }
    try:
        entries = _read_index_entries(git_dir / "index")
    except (OSError, ValueError, struct.error):
        entries = None
    if entries is None:
        return {
            "commit": commit,
            "dirty": None,
            "dirty_digest": None,
            "dirty_basis": "index_unreadable",
        }
    changed: list[tuple[str, str]] = []
    for relative, recorded in entries:
        candidate = repo_root / relative
        try:
            data = candidate.read_bytes()
        except OSError:
            changed.append((relative, "missing"))
            continue
        actual = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        if actual != recorded:
            changed.append((relative, actual))
    if not changed:
        return {
            "commit": commit,
            "dirty": False,
            "dirty_digest": None,
            "dirty_basis": "tracked_index_vs_worktree",
        }
    digest = hashlib.sha256()
    for relative, value in sorted(changed):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(value.encode("utf-8"))
        digest.update(b"\n")
    return {
        "commit": commit,
        "dirty": True,
        "dirty_digest": digest.hexdigest(),
        "dirty_basis": "tracked_index_vs_worktree",
    }


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _default_edge_factory(edge_origin: str, ca_file: str | None, timeout: float) -> EdgeTransport:
    return EdgeTransport(edge_origin, ca_file, timeout)


class Probe:
    def __init__(
        self,
        config: dict[str, Any],
        *,
        input_path: str,
        command: str | None = None,
        edge_factory: Callable[[str, str | None, float], Any] = _default_edge_factory,
        memory_transport: Any | None = None,
        executor: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        utcnow: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        identity: dict[str, Any] | None = None,
        evidence_root: Path = EVIDENCE_ROOT,
    ) -> None:
        self.config = config
        self.input_path = input_path
        self.command = command or _default_command()
        self._edge_factory = edge_factory
        self._memory = memory_transport or MemoryTransport(
            executor=executor,
            timeout_seconds=config["timeout_seconds"],
        )
        self._sleep = sleep
        self._monotonic = monotonic
        self._utcnow = utcnow
        self._identity = identity
        self._evidence_root = evidence_root
        self._orgs: dict[str, OrgConfig] = config["orgs"]
        self._transports: dict[str, Any] = {}
        self._legs: dict[str, Any] = {}
        self._failure: dict[str, str] | None = None
        self._secrets: list[str] = [org.pat for org in self._orgs.values()]
        self._started_at = utcnow()
        self._started_monotonic = monotonic()
        self._run_tag = uuid.uuid4().hex[:12]
        self._marker = (
            f"c2b probe {self._run_tag}: the office pantry stocks blue ceramic mugs for coffee."
        )
        self._b_marker = f"c2b probe {self._run_tag}: tenant b keeps a red stapler on the desk."
        self._secrets.extend((self._marker, self._b_marker))
        self._memory_id: str | None = None
        self._b_memory_id: str | None = None
        self._inventory_record: dict[str, Any] = {"status": "not_provided"}
        self._identity_record: dict[str, Any] | None = None

    # -- evidence ---------------------------------------------------------

    def _leg(self, name: str, body: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        started = self._monotonic()
        try:
            detail = body()
        except ProbeFailure as exc:
            self._legs[name] = {
                "status": "fail",
                "message": exc.message,
                "elapsed_seconds": round(self._monotonic() - started, 3),
            }
            self._failure = {"step": exc.step, "message": exc.message}
            raise
        except TransportError as exc:
            message = str(exc)
            self._legs[name] = {
                "status": "fail",
                "message": message,
                "elapsed_seconds": round(self._monotonic() - started, 3),
            }
            self._failure = {"step": name, "message": message}
            raise ProbeFailure(name, message) from exc
        self._legs[name] = {
            "status": "pass",
            **detail,
            "elapsed_seconds": round(self._monotonic() - started, 3),
        }
        return detail

    def _require(self, condition: bool, step: str, message: str) -> None:
        if not condition:
            raise ProbeFailure(step, message)

    def _org(self, key: str) -> OrgConfig:
        return self._orgs[key]

    def _edge(self, key: str) -> Any:
        return self._transports[key]

    # -- identity ---------------------------------------------------------

    def _identity_step(self) -> None:
        record: dict[str, Any] = {}
        for key in ORG_KEYS:
            org = self._org(key)
            try:
                transport = self._edge_factory(
                    self.config["edge_origin"],
                    self.config["ca_file"],
                    self.config["timeout_seconds"],
                )
            except (ValueError, OSError) as exc:
                raise ProbeFailure(
                    "input",
                    f"the edge transport could not be created: {type(exc).__name__}",
                ) from exc
            self._transports[key] = transport
            login = transport.call(
                "POST",
                "/api/operator/session/login",
                headers={"Content-Type": "application/json"},
                body={"pat": org.pat},
            )
            self._require(login.status == 200, "identity", f"org {key} login returned {login.status}")
            payload = login.json if isinstance(login.json, dict) else {}
            # The login response carries the API's own org claim for this
            # credential, relayed by the BFF unchanged.
            org_matches = str(payload.get("org_id", "")).lower() == org.org_id
            self._require(org_matches, "identity", f"org {key} login identity does not match")
            # The context route strips org_id before it reaches the browser, so
            # it proves the session works, not which org it is bound to. The org
            # claim above and the org-scoped agent read below carry that proof.
            context = transport.call("GET", "/api/operator/context")
            self._require(context.status == 200, "identity", f"org {key} context returned {context.status}")
            # The agent read is scoped to the session's org, so a 200 for this id
            # proves the agent belongs to the org the login just claimed.
            agent = transport.call("GET", f"/api/operator/agents/{org.agent_id}")
            self._require(agent.status == 200, "identity", f"org {key} agent read returned {agent.status}")
            agent_body = agent.json if isinstance(agent.json, dict) else {}
            agent_matches = str(agent_body.get("id", "")).lower() == org.agent_id
            self._require(agent_matches, "identity", f"org {key} agent identity does not match")
            record[key] = {
                "org_id_matches": org_matches,
                "context_status": context.status,
                "agent_id_matches": agent_matches,
            }
        self._identity_record = record

    # -- memory helpers ---------------------------------------------------

    def _search(self, query: str, extra_headers: dict[str, str] | None = None) -> Response:
        org = self._org("a")
        headers = {
            "Authorization": f"Bearer {org.pat}",
            "Content-Type": "application/json",
        }
        headers.update(extra_headers or {})
        return self._memory.call(
            "POST",
            "/v1/memories/search",
            headers=headers,
            body={"agent_id": org.agent_id, "query": query, "limit": 10},
        )

    @staticmethod
    def _find_hit(response: Response, memory_id: str) -> dict[str, Any] | None:
        data = response.json.get("data") if isinstance(response.json, dict) else None
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            return None
        for item in results:
            if not isinstance(item, dict):
                continue
            memory = item.get("memory") if isinstance(item.get("memory"), dict) else {}
            if str(memory.get("id", "")).lower() == memory_id:
                return item
        return None

    def _write_memory(self, org_key: str, content: str) -> Response:
        org = self._org(org_key)
        return self._memory.call(
            "POST",
            "/v1/memories",
            headers={
                "Authorization": f"Bearer {org.pat}",
                "Content-Type": "application/json",
                "X-Idempotency-Key": str(uuid.uuid4()),
            },
            body={
                "agent_id": org.agent_id,
                "content": content,
                "category": "factual",
                "confidence": 0.9,
                "visibility": "agent",
                "tags": ["c2b-probe"],
            },
        )

    # -- legs -------------------------------------------------------------

    def _leg_write(self) -> dict[str, Any]:
        org = self._org("a")
        response = self._write_memory("a", self._marker)
        self._require(response.status == 201, "write", f"write returned {response.status}")
        data = response.json.get("data") if isinstance(response.json, dict) else None
        if not isinstance(data, dict):
            raise ProbeFailure("write", "write response has no data object")
        memory_id = data.get("id")
        self._require(isinstance(memory_id, str) and bool(memory_id), "write", "write returned no data.id")
        org_matches = str(data.get("org_id", "")).lower() == org.org_id
        agent_matches = str(data.get("agent_id", "")).lower() == org.agent_id
        self._require(org_matches, "write", "write echoed an unexpected org_id")
        self._require(agent_matches, "write", "write echoed an unexpected agent_id")
        self._memory_id = memory_id
        unauthenticated = self._memory.call(
            "POST",
            "/v1/memories",
            headers={"Content-Type": "application/json"},
            body={
                "agent_id": org.agent_id,
                "content": "unauthenticated probe write",
                "category": "factual",
            },
        )
        self._require(unauthenticated.status == 401, "write", f"unauthenticated write returned {unauthenticated.status}")
        return {
            "http_status": response.status,
            "memory_id": memory_id,
            "org_id_matches": org_matches,
            "agent_id_matches": agent_matches,
            "unauthenticated_status": unauthenticated.status,
        }

    def _leg_search(self) -> dict[str, Any]:
        self._require(self._memory_id is not None, "search", "the write leg produced no memory id")
        memory_id = self._memory_id
        paraphrase = "Where are the blue ceramic mugs kept in the office kitchen?"
        response = self._search(paraphrase)
        self._require(response.status == 200, "search", f"search returned {response.status}")
        hit = self._find_hit(response, memory_id)
        self._require(hit is not None, "search", "paraphrase search did not return the written memory")
        rank = hit.get("rank")
        self._require(rank == 1, "search", f"paraphrase hit rank was {rank}, expected 1")
        similarity = hit.get("similarity")
        self._require(isinstance(similarity, (int, float)), "search", "paraphrase hit has no similarity")
        similarity = float(similarity)
        self._require(0.5 < similarity < 0.999, "search", f"paraphrase similarity {similarity} is outside (0.5, 0.999)")

        control = self._search(self._marker)
        self._require(control.status == 200, "search", f"control search returned {control.status}")
        control_hit = self._find_hit(control, memory_id)
        control_record = {
            "found": control_hit is not None,
            "rank": control_hit.get("rank") if control_hit else None,
            "similarity": round(float(control_hit.get("similarity")), 4)
            if control_hit and isinstance(control_hit.get("similarity"), (int, float))
            else None,
        }

        mismatch = self._search(paraphrase, {"X-Ibex-Org-Id": str(uuid.uuid4())})
        self._require(mismatch.status == 403, "search", f"org-mismatch search returned {mismatch.status}")
        mismatch_body = mismatch.json if isinstance(mismatch.json, dict) else {}
        detail = mismatch_body.get("detail") if isinstance(mismatch_body.get("detail"), dict) else {}
        self._require(detail.get("code") == "ORG_MISMATCH", "search", "org-mismatch search did not report ORG_MISMATCH")

        without_header = self._search(paraphrase)
        self._require(without_header.status == 200, "search", f"search without the org header returned {without_header.status}")
        found_without_header = self._find_hit(without_header, memory_id) is not None
        self._require(found_without_header, "search", "search without the org header did not find the memory")
        return {
            "http_status": response.status,
            "paraphrase_rank": rank,
            "paraphrase_similarity": round(similarity, 4),
            "control": control_record,
            "org_mismatch_status": mismatch.status,
            "org_mismatch_code": detail.get("code"),
            "without_header_status": without_header.status,
            "without_header_found": found_without_header,
        }

    def _chat(self, *headers: tuple[str, str], content: str) -> Response:
        org = self._org("a")
        merged = {
            "Authorization": f"Bearer {org.pat}",
            "X-IBEX-Agent-ID": org.agent_id,
            "Content-Type": "application/json",
        }
        merged.update(dict(headers))
        return self._edge("a").call(
            "POST",
            "/v1/chat/completions",
            headers=merged,
            body={"model": "gpt-4o", "messages": [{"role": "user", "content": content}]},
        )

    def _trace_window(self) -> dict[str, str]:
        return {
            "started_after": _iso(self._started_at - timedelta(seconds=60)),
            "started_before": _iso(self._utcnow() + timedelta(seconds=60)),
        }

    def _trace_list(self, request_id: str) -> Response:
        query = urllib.parse.urlencode(
            {
                "request_id": request_id,
                "started_after": self._trace_window()["started_after"],
                "started_before": self._trace_window()["started_before"],
                "limit": "100",
            }
        )
        return self._edge("a").call("GET", f"/api/operator/traces?{query}")

    def _poll_trace(self, step: str, request_id: str) -> dict[str, Any]:
        org = self._org("a")
        deadline = self._monotonic() + float(self.config["poll_seconds"])
        attempts = 0
        retries_503 = 0
        while True:
            attempts += 1
            response = self._trace_list(request_id)
            if response.status == 503:
                retries_503 += 1
            elif response.status != 200:
                raise ProbeFailure(step, f"trace list returned {response.status}")
            else:
                payload = response.json
                if not isinstance(payload, dict):
                    raise ProbeFailure(step, "trace list response is not a JSON object")
                items = payload.get("items")
                if not isinstance(items, list):
                    raise ProbeFailure(step, "trace list response has no items array")
                matches = [
                    item
                    for item in items
                    if isinstance(item, dict)
                    and str(item.get("request_id", "")) == request_id
                ]
                if len(matches) > 1:
                    raise ProbeFailure(step, "trace list returned more than one matching item")
                if len(matches) == 1:
                    item = matches[0]
                    # ``agent_id`` is nullable in the trace DTO, so an absent
                    # value is recorded rather than failed; a present value that
                    # names another agent is a tenant mix-up and fails the leg.
                    observed_agent = item.get("agent_id")
                    if observed_agent is not None:
                        self._require(
                            str(observed_agent).lower() == org.agent_id,
                            step,
                            "trace item agent_id does not match the expected agent",
                        )
                    return {
                        "item": item,
                        "attempts": attempts,
                        "retries_503": retries_503,
                        "agent_id_matches": observed_agent is not None,
                    }
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                if retries_503:
                    raise ProbeFailure(step, "trace list kept returning 503 until the poll window elapsed")
                raise ProbeFailure(step, "the trace was not observable before the poll window elapsed")
            self._sleep(min(POLL_INTERVAL_SECONDS, remaining))

    def _trace_detail(self, step: str, run_id: str) -> dict[str, Any]:
        deadline = self._monotonic() + float(self.config["poll_seconds"])
        while True:
            response = self._edge("a").call("GET", f"/api/operator/traces/runs/{run_id}")
            if response.status == 503:
                remaining = deadline - self._monotonic()
                if remaining <= 0:
                    raise ProbeFailure(step, "trace detail kept returning 503 until the poll window elapsed")
                self._sleep(min(POLL_INTERVAL_SECONDS, remaining))
                continue
            if response.status != 200:
                raise ProbeFailure(step, f"trace detail returned {response.status}")
            if not isinstance(response.json, dict):
                raise ProbeFailure(step, "trace detail response is not a JSON object")
            return response.json

    def _leg_chat(self) -> dict[str, Any]:
        org = self._org("a")
        request_id = str(uuid.uuid4())
        response = self._chat(
            ("X-Request-ID", request_id),
            ("Idempotency-Key", str(uuid.uuid4())),
            content="What did the team note about the mugs kept in the office kitchen?",
        )
        self._require(response.status == 200, "chat", f"chat returned {response.status}")
        self._require(
            response.header("x-request-id") == request_id,
            "chat",
            "chat did not echo the request id",
        )
        self._require(
            response.header("x-ibex-context-fallback") == "false",
            "chat",
            f"chat reported context fallback {response.header('x-ibex-context-fallback')!r}",
        )
        injected_raw = response.header("x-ibex-memories-injected")
        try:
            injected = int(injected_raw or "-1")
        except ValueError:
            injected = -1
        self._require(injected >= 1, "chat", f"chat injected {injected} memories, expected at least 1")

        observed = self._poll_trace("chat", request_id)
        item = observed["item"]
        run_id = item.get("run_id")
        self._require(isinstance(run_id, str) and bool(run_id), "chat", "trace item has no run_id")
        detail = self._trace_detail("chat", run_id)
        candidates = detail.get("candidates")
        if not isinstance(candidates, list):
            raise ProbeFailure("chat", "trace detail has no candidates array")
        self._require(self._memory_id is not None, "chat", "the write leg produced no memory id")
        attributed = [
            candidate
            for candidate in candidates
            if isinstance(candidate, dict)
            and str(candidate.get("memory_id", "")).lower() == self._memory_id
            and candidate.get("exclusion") == "included"
            and candidate.get("final_rank") is not None
        ]
        self._require(
            bool(attributed),
            "chat",
            "the written memory was not an included, ranked trace candidate",
        )
        return {
            "http_status": response.status,
            "request_id_echoed": True,
            "context_fallback": response.header("x-ibex-context-fallback"),
            "memories_injected": injected,
            "run_id": run_id,
            "trace_attempts": observed["attempts"],
            "trace_retries_503": observed["retries_503"],
            "attributed_candidates": len(attributed),
            "final_rank": attributed[0].get("final_rank"),
        }

    def _memory_read(self, org_key: str, memory_id: str) -> Response:
        return self._edge(org_key).call("GET", f"/api/operator/memories/{memory_id}")

    def _leg_console(self) -> dict[str, Any]:
        self._require(self._memory_id is not None, "console", "the write leg produced no memory id")
        b_fixture = self._write_memory("b", self._b_marker)
        self._require(b_fixture.status == 201, "console", f"tenant B fixture write returned {b_fixture.status}")
        fixture_data = b_fixture.json.get("data") if isinstance(b_fixture.json, dict) else None
        if not isinstance(fixture_data, dict):
            raise ProbeFailure("console", "tenant B fixture response has no data object")
        b_id = fixture_data.get("id")
        self._require(isinstance(b_id, str) and bool(b_id), "console", "tenant B fixture has no id")
        self._b_memory_id = b_id
        b = self._org("b")

        own = self._memory_read("a", self._memory_id)
        self._require(own.status == 200, "console", f"org A own-memory read returned {own.status}")
        own_body = own.json if isinstance(own.json, dict) else {}
        own_matches = (
            str(own_body.get("id", "")).lower() == self._memory_id
            and str(own_body.get("agent_id", "")).lower() == self._org("a").agent_id
            and own_body.get("tombstoned") is False
        )
        self._require(own_matches, "console", "org A own-memory read did not match its identity")

        foreign = self._memory_read("a", b_id)
        self._require(foreign.status == 404, "console", f"org A read of org B memory returned {foreign.status}")
        payload = foreign.text.lower()
        request_url = f"/api/operator/memories/{b_id}".lower()
        without_url_echo = payload.replace(request_url, "")
        self._require(b.org_id not in without_url_echo, "console", "the foreign 404 payload leaked tenant B's org id")
        self._require(b.agent_id not in without_url_echo, "console", "the foreign 404 payload leaked tenant B's agent id")
        self._require(b_id.lower() not in without_url_echo, "console", "the foreign 404 payload leaked tenant B's memory id")

        b_own = self._memory_read("b", b_id)
        self._require(b_own.status == 200, "console", f"org B own-memory read returned {b_own.status}")
        b_body = b_own.json if isinstance(b_own.json, dict) else {}
        b_matches = str(b_body.get("id", "")).lower() == b_id and str(b_body.get("agent_id", "")).lower() == b.agent_id
        self._require(b_matches, "console", "org B own-memory read did not match its identity")

        a_again = self._memory_read("a", self._memory_id)
        self._require(a_again.status == 200, "console", f"org A re-read returned {a_again.status}")
        b_again = self._memory_read("b", b_id)
        self._require(b_again.status == 200, "console", f"org B re-read returned {b_again.status}")
        return {
            "own_status": own.status,
            "own_identity_matches": own_matches,
            "foreign_status": foreign.status,
            "foreign_leaked_identifiers": False,
            "b_own_status": b_own.status,
            "b_own_identity_matches": b_matches,
            "a_reread_status": a_again.status,
            "b_reread_status": b_again.status,
        }

    def _leg_skip(self) -> dict[str, Any]:
        request_id = str(uuid.uuid4())
        response = self._chat(
            ("X-Request-ID", request_id),
            ("Idempotency-Key", str(uuid.uuid4())),
            ("X-IBEX-Skip-Memory", "true"),
            content="This turn must not include any stored memory.",
        )
        self._require(response.status == 200, "skip", f"skip chat returned {response.status}")
        observed = self._poll_trace("skip", request_id)
        item = observed["item"]
        run_id = item.get("run_id")
        self._require(isinstance(run_id, str) and bool(run_id), "skip", "skip trace item has no run_id")
        detail = self._trace_detail("skip", run_id)
        candidates = detail.get("candidates")
        if not isinstance(candidates, list):
            raise ProbeFailure("skip", "skip trace detail has no candidates array")
        self._require(not candidates, "skip", "skip trace detail carried candidates")
        sections = detail.get("unavailable_sections")
        if not isinstance(sections, list):
            raise ProbeFailure("skip", "skip trace detail has no unavailable_sections array")
        self._require("candidates" in sections, "skip", "skip trace did not mark candidates unavailable")
        self._require(
            "score_explanation" in sections,
            "skip",
            "skip trace did not mark score_explanation unavailable",
        )
        return {
            "http_status": response.status,
            "run_id": run_id,
            "trace_attempts": observed["attempts"],
            "trace_retries_503": observed["retries_503"],
            "candidates": 0,
            "unavailable_sections": sorted(str(section) for section in sections),
        }

    def _leg_auth(self) -> dict[str, Any]:
        request_id = str(uuid.uuid4())
        unauthenticated = self._edge("a").call(
            "POST",
            "/v1/chat/completions",
            headers={
                "X-IBEX-Agent-ID": self._org("a").agent_id,
                "X-Request-ID": request_id,
                "Idempotency-Key": str(uuid.uuid4()),
                "Content-Type": "application/json",
            },
            body={"model": "gpt-4o", "messages": [{"role": "user", "content": "unauthenticated probe"}]},
        )
        self._require(unauthenticated.status == 401, "auth", f"unauthenticated chat returned {unauthenticated.status}")

        # _chat always sends org A's token; send B's agent with it directly.
        cross_org = self._edge("a").call(
            "POST",
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {self._org('a').pat}",
                "X-IBEX-Agent-ID": self._org("b").agent_id,
                "X-Request-ID": str(uuid.uuid4()),
                "Idempotency-Key": str(uuid.uuid4()),
                "Content-Type": "application/json",
            },
            body={"model": "gpt-4o", "messages": [{"role": "user", "content": "cross-org agent probe"}]},
        )
        self._require(cross_org.status == 403, "auth", f"cross-org agent chat returned {cross_org.status}")

        own_agent = self._chat(
            ("X-Request-ID", str(uuid.uuid4())),
            ("Idempotency-Key", str(uuid.uuid4())),
            content="own agent probe",
        )
        self._require(own_agent.status == 200, "auth", f"own-agent chat returned {own_agent.status}")
        return {
            "unauthenticated_status": unauthenticated.status,
            "cross_org_status": cross_org.status,
            "own_agent_status": own_agent.status,
        }

    # -- run --------------------------------------------------------------

    def _inventory(self) -> dict[str, Any]:
        inventory_file = self.config.get("inventory_file")
        if not inventory_file:
            return {"status": "not_provided"}
        path = Path(inventory_file)
        digest = _file_digest(path)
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

    def _evidence(self) -> dict[str, Any]:
        elapsed = round(self._monotonic() - self._started_monotonic, 3)
        if self._failure is None:
            run_status = "complete"
        elif self._legs.get("write", {}).get("status") == "pass":
            run_status = "partial"
        else:
            run_status = "aborted"
        identity = self._identity if self._identity is not None else source_identity()
        evidence = {
            "schema": SCHEMA,
            "generated_at": _iso(self._started_at),
            "command": self.command,
            "source": identity,
            "image_inventory": self._inventory_record,
            "ca_sha256": _file_digest(Path(self.config["ca_file"])),
            "input": {
                "edge_origin": self.config["edge_origin"],
                "timeout_seconds": self.config["timeout_seconds"],
                "poll_seconds": self.config["poll_seconds"],
                "orgs": {
                    key: {"org_id": org.org_id, "agent_id": org.agent_id}
                    for key, org in self._orgs.items()
                },
                "inventory_file": self.config.get("inventory_file"),
            },
            "identity": getattr(self, "_identity_record", None),
            "legs": self._legs,
            "runStatus": run_status,
            "failure": self._failure,
            "elapsed_seconds": elapsed,
        }
        return _scrub(evidence, self._secrets)

    def _write_evidence(self, evidence: dict[str, Any]) -> Path:
        commit = (evidence.get("source") or {}).get("commit") or "unknown"
        stamp = self._started_at.strftime("%Y%m%dT%H%M%SZ")
        directory = self._evidence_root / f"{stamp}-{commit[:12]}"
        directory.mkdir(parents=True, exist_ok=True)
        json_path = directory / "run.json"
        json_path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (directory / "run.md").write_text(_markdown(evidence), encoding="utf-8")
        return json_path

    def run(self) -> dict[str, Any]:
        try:
            self._inventory_record = self._inventory()
        except ProbeFailure as exc:
            self._failure = {"step": exc.step, "message": exc.message}
        else:
            try:
                self._identity_step()
            except ProbeFailure as exc:
                self._failure = {"step": exc.step, "message": exc.message}
            except TransportError as exc:
                self._failure = {"step": "identity", "message": str(exc)}
            else:
                for name, body in (
                    ("write", self._leg_write),
                    ("search", self._leg_search),
                    ("chat", self._leg_chat),
                    ("console", self._leg_console),
                    ("skip", self._leg_skip),
                    ("auth", self._leg_auth),
                ):
                    try:
                        self._leg(name, body)
                    except ProbeFailure:
                        break
        evidence = self._evidence()
        self._evidence_path = self._write_evidence(evidence)
        return evidence


def _scrub(value: Any, secrets: list[str]) -> Any:
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[redacted]")
        return value
    if isinstance(value, list):
        return [_scrub(item, secrets) for item in value]
    if isinstance(value, dict):
        return {key: _scrub(item, secrets) for key, item in value.items()}
    return value


def _markdown(evidence: dict[str, Any]) -> str:
    lines = [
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
    inventory = evidence.get("image_inventory") or {}
    if inventory.get("status") == "declared":
        lines.append(f"- image inventory: declared, sha256 {inventory.get('sha256')}")
    else:
        lines.append("- image inventory: not provided")
    identity = evidence.get("identity") or {}
    lines.extend(["", "## Identity", ""])
    for key in ORG_KEYS:
        entry = identity.get(key) or {}
        lines.append(
            f"- org {key}: org_id_matches={entry.get('org_id_matches')} "
            f"agent_id_matches={entry.get('agent_id_matches')}"
        )
    lines.extend(["", "## Legs", "", "| leg | status | observation |", "|---|---|---|"])
    for name, leg in evidence.get("legs", {}).items():
        observation = leg.get("message") if leg.get("status") == "fail" else _observation(leg)
        lines.append(f"| {name} | {leg.get('status')} | {observation} |")
    if evidence.get("failure"):
        lines.extend(
            [
                "",
                "## Failure",
                "",
                f"- step: {evidence['failure'].get('step')}",
                f"- message: {evidence['failure'].get('message')}",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def _observation(leg: dict[str, Any]) -> str:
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
    sys.stderr.write(
        f"c2b probe: {evidence['runStatus']} evidence={probe._evidence_path}\n"
    )
    return 0 if evidence["runStatus"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
