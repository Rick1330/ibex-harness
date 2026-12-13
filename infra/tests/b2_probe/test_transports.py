"""A credentialed HTTP client must not follow a redirect to another origin."""

from __future__ import annotations

import http.client
import http.cookiejar
import io
import socket
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

from support_env import b2_memory_client, b2_probe
from support_http import RecordingServer, RedirectServer

import b2_transports


class ProductionOpenerTests(unittest.TestCase):
    """The production constructor must install the refusal, not only the test seam."""

    def test_the_production_opener_installs_the_redirect_refusal(self):
        jar = http.cookiejar.CookieJar()
        with mock.patch.object(b2_transports, "_tls_context", return_value=mock.Mock()) as tls, \
                mock.patch.object(b2_transports.urllib.request, "build_opener", return_value=mock.Mock()) as build:
            b2_transports._build_opener("https://edge.example", "/tmp/ca.pem", jar, None)
        tls.assert_called_once_with("/tmp/ca.pem")
        installed = [type(handler) for handler in build.call_args.args]
        self.assertIn(b2_transports.RedirectRefusingHandler, installed)
        self.assertIn(urllib.request.HTTPSHandler, installed)


def _refusing_opener_factory(cookie_jar):
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cookie_jar),
        b2_transports.RedirectRefusingHandler(),
    )


class RedirectTests(unittest.TestCase):
    """A credentialed client refuses every 3xx and never sends a second request."""

    def _edge(self, base_url: str) -> b2_probe.EdgeTransport:
        return b2_probe.EdgeTransport(
            base_url,
            None,
            timeout_seconds=1.0,
            opener_factory=_refusing_opener_factory,
        )

    def _memory_envelope(self, server: RedirectServer) -> dict:
        with mock.patch.object(b2_memory_client, "MEMORY_BASE_URL", server.base_url):
            return b2_memory_client.handle_request(
                {
                    "method": "GET",
                    "path": "/v1/memories/hot",
                    "headers": {"Authorization": "Bearer secret"},
                }
            )

    def test_edge_refuses_a_same_origin_redirect_without_a_follow_up(self):
        with RedirectServer() as server:
            server.location = server.base_url + "/next"
            edge = self._edge(server.base_url)
            with self.assertRaises(b2_probe.TransportError):
                edge.call("GET", "/v1/chat/completions")
            self.assertEqual(server.requests, 1)

    def test_edge_refuses_a_cross_origin_redirect_without_a_follow_up(self):
        # The target is a second loopback origin that would answer 200, not an
        # unresolvable name: a client that followed the redirect would succeed
        # (and re-send the bearer header), while a refusing client raises.
        with RedirectServer() as origin, RecordingServer() as target:
            origin.location = target.base_url + "/steal"
            edge = self._edge(origin.base_url)
            with self.assertRaises(b2_probe.TransportError):
                edge.call("GET", "/v1/chat/completions", headers={"Authorization": "Bearer secret"})
            self.assertEqual(origin.requests, 1)
            self.assertEqual(target.requests, 0)

    def test_memory_client_refuses_a_same_origin_redirect_without_a_follow_up(self):
        with RedirectServer() as server:
            server.location = server.base_url + "/v1/memories/next"
            envelope = self._memory_envelope(server)
            self.assertEqual(envelope["status"], 0)
            self.assertEqual(envelope["error"]["kind"], "transport")
            self.assertEqual(server.requests, 1)

    def test_memory_client_refuses_a_cross_origin_redirect_without_a_follow_up(self):
        # Same weakness the edge case had: an unresolvable target fails to
        # resolve for a follower too. A live second origin makes the follow
        # observable as a request (and a re-sent bearer header) at the target.
        with RedirectServer() as origin, RecordingServer() as target:
            origin.location = target.base_url + "/v1/memories/next"
            envelope = self._memory_envelope(origin)
            self.assertEqual(envelope["status"], 0)
            self.assertEqual(envelope["error"]["kind"], "transport")
            self.assertEqual(origin.requests, 1)
            self.assertEqual(target.requests, 0)


class _Body:
    """A response body whose read fails the way a socket can."""

    def __init__(self, error: Exception):
        self.error = error
        self.headers = {"Content-Type": "application/json"}

    def read(self, limit: int = -1) -> bytes:
        raise self.error

    def close(self) -> None:
        return None


