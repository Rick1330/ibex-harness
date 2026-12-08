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

import json
import sys
import urllib.error
import urllib.request
from typing import Any

MEMORY_BASE_URL = "http://127.0.0.1:8005"
ALLOWED_PATH_PREFIX = "/v1/memories"
ALLOWED_METHODS = frozenset({"GET", "POST"})
DEFAULT_TIMEOUT_SECONDS = 20.0
MAX_RESPONSE_BYTES = 1 << 20
MAX_ERROR_TEXT_CHARS = 4096


def _error(kind: str, message: str) -> dict[str, Any]:
    return {"status": 0, "error": {"kind": kind, "message": message}}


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


def _validated_request(payload: Any) -> tuple[str, str, dict[str, str], Any, float] | dict[str, Any]:
    if not isinstance(payload, dict):
        return _error("request", "request must be a JSON object")
    method = payload.get("method")
    if not isinstance(method, str) or method.upper() not in ALLOWED_METHODS:
        return _error("request", "method must be GET or POST")
    path = payload.get("path")
    if not isinstance(path, str) or not _path_allowed(path):
        return _error("request", "path must stay under /v1/memories")
    headers = payload.get("headers") or {}
    if not isinstance(headers, dict):
        return _error("request", "headers must be a JSON object")
    normalized: dict[str, str] = {}
    for name, value in headers.items():
        if not isinstance(name, str) or not isinstance(value, str):
            return _error("request", "header names and values must be strings")
        normalized[name] = value
    try:
        timeout = float(payload.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    except (TypeError, ValueError):
        return _error("request", "timeout_seconds must be a number")
    if timeout <= 0:
        return _error("request", "timeout_seconds must be positive")
    return method.upper(), path, normalized, payload.get("body"), timeout


def handle_request(payload: Any, opener: Any = urllib.request.urlopen) -> dict[str, Any]:
    """Turn one request object into one response envelope.

    ``opener`` is injectable so the unit tests exercise framing and error
    mapping without a socket.
    """
    parsed = _validated_request(payload)
    if isinstance(parsed, dict):
        return parsed
    method, path, headers, body, timeout = parsed
    data: bytes | None = None
    request_headers = dict(headers)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(
        MEMORY_BASE_URL + path,
        data=data,
        headers=request_headers,
        method=method,
    )
    try:
        with opener(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            status = int(getattr(response, "status", response.getcode()))
            response_headers = getattr(response, "headers", None)
        return _response(status, response_headers, raw)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(MAX_RESPONSE_BYTES + 1)
        finally:
            exc.close()
        return _response(exc.code, exc.headers, raw)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        # The exception message can carry a URL or a socket detail; the class
        # name is enough to classify the transport failure.
        return _error("transport", type(exc).__name__)


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = None
    if payload is None:
        envelope = _error("request", "stdin is not valid JSON")
    else:
        envelope = handle_request(payload)
    sys.stdout.write(json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
