"""Bounded HTTP and subprocess transports for the C2B probe.

``EdgeTransport`` talks to the edge origin over HTTPS with certificate
verification. ``MemoryTransport`` drives the fixed ``dev-tool.sh v1 memory-http``
adapter. Both bound the response size and the wall-clock time, and the HTTPS
client refuses to follow a redirect that would carry its credentials to another
origin.
"""

from __future__ import annotations

import contextlib
import http.client
import http.cookiejar
import json
import ssl
import time
import subprocess  # nosec B404 - fixed argv (git and bash + repo dev-tool), no shell, no user input
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import b2_constants as const
from b2_errors import TransportError


@dataclass(frozen=True)
class _EdgeRequest:
    method: str
    path: str
    headers: dict[str, str] | None
    body: Any
    timeout: float | None


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]
    json: Any
    text: str

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())


_READ_CHUNK = 65536


def _set_read_timeout(source: Any, seconds: float) -> None:
    """Bound the next socket read by the remaining total budget."""
    sock = getattr(getattr(getattr(source, "fp", None), "raw", None), "_sock", None)
    if sock is None:
        return
    # A socket already closed by the peer raises here; that is not the failure
    # this read reports, and the read itself then fails on its own.
    with contextlib.suppress(OSError):
        sock.settimeout(max(seconds, 0.001))


def _read_chunk(source: Any, limit: int) -> bytes:
    """One incremental read: at most a single socket receive.

    A buffered ``read(n)`` on a real ``HTTPResponse`` performs several receives
    before it returns, so a peer that drips a byte inside each per-receive
    timeout keeps one call alive past the deadline. ``read1`` stops after a
    single receive, so the loop can recheck the remaining budget between them.
    A body reader that cannot do that (no ``read1``, or a chunked body on an
    interpreter without ``_read1_chunked``) keeps the plain bounded read.
    """
    reader = getattr(source, "read1", None)
    if reader is None:
        return source.read(limit)
    try:
        return reader(limit)
    except NotImplementedError:
        return source.read(limit)


def _close_quietly(source: Any) -> None:
    """Close the response; a close failure must not replace the deadline error."""
    with contextlib.suppress(Exception):
        source.close()


def _read_body(source: Any, label: str, deadline: float) -> bytes:
    """Read a body until EOF, the size cap, or the monotonic deadline.

    A per-socket timeout does not bound the total: a peer that sends one byte
    before each timeout expires can keep a single ``read`` alive indefinitely.
    Every read is given only the time left in the request, so the total wait is
    the deadline plus at most one small read, and the response is closed when
    the deadline expires.
    """
    chunks: list[bytes] = []
    remaining = const.MAX_RESPONSE_BYTES + 1
    while remaining > 0:
        budget = deadline - time.monotonic()
        if budget <= 0:
            _close_quietly(source)
            raise TransportError(f"{label} exceeded the request deadline")
        _set_read_timeout(source, budget)
        try:
            chunk = _read_chunk(source, min(_READ_CHUNK, remaining))
        except (OSError, http.client.HTTPException) as exc:
            # Normalise every read failure into one sanitized type so a leg
            # records that the transport failed rather than losing the observation.
            raise TransportError(f"{label} read failed: {type(exc).__name__}") from exc
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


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
    return "json" in _lower_headers(headers).get("content-type", "").lower()