class _Opener:
    def __init__(self, result):
        self.result = result

    def open(self, request, timeout=None):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _edge(result):
    return b2_probe.EdgeTransport(
        "https://edge.example",
        None,
        timeout_seconds=1.0,
        opener_factory=lambda jar: _Opener(result),
    )


def _count_reads(response, sink: list[bytes]) -> None:
    """Record what the reader actually consumed, not what the writer sent."""
    original = response.read1

    def counting(limit: int = -1) -> bytes:
        data = original(limit)
        sink.append(data)
        return data

    response.read1 = counting


class TransportDeadlineTests(unittest.TestCase):
    def test_protocol_error_while_opening_is_a_transport_error(self):
        edge = _edge(http.client.BadStatusLine("bad status"))
        with self.assertRaises(b2_probe.TransportError) as caught:
            edge.call("GET", "/x")
        self.assertIn("BadStatusLine", str(caught.exception))

    def test_a_real_http_response_body_cannot_outlast_the_deadline(self):
        # The writer delivers one byte immediately and the rest only after the
        # window has closed, so the second read is what expires. Asserting the
        # first byte landed keeps a zero-byte timeout from passing as success.
        left, right = socket.socketpair()
        stop = threading.Event()
        first_byte = threading.Event()

        def drip() -> None:
            try:
                right.sendall(b"x")
                first_byte.set()
                if stop.wait(0.30):
                    return
                right.sendall(b"xxx")
            except OSError:
                return

        try:
            right.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\n")
            response = http.client.HTTPResponse(left)
            response.begin()
            read_chunks: list[bytes] = []
            _count_reads(response, read_chunks)
            writer = threading.Thread(target=drip, daemon=True)
            writer.start()
            started = time.monotonic()
            with self.assertRaises(b2_probe.TransportError) as caught:
                b2_transports._read_body(response, "edge response", started + 0.15)
            elapsed = time.monotonic() - started
        finally:
            stop.set()
            left.close()
            right.close()
        self.assertTrue(first_byte.is_set(), "the writer never delivered a byte")
        self.assertTrue(any(read_chunks), "the reader consumed nothing: the case would pass vacuously")
        self.assertIn("exceeded the request deadline", str(caught.exception))
        self.assertGreaterEqual(elapsed, 0.10, elapsed)
        # The deadline is 0.15 s; the bound is loose because a starved runner
        # delays the observing thread, which is not the property under test.
        self.assertLess(elapsed, 0.60, elapsed)

    def test_a_dripped_chunk_size_line_cannot_outlast_the_deadline(self):
        # read1 on a chunked body reads the chunk-size line with readline, which
        # keeps receiving while each byte arrives inside the per-receive timeout:
        # the framing, not the body, is what outlives the window. Nineteen bytes
        # at 0.05 s took 0.955 s against a 0.15 s deadline before the watchdog.
        body = b"0000000000000004\r\n" + b"xxxx\r\n0\r\n\r\n"
        left, right = socket.socketpair()
        stop = threading.Event()
        sent: list[int] = []

        def drip() -> None:
            for byte in body:
                if stop.wait(0.05):
                    return
                try:
                    right.sendall(bytes([byte]))
                except OSError:
                    return
                sent.append(byte)

        try:
            right.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
            response = http.client.HTTPResponse(left)
            response.begin()
            read_chunks: list[bytes] = []
            _count_reads(response, read_chunks)
            writer = threading.Thread(target=drip, daemon=True)
            writer.start()
            started = time.monotonic()
            with self.assertRaises(b2_probe.TransportError) as caught:
                b2_transports._read_body(response, "edge response", started + 0.15)
            elapsed = time.monotonic() - started
        finally:
            stop.set()
            left.close()
            right.close()
        self.assertGreaterEqual(len(sent), 2, "the drip did not get underway")
        self.assertGreaterEqual(len(read_chunks), 1, "the reader never read: the case would pass vacuously")
        self.assertIn("exceeded the request deadline", str(caught.exception))
        # Unbounded, this read returned at 0.955 s; 0.60 s still separates it.
        self.assertLess(elapsed, 0.60, elapsed)

    def test_a_close_failure_does_not_mask_the_deadline_error(self):
        class _Source:
            fp = None

            def read(self, limit):
                raise AssertionError("no read may happen after the deadline")

            def close(self):
                raise OSError("transport already closed")

        source = _Source()
        with mock.patch.object(b2_transports.time, "monotonic", return_value=5.0):
            with self.assertRaises(b2_probe.TransportError) as caught:
                b2_transports._read_body(source, "edge response", 1.0)
        self.assertIn("exceeded the request deadline", str(caught.exception))

    def test_a_dripping_peer_cannot_outlast_the_request_deadline(self):
        class _Sock:
            def __init__(self) -> None:
                self.timeouts: list[float] = []

            def settimeout(self, seconds: float) -> None:
                self.timeouts.append(seconds)

        class _Drip:
            def __init__(self) -> None:
                self.sock = _Sock()
                self.fp = types.SimpleNamespace(raw=types.SimpleNamespace(_sock=self.sock))
                self.now = 0.0
                self.closed = False

            def read(self, limit: int) -> bytes:
                # Each read returns within its own timeout, but the peer drips
                # slowly enough to exhaust the total budget.
                self.now += 0.08
                return b"x"

            def close(self) -> None:
                self.closed = True

        drip = _Drip()
        with mock.patch.object(b2_transports.time, "monotonic", side_effect=lambda: drip.now):
            with self.assertRaises(b2_probe.TransportError) as caught:
                b2_transports._read_body(drip, "edge response", 0.15)
        self.assertIn("deadline", str(caught.exception))
        self.assertTrue(drip.closed)
        self.assertGreaterEqual(len(drip.sock.timeouts), 2)
        self.assertLess(drip.sock.timeouts[-1], drip.sock.timeouts[0])

    def test_a_slow_body_cannot_exceed_the_request_deadline(self):
        class _Drip:
            def read(self, limit: int) -> bytes:
                return b"x"

        drip = _Drip()
        with mock.patch.object(b2_transports.time, "monotonic", side_effect=[0.0, 2.0]):
            with self.assertRaises(b2_probe.TransportError) as caught:
                b2_transports._read_body(drip, "edge response", 1.0)
        self.assertIn("deadline", str(caught.exception))


