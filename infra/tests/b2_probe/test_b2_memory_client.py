"""Unit tests for the fixed in-container memory client.

The client is the only program the memory adapter runs. These tests pin its
request framing, its error mapping, and the shape it writes to stdout: one JSON
envelope and nothing else.
"""

from __future__ import annotations

import importlib.util
import io
import json
import socket
import threading
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

INFRA = Path(__file__).resolve().parents[2]
MODULE_PATH = INFRA / "scripts" / "probes" / "b2_memory_client.py"

spec = importlib.util.spec_from_file_location("ibex_b2_memory_client", MODULE_PATH)
memory_client = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(memory_client)


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200, headers: dict[str, str] | None = None):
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


class TruncatedBodyServer:
    """A loopback server that declares more chunk data than it sends."""

    def __init__(self, status: str = "200 OK") -> None:
        self._status = status
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(1)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self.base_url = f"http://127.0.0.1:{self._socket.getsockname()[1]}"

    def __enter__(self) -> TruncatedBodyServer:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> bool:
        self._socket.close()
        self._thread.join(timeout=5)
        return False

    def _serve(self) -> None:
        try:
            connection, _ = self._socket.accept()
        except OSError:
            return
        with connection:
            connection.recv(65536)
            connection.sendall(
                f"HTTP/1.1 {self._status}\r\n".encode("ascii")
                + b"Content-Type: application/json\r\n"
                + b"Transfer-Encoding: chunked\r\n"
                + b"Connection: close\r\n\r\n"
                + b"20\r\n"
                + b'{"data":'
            )


