"""A credentialed HTTP client must not follow a redirect to another origin."""

from __future__ import annotations

import io
import unittest
import urllib.error
import urllib.request

from support import b2_memory_client, b2_probe


class RedirectTests(unittest.TestCase):
    def _request(self, url: str):
        return urllib.request.Request(url, headers={"Authorization": "Bearer secret"})

    def test_edge_refuses_cross_origin_redirect(self):
        handler = b2_probe.b2_transports.OriginBoundRedirectHandler("https://edge.example")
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


if __name__ == "__main__":
    unittest.main()
