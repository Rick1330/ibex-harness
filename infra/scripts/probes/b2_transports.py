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
import socket
import ssl
import threading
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


def _socket_of(source: Any) -> Any:
    """The socket behind a body, when the body has one.

    ``HTTPResponse.fp`` is the buffered reader; a ``urllib.error.HTTPError``
    wraps the response itself in ``.fp``, so an error body needs one more hop
    before the watchdog can reach the socket.
    """
    sock = getattr(getattr(getattr(source, "fp", None), "raw", None), "_sock", None)
    if sock is not None:
        return sock
    inner = getattr(source, "fp", None)
    if inner is None or inner is source:
        return None
    return getattr(getattr(getattr(inner, "fp", None), "raw", None), "_sock", None)


def _set_read_timeout(source: Any, seconds: float) -> None:
    """Bound the next socket receive by the remaining total budget."""
    sock = _socket_of(source)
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


class _DeadlineWatchdog:
    """Shut a socket down when the deadline passes, whenever it is armed.

    A per-receive timeout cannot bound a read that performs several receives.
    This ends such a loop from outside. The socket does not exist when the
    request starts — ``urllib`` connects inside ``open`` and then reads the
    status line and headers — so the connection arms the countdown the moment
    the socket exists and before any of that is read, and the body read reuses
    the same countdown. Cancelling is done by the caller that created it.
    """

    def __init__(self, deadline: float) -> None:
        self._deadline = deadline
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._sock: Any = None
        self._thread: threading.Thread | None = None
        self.fired = False

    def arm(self, sock: Any) -> None:
        """Bind the socket and start the countdown. Idempotent, and a no-op
        without a socket: a source that has none is bounded between reads."""
        if sock is None:
            return
        with self._lock:
            if self._thread is not None:
                return
            self._sock = sock
            self._thread = threading.Thread(target=self._count_down, daemon=True)
            self._thread.start()

    def _count_down(self) -> None:
        remaining = self._deadline - time.monotonic()
        if remaining > 0 and self._done.wait(remaining):
            return
        if self._done.is_set():
            return
        self.fired = True
        with contextlib.suppress(OSError):
            self._sock.shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        """Stop the countdown and wait for it to leave."""
        self._done.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=0.5)

    def __enter__(self) -> "_DeadlineWatchdog":
        return self

    def __exit__(self, *_exc: object) -> bool:
        self.close()
        return False


def _close_quietly(source: Any) -> None:
    """Close the response; a close failure must not replace the deadline error."""
    with contextlib.suppress(Exception):
        source.close()


class _BodyReader:
    """One response body, read inside the request's monotonic deadline.

    Every receive gets only the time left, and the watchdog ends an internal
    receive loop at the deadline. A failure is attributed to the deadline when
    the watchdog fired or the clock passed it, and to the read otherwise; a
    shutdown EOF is an overrun, not a complete body.
    """

    def __init__(
        self, source: Any, label: str, deadline: float, watchdog: _DeadlineWatchdog | None = None
    ) -> None:
        self.source = source
        self.label = label
        self.deadline = deadline
        self._owns_watchdog = watchdog is None
        self.watchdog = watchdog if watchdog is not None else _DeadlineWatchdog(deadline)
        self.watchdog.arm(_socket_of(source))

    def __enter__(self) -> "_BodyReader":
        return self

    def __exit__(self, *_exc: object) -> bool:
        if self._owns_watchdog:
            self.watchdog.close()
        return False

    def _expire(self, cause: BaseException | None = None) -> None:
        _close_quietly(self.source)
        error = TransportError(f"{self.label} exceeded the request deadline")
        if cause is None:
            raise error
        raise error from cause

    def next_chunk(self, remaining: int) -> bytes:
        """The next bounded piece of the body, or a normalised failure."""
        budget = self.deadline - time.monotonic()
        if budget <= 0:
            self._expire()
        _set_read_timeout(self.source, budget)
        try:
            chunk = _read_chunk(self.source, min(_READ_CHUNK, remaining))
        except (OSError, http.client.HTTPException, ValueError) as exc:
            # ValueError covers a chunk-size line cut off by a shutdown:
            # http.client parses it with int(line, 16).
            if self.watchdog.fired or time.monotonic() >= self.deadline:
                self._expire(exc)
            raise TransportError(f"{self.label} read failed: {type(exc).__name__}") from exc
        if not chunk and self.watchdog.fired:
            self._expire()
        return chunk


