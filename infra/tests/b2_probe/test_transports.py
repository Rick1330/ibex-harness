"""A credentialed HTTP client must not follow a redirect to another origin."""

from __future__ import annotations

import http.client
import io
import unittest
import urllib.error
import urllib.request

from support_env import b2_memory_client, b2_probe

import b2_transports


class RedirectTests(unittest.TestCase):
    def _request(self, url: str):
        return urllib.request.Request(url, headers={"Authorization": "Bearer secret"})

    def test_edge_refuses_cross_origin_redirect(self):
        handler = b2_transports.OriginBoundRedirectHandler("https://edge.example")
        req = self._request("https://edge.example/v1/chat/completions")
        followed = handler.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, "https://edge.example/next")
        self.assertEqual(followed.full_url, "https://edge.example/next")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            handler.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, "https://evil.example/steal")
        caught.exception.close()

    def test_memory_client_refuses_cross_origin_redirect(self):
        handler = b2_memory_client._OriginBoundRedirectHandler()
        req = self._request("http://127.0.0.1:8005/v1/memories")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            handler.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, "http://evil.example/v1/memories")
        caught.exception.close()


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


class TransportBodyTests(unittest.TestCase):
    def test_body_timeout_is_a_sanitized_transport_error(self):
        with self.assertRaises(b2_probe.TransportError) as caught:
            _edge(_Body(TimeoutError("timed out after 1s"))).call("GET", "/x")
        self.assertIn("TimeoutError", str(caught.exception))
        self.assertNotIn("timed out after 1s", str(caught.exception))

    def test_truncated_body_is_a_sanitized_transport_error(self):
        with self.assertRaises(b2_probe.TransportError) as caught:
            _edge(_Body(http.client.IncompleteRead(b"partial"))).call("GET", "/x")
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
            def read(self, limit: int = -1) -> bytes:
                raise TimeoutError("late")

        error = _Error("https://edge.example/x", 503, "Unavailable", {"Content-Type": "text/plain"}, io.BytesIO(b""))
        with self.assertRaises(b2_probe.TransportError):
            _edge(error).call("GET", "/x")


if __name__ == "__main__":
    unittest.main()