class RecordingOpener:
    def __init__(self, response: FakeResponse | Exception):
        self.response = response
        self.requests: list[tuple[object, float | None]] = []

    def __call__(self, request: object, timeout: float | None = None) -> FakeResponse:
        self.requests.append((request, timeout))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FramingTests(unittest.TestCase):
    def _payload(self, **overrides: object) -> dict[str, object]:
        payload: dict[str, object] = {
            "method": "POST",
            "path": "/v1/memories",
            "headers": {"Authorization": "Bearer test-token"},
            "body": {"content": "hello"},
            "timeout_seconds": 7,
        }
        payload.update(overrides)
        return payload

    def test_posts_to_the_fixed_memory_origin_with_the_stdin_request(self):
        opener = RecordingOpener(FakeResponse(b'{"data": {"id": "x"}}'))
        envelope = memory_client.handle_request(self._payload(), opener=opener)
        self.assertEqual(envelope["status"], 200)
        request, timeout = opener.requests[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8005/v1/memories")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data), {"content": "hello"})
        self.assertEqual(timeout, 7.0)
        self.assertIn("Bearer test-token", request.get_header("Authorization"))

    def test_get_has_no_body(self):
        opener = RecordingOpener(FakeResponse(b'{"ok": true}'))
        envelope = memory_client.handle_request(
            {"method": "GET", "path": "/v1/memories/hot", "headers": {}},
            opener=opener,
        )
        self.assertEqual(envelope["status"], 200)
        request, _ = opener.requests[0]
        self.assertIsNone(request.data)

    def test_path_outside_memories_is_refused_before_any_call(self):
        opener = RecordingOpener(FakeResponse(b"{}"))
        envelope = memory_client.handle_request(
            {"method": "GET", "path": "/v1/operator/traces", "headers": {}},
            opener=opener,
        )
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"]["kind"], "request")
        self.assertEqual(opener.requests, [])

    def test_sibling_prefix_and_traversal_are_refused(self):
        for path in ("/v1/memories-evil", "/v1/memories/../operator/traces", "/v1/memories/x?y=1"):
            with self.subTest(path=path):
                opener = RecordingOpener(FakeResponse(b"{}"))
                envelope = memory_client.handle_request(
                    {"method": "GET", "path": path, "headers": {}}, opener=opener
                )
                self.assertEqual(envelope["status"], 0)
                self.assertEqual(envelope["error"]["kind"], "request")
                self.assertEqual(opener.requests, [])

    def test_unknown_method_is_refused(self):
        opener = RecordingOpener(FakeResponse(b"{}"))
        envelope = memory_client.handle_request(
            {"method": "DELETE", "path": "/v1/memories/x", "headers": {}},
            opener=opener,
        )
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"]["kind"], "request")

    def test_non_object_payload_is_refused(self):
        envelope = memory_client.handle_request([], opener=RecordingOpener(FakeResponse(b"{}")))
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"]["kind"], "request")

    def test_timeout_must_be_finite_positive_and_bounded(self):
        for value in (float("nan"), float("inf"), True, "7", 0, -1, memory_client.MAX_TIMEOUT_SECONDS + 1):
            with self.subTest(value=value):
                opener = RecordingOpener(FakeResponse(b"{}"))
                envelope = memory_client.handle_request(self._payload(timeout_seconds=value), opener=opener)
                self.assertEqual(envelope["status"], 0)
                self.assertEqual(envelope["error"]["kind"], "request")
                self.assertEqual(opener.requests, [])

    def test_an_overflowing_timeout_integer_keeps_the_json_envelope(self):
        opener = RecordingOpener(FakeResponse(b"{}"))
        envelope = memory_client.handle_request(self._payload(timeout_seconds=10**400), opener=opener)
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"]["kind"], "request")
        self.assertEqual(opener.requests, [])

    def test_header_names_and_values_must_be_strings(self):
        opener = RecordingOpener(FakeResponse(b"{}"))
        envelope = memory_client.handle_request(
            {"method": "GET", "path": "/v1/memories/hot", "headers": {"X": 1}},
            opener=opener,
        )
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"]["kind"], "request")


class ErrorMappingTests(unittest.TestCase):
    def test_http_error_keeps_the_status_and_parsed_body(self):
        body = json.dumps({"detail": {"code": "ORG_MISMATCH"}}).encode()
        error = urllib.error.HTTPError(
            "http://127.0.0.1:8005/v1/memories/search",
            403,
            "Forbidden",
            {"Content-Type": "application/json"},
            io.BytesIO(body),
        )
        envelope = memory_client.handle_request(
            {"method": "POST", "path": "/v1/memories/search", "headers": {}, "body": {}},
            opener=RecordingOpener(error),
        )
        self.assertEqual(envelope["status"], 403)
        self.assertEqual(envelope["json"]["detail"]["code"], "ORG_MISMATCH")

    def test_transport_error_maps_to_status_zero_without_a_message_body(self):
        error = urllib.error.URLError("connection refused")
        envelope = memory_client.handle_request(
            {"method": "GET", "path": "/v1/memories/hot", "headers": {}},
            opener=RecordingOpener(error),
        )
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"], {"kind": "transport", "message": "URLError"})
        self.assertNotIn("connection refused", json.dumps(envelope))

    def test_truncated_chunked_body_maps_to_the_sanitized_transport_envelope(self):
        for status in ("200 OK", "500 Internal Server Error"):
            with self.subTest(status=status), TruncatedBodyServer(status) as server:
                with mock.patch.object(memory_client, "MEMORY_BASE_URL", server.base_url), \
                     mock.patch.object(
                         memory_client,
                         "_MEMORY_ORIGIN",
                         urllib.parse.urlsplit(server.base_url),
                     ):
                    envelope = memory_client.handle_request(
                        {"method": "GET", "path": "/v1/memories/hot", "headers": {}}
                    )
                self.assertEqual(envelope["status"], 0)
                self.assertEqual(
                    envelope["error"],
                    {"kind": "transport", "message": "IncompleteRead"},
                )
                self.assertNotIn("data", json.dumps(envelope))

    def test_non_json_body_is_kept_as_bounded_text(self):
        response = FakeResponse(b"upstream said no", headers={"Content-Type": "text/plain"})
        envelope = memory_client.handle_request(
            {"method": "GET", "path": "/v1/memories/hot", "headers": {}},
            opener=RecordingOpener(response),
        )
        self.assertEqual(envelope["status"], 200)
        self.assertIsNone(envelope["json"])
        self.assertEqual(envelope["body_text"], "upstream said no")

    def test_oversized_response_is_refused(self):
        response = FakeResponse(b"x" * (memory_client.MAX_RESPONSE_BYTES + 1))
        envelope = memory_client.handle_request(
            {"method": "GET", "path": "/v1/memories/hot", "headers": {}},
            opener=RecordingOpener(response),
        )
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"]["kind"], "response")


class StdoutContractTests(unittest.TestCase):
    def test_main_prints_exactly_one_json_envelope(self):
        stdout = io.StringIO()
        envelope = {"status": 200, "headers": {}, "json": {"ok": True}}
        with mock.patch.object(memory_client.sys, "stdin", io.StringIO('{"method": "GET"}')), \
             mock.patch.object(memory_client.sys, "stdout", stdout), \
             mock.patch.object(memory_client, "handle_request", return_value=envelope):
            self.assertEqual(memory_client.main(), 0)
        lines = stdout.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0]), envelope)

    def test_main_refuses_oversize_stdin_without_touching_the_network(self):
        stdout = io.StringIO()
        oversize = "x" * (memory_client.MAX_REQUEST_BYTES + 1)
        with mock.patch.object(memory_client.sys, "stdin", io.StringIO(oversize)), \
             mock.patch.object(memory_client.sys, "stdout", stdout), \
             mock.patch.object(memory_client, "handle_request") as handler:
            self.assertEqual(memory_client.main(), 0)
            handler.assert_not_called()
        envelope = json.loads(stdout.getvalue())
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"]["kind"], "request")
        self.assertIn("size cap", envelope["error"]["message"])

    def test_main_rejects_invalid_stdin_without_touching_the_network(self):
        stdout = io.StringIO()
        with mock.patch.object(memory_client.sys, "stdin", io.StringIO("not json")), \
             mock.patch.object(memory_client.sys, "stdout", stdout), \
             mock.patch.object(memory_client, "handle_request") as handler:
            self.assertEqual(memory_client.main(), 0)
            handler.assert_not_called()
        envelope = json.loads(stdout.getvalue())
        self.assertEqual(envelope["status"], 0)
        self.assertEqual(envelope["error"]["kind"], "request")


if __name__ == "__main__":
    unittest.main()
