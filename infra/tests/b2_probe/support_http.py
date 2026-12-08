"""The HTTP message doubles the fakes exchange.

``FakeResponse`` stands in for the object ``urllib`` returns, ``MemoryCall`` for
one decoded request the memory adapter would have sent, and ``skips_memory``
reads the probe's skip header. None of them decides a scenario.
"""

from __future__ import annotations

import json
import urllib.parse


def skips_memory(headers) -> bool:
    return headers.get("x-ibex-skip-memory", "").strip().lower() in {"1", "true", "yes", "on"}


class FakeResponse:
    def __init__(self, status: int, body: bytes, headers: dict[str, str] | None = None):
        self._body = body
        self.status = status
        self.headers = headers or {"Content-Type": "application/json"}
        self._position = 0

    def read(self, limit: int = -1) -> bytes:
        if limit < 0:
            data = self._body[self._position :]
            self._position = len(self._body)
            return data
        data = self._body[self._position : self._position + limit]
        self._position += len(data)
        return data

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


class MemoryCall:
    """One decoded request the adapter would have sent to the memory service."""

    def __init__(self, request) -> None:
        parsed = urllib.parse.urlsplit(request.full_url)
        self.path = parsed.path
        self.method = request.get_method()
        self.headers = {key.lower(): value for key, value in request.header_items()}
        self.payload = json.loads(request.data) if request.data else None

    def header(self, name: str):
        return self.headers.get(name.lower())