def _read_body(
    source: Any, label: str, deadline: float, watchdog: _DeadlineWatchdog | None = None
) -> bytes:
    """Read a body until EOF, the size cap, or the monotonic deadline.

    ``watchdog`` is the countdown the caller armed when the connection was
    made; without one, the read arms its own. The body cap and the close on
    expiry are unchanged.
    """
    chunks: list[bytes] = []
    remaining = const.MAX_RESPONSE_BYTES + 1
    with _BodyReader(source, label, deadline, watchdog) as reader:
        while remaining > 0:
            chunk = reader.next_chunk(remaining)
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


_ACTIVE = threading.local()


class _ArmedConnection:
    """A connection that arms the request's deadline before reading the status line.

    ``urllib`` connects inside ``open`` and only then reads the status line and
    the headers, so arming here — the first point at which the socket exists —
    puts the whole response, not just the body, under the one deadline.
    """

    def getresponse(self, *args: Any, **kwargs: Any) -> Any:
        watchdog = getattr(_ACTIVE, "watchdog", None)
        if watchdog is not None:
            watchdog.arm(getattr(self, "sock", None))
        return super().getresponse(*args, **kwargs)


class _ArmedHTTPSConnection(_ArmedConnection, http.client.HTTPSConnection):
    pass


class _ArmedHTTPConnection(_ArmedConnection, http.client.HTTPConnection):
    pass


class _ArmedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_ArmedHTTPSConnection, req, context=self._context)


class _ArmedHTTPHandler(urllib.request.HTTPHandler):
    """The plain-HTTP counterpart the unit tests point at a loopback server."""

    def http_open(self, req):
        return self.do_open(_ArmedHTTPConnection, req)


def _build_opener(origin: str, ca_file, jar, opener_factory):
    if opener_factory is not None:
        return opener_factory(jar)
    if urllib.parse.urlsplit(origin).scheme != "https":
        raise ValueError("edge_origin must use HTTPS")
    return urllib.request.build_opener(
        _ArmedHTTPSHandler(context=_tls_context(ca_file)),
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
        request = self._build_request(call)
        budget = self._timeout if call.timeout is None else max(min(call.timeout, self._timeout), 0.001)
        deadline = time.monotonic() + budget
        # One close for every exit, including a TransportError raised from inside
        # opener.open by the redirect refusal: that one is neither OSError nor an
        # HTTPException, so a per-clause close would leak the countdown thread.
        watchdog = _DeadlineWatchdog(deadline)
        try:
            try:
                raw_response = self._open(request, budget, watchdog)
            except urllib.error.HTTPError as exc:
                return self._error_response(exc, deadline, watchdog)
            except (OSError, http.client.HTTPException) as exc:
                self._open_error(exc, watchdog, deadline)
            status, response_headers, raw = self._consume(raw_response, deadline, watchdog)
            return self._response(status, response_headers, raw)
        finally:
            watchdog.close()

    def _build_request(self, call: _EdgeRequest) -> urllib.request.Request:
        request_headers = {"Accept": "application/json"}
        request_headers.update(call.headers or {})
        data: bytes | None = None
        if call.body is not None:
            data = json.dumps(call.body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        return urllib.request.Request(
            self._origin + call.path,
            data=data,
            headers=request_headers,
            method=call.method.upper(),
        )

    def _open(self, request: urllib.request.Request, budget: float, watchdog: _DeadlineWatchdog):
        """Open the response, exposing the request's countdown to the connection."""
        try:
            _ACTIVE.watchdog = watchdog
            return self._opener.open(request, timeout=budget)
        finally:
            _ACTIVE.watchdog = None

    @staticmethod
    def _consume(raw_response: Any, deadline: float, watchdog: _DeadlineWatchdog):
        try:
            raw = _read_body(raw_response, "edge response", deadline, watchdog)
            status = int(getattr(raw_response, "status", raw_response.getcode()))
            return status, raw_response.headers, raw
        finally:
            raw_response.close()

    @staticmethod
    def _open_error(exc: Exception, watchdog: _DeadlineWatchdog, deadline: float) -> None:
        if watchdog.fired or time.monotonic() >= deadline:
            # The watchdog shut the socket down mid-status-line, which
            # http.client reports as BadStatusLine: that is the deadline.
            raise TransportError("edge request exceeded the request deadline") from exc
        # BadStatusLine and other protocol errors are not OSError and would
        # otherwise escape Probe.run before the evidence is written.
        raise TransportError(f"edge request failed: {type(exc).__name__}") from exc

    @staticmethod
    def _error_response(
        exc: urllib.error.HTTPError, deadline: float, watchdog: _DeadlineWatchdog
    ) -> Response:
        # A readable error body is evidence and must survive: it is returned as a
        # normal response. A read that fails mid-body (timeout, truncation) is a
        # transport failure, never an empty body.
        try:
            raw = _read_body(exc, "edge error response", deadline, watchdog)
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