class TransportBodyTests(unittest.TestCase):
    def test_body_timeout_is_a_sanitized_transport_error(self):
        edge = _edge(_Body(TimeoutError("timed out after 1s")))
        with self.assertRaises(b2_probe.TransportError) as caught:
            edge.call("GET", "/x")
        self.assertIn("TimeoutError", str(caught.exception))
        self.assertNotIn("timed out after 1s", str(caught.exception))

    def test_truncated_body_is_a_sanitized_transport_error(self):
        edge = _edge(_Body(http.client.IncompleteRead(b"partial")))
        with self.assertRaises(b2_probe.TransportError) as caught:
            edge.call("GET", "/x")
        self.assertIn("IncompleteRead", str(caught.exception))

    def test_readable_http_error_body_survives_as_a_response(self):
        error = urllib.error.HTTPError(
            "https://edge.example/x",
            403,
            "Forbidden",
            {"Content-Type": "application/json"},
            io.BytesIO(b'{"detail": {"code": "ORG_MISMATCH"}}'),
        )
        response = _edge(error).call("GET", "/x")
        self.assertEqual(response.status, 403)
        self.assertEqual(response.json["detail"]["code"], "ORG_MISMATCH")

    def test_http_error_body_read_failure_is_a_transport_error(self):
        class _Error(urllib.error.HTTPError):
            # The body is read incrementally, so the double must fail on the
            # primitive the reader actually uses; HTTPError.read1 delegates to
            # its fp and would otherwise bypass this override and return EOF.
            def read(self, limit: int = -1) -> bytes:
                raise TimeoutError("late")

            def read1(self, limit: int = -1) -> bytes:
                raise TimeoutError("late")

        error = _Error("https://edge.example/x", 503, "Unavailable", {"Content-Type": "text/plain"}, io.BytesIO(b""))
        edge = _edge(error)
        with self.assertRaises(b2_probe.TransportError):
            edge.call("GET", "/x")


if __name__ == "__main__":
    unittest.main()
