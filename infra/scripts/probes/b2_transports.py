"""Bounded HTTP and subprocess transports for the C2B probe.

``EdgeTransport`` talks to the edge origin over HTTPS with certificate
verification. ``MemoryTransport`` drives the fixed ``dev-tool.sh v1 memory-http``
adapter. Both bound the response size and the wall-clock time, and the HTTPS
client refuses to follow a redirect that would carry its credentials to another
origin.
"""

from __future__ import annotations

import http.client
import http.cookiejar
import json
import ssl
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
class Response:
    status: int
    headers: dict[str, str]
    json: Any
    text: str

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())


def _read_body(source: Any, label: str) -> bytes:
    try:
        return source.read(const.MAX_RESPONSE_BYTES + 1)
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        # Normalise every read failure into one sanitized type so a leg records
        # that the transport failed rather than losing the observation.
        raise TransportError(f"{label} read failed: {type(exc).__name__}") from exc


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


def _origin_key(parts: urllib.parse.SplitResult) -> tuple[str, str, int]:
    default_port = 443 if parts.scheme == "https" else 80
    try:
        port = parts.port or default_port
    except ValueError:
        port = default_port
    return parts.scheme, (parts.hostname or "").lower(), port


def _require_same_origin(redirect: tuple[Any, ...], origin: tuple[str, str, int]) -> None:
    request, fp, code, _msg, headers, newurl = redirect
    if _origin_key(urllib.parse.urlsplit(newurl)) != origin:
        raise urllib.error.HTTPError(request.full_url, code, "refused a cross-origin redirect", headers, fp)


class OriginBoundRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only within the origin the credentials were scoped to."""

    def __init__(self, origin: str) -> None:
        super().__init__()
        self._origin = _origin_key(urllib.parse.urlsplit(origin))

    def redirect_request(self, *redirect):
        # ``urllib`` calls this method with a fixed six-value protocol. Taking
        # that tuple keeps the override small; the origin decision is the named
        # helper above.
        _require_same_origin(redirect, self._origin)
        return super().redirect_request(*redirect)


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
        OriginBoundRedirectHandler(origin),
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
            return self._error_response(exc)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TransportError(f"edge request failed: {type(exc).__name__}") from exc
        try:
            raw = _read_body(raw_response, "edge response")
            status = int(getattr(raw_response, "status", raw_response.getcode()))
            response_headers = raw_response.headers
        finally:
            raw_response.close()
        return self._response(status, response_headers, raw)

    @staticmethod
    def _error_response(exc: urllib.error.HTTPError) -> Response:
        # A readable error body is evidence and must survive: it is returned as a
        # normal response. A read that fails mid-body (timeout, truncation) is a
        # transport failure, never an empty body.
        try:
            raw = _read_body(exc, "edge error response")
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