class RedirectRefusingHandler(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: the edge transport never re-sends a request.

    ``urllib`` would otherwise carry the method, body and bearer header to the
    ``Location`` URL. Every 3xx — same-origin or cross-origin — is refused with
    the transport's sanitized error before a follow-up request is made.
    """

    def redirect_request(self, *redirect):
        # ``urllib`` calls this with a fixed six-value protocol; raising here
        # stops the chain before it builds or sends the follow-up request.
        raise TransportError("refused a redirect")


def _require_origin(parts: urllib.parse.SplitResult) -> None:
    if not parts.scheme or not parts.hostname:
        raise ValueError("edge_origin must be an absolute URL")
    if parts.username or parts.password:
        raise ValueError("edge_origin must not carry user information")


def _tls_context(ca_file: str | None) -> ssl.SSLContext:
    if not ca_file or not Path(ca_file).is_file():
        raise ValueError("ca_file must name a readable CA certificate")
    context = ssl.create_default_context(cafile=ca_file)
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    return context


def _build_opener(origin: str, ca_file, jar, opener_factory):
    if opener_factory is not None:
        return opener_factory(jar)
    if urllib.parse.urlsplit(origin).scheme != "https":
        raise ValueError("edge_origin must use HTTPS")
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_tls_context(ca_file)),
        urllib.request.HTTPCookieProcessor(jar),
        RedirectRefusingHandler(),
    )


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
        _require_origin(urllib.parse.urlsplit(edge_origin))
        self._origin = edge_origin.rstrip("/")
        self._timeout = timeout_seconds
        self.cookie_jar = http.cookiejar.CookieJar()
        self._opener = _build_opener(self._origin, ca_file, self.cookie_jar, opener_factory)

    def call(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        body: Any = None,
    ) -> Response:
        return self._send(_EdgeRequest(method, path, headers, body, None))

    def call_bounded(self, method: str, path: str, timeout: float) -> Response:
        """A bodiless call with a caller-supplied budget, used by the poll loops."""
        return self._send(_EdgeRequest(method, path, None, None, timeout))

    def _send(self, call: _EdgeRequest) -> Response:
        request_headers = {"Accept": "application/json"}
        request_headers.update(call.headers or {})
        data: bytes | None = None
        if call.body is not None:
            data = json.dumps(call.body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(
            self._origin + call.path,
            data=data,
            headers=request_headers,
            method=call.method.upper(),
        )
        budget = self._timeout if call.timeout is None else max(min(call.timeout, self._timeout), 0.001)
        deadline = time.monotonic() + budget
        try:
            raw_response = self._opener.open(request, timeout=budget)
        except urllib.error.HTTPError as exc:
            return self._error_response(exc, deadline)
        # TimeoutError and urllib.error.URLError are OSError subclasses; listing
        # them again is redundant, not wider.
        except (OSError, http.client.HTTPException) as exc:
            # BadStatusLine and other protocol errors are not OSError and would
            # otherwise escape Probe.run before the evidence is written.
            raise TransportError(f"edge request failed: {type(exc).__name__}") from exc
        try:
            raw = _read_body(raw_response, "edge response", deadline)
            status = int(getattr(raw_response, "status", raw_response.getcode()))
            response_headers = raw_response.headers
        finally:
            raw_response.close()
        return self._response(status, response_headers, raw)

    @staticmethod
    def _error_response(exc: urllib.error.HTTPError, deadline: float) -> Response:
        # A readable error body is evidence and must survive: it is returned as a
        # normal response. A read that fails mid-body (timeout, truncation) is a
        # transport failure, never an empty body.
        try:
            raw = _read_body(exc, "edge error response", deadline)
        finally:
            exc.close()
        return EdgeTransport._response(exc.code, exc.headers, raw)

    @staticmethod
    def _response(status: int, headers: Any, raw: bytes) -> Response:
        if len(raw) > const.MAX_RESPONSE_BYTES:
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
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit, python.django.security.injection.command.subprocess-injection.subprocess-injection
        return subprocess.run(  # nosec B603 B607 - fixed argv (bash + repo dev-tool + static subcommand); no shell, request on stdin
            argv,
            input=stdin_text,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )


def _stdout_json(stdout: str | None) -> Any:
    try:
        return json.loads((stdout or "").strip())
    except ValueError as exc:
        raise TransportError("memory adapter returned no JSON envelope") from exc


def _completed_envelope(completed: Any) -> dict[str, Any]:
    if completed.returncode != 0:
        raise TransportError(f"memory adapter exited {completed.returncode}")
    envelope = _stdout_json(completed.stdout)
    if not isinstance(envelope, dict) or "status" not in envelope:
        raise TransportError("memory adapter envelope has no status")
    return envelope


def _envelope_response(envelope: dict[str, Any]) -> Response:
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


class MemoryTransport:
    """Memory-only adapter client.

    ``executor`` is injected in tests. The default runs the tracked
    ``dev-tool.sh v1 memory-http`` adapter; the request JSON, including the
    bearer header, travels on stdin.
    """

    def __init__(
        self,
        executor: Any | None = None,
        dev_tool: Path = const.DEV_TOOL,
        timeout_seconds: float = const.DEFAULT_TIMEOUT_SECONDS,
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
        return _envelope_response(self._invoke(self._request(method, path, headers, body)))

    def _request(self, method: str, path: str, headers, body) -> dict[str, Any]:
        return {
            "method": method.upper(),
            "path": path,
            "headers": headers or {},
            "body": body,
            "timeout_seconds": self._timeout,
        }

    def _invoke(self, request: dict[str, Any]) -> dict[str, Any]:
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
        return _completed_envelope(completed)
