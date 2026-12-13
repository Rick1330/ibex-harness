"""Fixed HTTP client for the C2B probe's memory adapter.

The probe cannot reach the memory service directly: in the v1 profile the
memory container is attached to the internal network only. This module is the
whole program that ``dev-tool.sh v1 memory-http`` runs inside that container
with ``python3 -c``.

It reads one JSON request from stdin, sends it to the memory service on the
container's loopback address, and writes exactly one JSON response envelope to
stdout. It is deliberately not a general HTTP client: the base URL is fixed and
the path must stay under ``/v1/memories``. Credentials travel inside the stdin
request (the ``Authorization`` header), never in argv or the container
environment.
"""

from __future__ import annotations

import http.client
import json
import math
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, NamedTuple

MEMORY_BASE_URL = "http://127.0.0.1:8005"
ALLOWED_PATH_PREFIX = "/v1/memories"
ALLOWED_METHODS = frozenset({"GET", "POST"})
DEFAULT_TIMEOUT_SECONDS = 20.0
MAX_TIMEOUT_SECONDS = 3600.0
MAX_RESPONSE_BYTES = 1 << 20
MAX_ERROR_TEXT_CHARS = 4096
MAX_REQUEST_BYTES = 1 << 20

_MEMORY_ORIGIN = urllib.parse.urlsplit(MEMORY_BASE_URL)


class _Request(NamedTuple):
    method: str
    path: str
    headers: dict[str, str]
    body: Any
    timeout: float


class _InvalidRequest(Exception):
    """The stdin request is not a well-formed memory-adapter request."""


class _RedirectRefused(urllib.error.URLError):
    """A 3xx was refused, so no request, body or bearer header is re-sent."""


