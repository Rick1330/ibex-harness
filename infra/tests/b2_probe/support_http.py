"""The HTTP message doubles the fakes exchange.

``FakeResponse`` stands in for the object ``urllib`` returns, ``MemoryCall`` for
one decoded request the memory adapter would have sent, and ``skips_memory``
reads the probe's skip header. None of them decides a scenario.
"""

from __future__ import annotations

import json
import socket
import threading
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


class RedirectServer:
    """A loopback server that answers every request with the same 302.

    ``location`` is set after construction because the redirect target needs the
    bound port; ``requests`` counts how many requests reached the server, so a
    test can prove a client refused the redirect instead of following it.
    """

    def __init__(self) -> None:
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(4)
        # A short accept timeout lets ``__exit__`` stop the thread promptly;
        # closing a listening socket does not reliably wake a blocked accept.
        self._socket.settimeout(0.2)
        self.base_url = f"http://127.0.0.1:{self._socket.getsockname()[1]}"
        self.location = ""
        self.requests = 0
        self._stopped = False
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> "RedirectServer":
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> bool:
        self._stopped = True
        self._thread.join(timeout=5)
        self._socket.close()
        return False

    def _serve(self) -> None:
        while not self._stopped:
            try:
                connection, _ = self._socket.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with connection:
                if not connection.recv(65536):
                    continue
                self.requests += 1
                connection.sendall(
                    b"HTTP/1.1 302 Found\r\n"
                    b"Location: " + self.location.encode("ascii") + b"\r\n"
                    b"Content-Length: 0\r\n"
                    b"Connection: close\r\n\r\n"
                )


class RecordingServer:
    """A loopback server that answers every request with a 200 and records it.

    A cross-origin redirect test needs a second, live origin. Pointing the
    ``Location`` at an unresolvable host makes a client that *followed* the
    redirect fail for exactly the reason a client that refused it does, so the
    assertion cannot tell the two apart. This server answers instead of failing,
    and records the request line and headers, so a follow is observable: the
    request count rises and the credential the client re-sent is visible.
    """

    body = b'{"ok": true}'

    def __init__(self) -> None:
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(4)
        # The same short accept timeout RedirectServer uses: closing a listening
        # socket does not reliably wake a blocked accept.
        self._socket.settimeout(0.2)
        self.base_url = f"http://127.0.0.1:{self._socket.getsockname()[1]}"
        self.requests = 0
        self.paths: list[str] = []
        self.headers: list[dict[str, str]] = []
        self._stopped = False
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> "RecordingServer":
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> bool:
        self._stopped = True
        self._thread.join(timeout=5)
        self._socket.close()
        return False

    def saw_header(self, name: str) -> bool:
        """Whether any recorded request carried ``name`` (case-insensitive)."""
        return any(name.lower() in recorded for recorded in self.headers)

    def _serve(self) -> None:
        while not self._stopped:
            try:
                connection, _ = self._socket.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with connection:
                raw = b""
                while b"\r\n\r\n" not in raw:
                    chunk = connection.recv(65536)
                    if not chunk:
                        break
                    raw += chunk
                if not raw:
                    continue
                head = raw.split(b"\r\n\r\n", 1)[0].decode("latin-1")
                lines = head.split("\r\n")
                request_line = lines[0].split(" ")
                self.requests += 1
                self.paths.append(request_line[1] if len(request_line) > 1 else "")
                recorded: dict[str, str] = {}
                for line in lines[1:]:
                    name, _, value = line.partition(":")
                    recorded[name.strip().lower()] = value.strip()
                self.headers.append(recorded)
                connection.sendall(
                    b"HTTP/1.1 200 OK\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: " + str(len(self.body)).encode("ascii") + b"\r\n"
                    b"Connection: close\r\n\r\n" + self.body
                )