class _RedirectRefusingHandler(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: the memory origin never needs to follow one.

    ``urllib`` would otherwise carry the method, body and ``Authorization``
    header to the ``Location`` URL, so any 3xx — same-origin or cross-origin —
    is refused before a follow-up request is made.
    """

    def redirect_request(self, *redirect):
        # ``urllib`` calls this with a fixed six-value protocol; raising here
        # stops the chain before it builds or sends the follow-up request. The
        # error is a ``URLError`` subclass so the caller maps it to the
        # sanitized transport envelope instead of returning the 3xx as a body.
        raise _RedirectRefused("refused a redirect")


_SAFE_OPENER = urllib.request.build_opener(_RedirectRefusingHandler())


def _error(kind: str, message: str) -> dict[str, Any]:
    return {"status": 0, "error": {"kind": kind, "message": message}}


def _transport_error(exc: BaseException) -> dict[str, Any]:
    # The exception message can carry a URL, a socket detail, or partial
    # response bytes; the class name is enough to classify the failure.
    return _error("transport", type(exc).__name__)


def _header_items(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    try:
        items = headers.items()
    except AttributeError:
        return {}
    return {str(name).lower(): str(value) for name, value in items}


def _response(status: int, headers: Any, raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_RESPONSE_BYTES:
        return _error("response", "response body exceeds the size cap")
    text = raw.decode("utf-8", "replace")
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        parsed = None
    envelope: dict[str, Any] = {
        "status": int(status),
        "headers": _header_items(headers),
        "json": parsed,
    }
    if parsed is None and text:
        # Only a body that is not JSON is kept, and only up to a bound. A JSON
        # success body is never duplicated as raw text.
        envelope["body_text"] = text[:MAX_ERROR_TEXT_CHARS]
    return envelope


def _path_allowed(path: str) -> bool:
    # Exact collection path or a child resource, never a sibling prefix such as
    # ``/v1/memories-evil``, a traversal, a query, or a fragment.
    if path != ALLOWED_PATH_PREFIX and not path.startswith(ALLOWED_PATH_PREFIX + "/"):
        return False
    return not any(char in path for char in ("..", "?", "#", "\\")) and not any(
        char.isspace() for char in path
    )


def _validated_method(payload: dict[str, Any]) -> str:
    method = payload.get("method")
    if not isinstance(method, str) or method.upper() not in ALLOWED_METHODS:
        raise _InvalidRequest("method must be GET or POST")
    return method.upper()


def _validated_path(payload: dict[str, Any]) -> str:
    path = payload.get("path")
    if not isinstance(path, str) or not _path_allowed(path):
        raise _InvalidRequest("path must stay under /v1/memories")
    return path


def _validated_headers(payload: dict[str, Any]) -> dict[str, str]:
    headers = payload.get("headers") or {}
    if not isinstance(headers, dict):
        raise _InvalidRequest("headers must be a JSON object")
    normalized: dict[str, str] = {}
    for name, value in headers.items():
        if not isinstance(name, str) or not isinstance(value, str):
            raise _InvalidRequest("header names and values must be strings")
        normalized[name] = value
    return normalized


def _validated_timeout(payload: dict[str, Any]) -> float:
    timeout = _numeric_timeout(payload.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    _require_timeout_range(timeout)
    return timeout


def _numeric_timeout(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _InvalidRequest("timeout_seconds must be a number")
    try:
        timeout = float(value)
    except (OverflowError, ValueError) as exc:
        raise _InvalidRequest("timeout_seconds must be a finite number") from exc
    if not math.isfinite(timeout):
        raise _InvalidRequest("timeout_seconds must be finite")
    return timeout


def _require_timeout_range(timeout: float) -> None:
    if timeout <= 0:
        raise _InvalidRequest("timeout_seconds must be positive")
    if timeout > MAX_TIMEOUT_SECONDS:
        raise _InvalidRequest(f"timeout_seconds must be at most {MAX_TIMEOUT_SECONDS:g}")


def _validated_request(payload: Any) -> _Request:
    if not isinstance(payload, dict):
        raise _InvalidRequest("request must be a JSON object")
    return _Request(
        method=_validated_method(payload),
        path=_validated_path(payload),
        headers=_validated_headers(payload),
        body=payload.get("body"),
        timeout=_validated_timeout(payload),
    )


def _http_request(request: _Request) -> urllib.request.Request:
    data: bytes | None = None
    headers = dict(request.headers)
    if request.body is not None:
        data = json.dumps(request.body).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    return urllib.request.Request(
        MEMORY_BASE_URL + request.path,
        data=data,
        headers=headers,
        method=request.method,
    )


def _read_response(response: Any) -> dict[str, Any]:
    raw = response.read(MAX_RESPONSE_BYTES + 1)
    status = int(getattr(response, "status", response.getcode()))
    return _response(status, getattr(response, "headers", None), raw)


def _read_error(error: urllib.error.HTTPError) -> dict[str, Any]:
    try:
        raw = error.read(MAX_RESPONSE_BYTES + 1)
    except (http.client.HTTPException, TimeoutError, OSError) as exc:
        return _transport_error(exc)
    finally:
        error.close()
    return _response(error.code, error.headers, raw)


def _send(request: _Request, opener: Any | None) -> dict[str, Any]:
    http_request = _http_request(request)
    try:
        open_request = opener if opener is not None else _SAFE_OPENER.open
        with open_request(http_request, timeout=request.timeout) as response:
            return _read_response(response)
    except urllib.error.HTTPError as exc:
        return _read_error(exc)
    except (
        http.client.HTTPException,
        urllib.error.URLError,
        TimeoutError,
        OSError,
    ) as exc:
        return _transport_error(exc)


def handle_request(payload: Any, opener: Any | None = None) -> dict[str, Any]:
    """Turn one request object into one response envelope.

    ``opener`` is injectable so the unit tests exercise framing and error
    mapping without a socket. The default follows no redirect off the fixed
    memory origin.
    """
    try:
        request = _validated_request(payload)
    except _InvalidRequest as exc:
        return _error("request", str(exc))
    return _send(request, opener)


def _handle_stdin(raw: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = None
    if payload is None:
        return _error("request", "stdin is not valid JSON")
    return handle_request(payload)


def main() -> int:
    raw = sys.stdin.read(MAX_REQUEST_BYTES + 1)
    if len(raw) > MAX_REQUEST_BYTES:
        envelope = _error("request", "stdin exceeds the size cap")
    else:
        envelope = _handle_stdin(raw)
    sys.stdout.write(json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
