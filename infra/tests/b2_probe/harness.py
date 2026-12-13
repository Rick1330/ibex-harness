"""Test harness that drives the probe against the in-process fake installation.

``ProbeCase`` starts the fake server, builds an input config for two tenants and
runs the probe with an injected edge transport, executor, identity and evidence
root. It contains no assertions; each test module owns its own.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from support_backend import Backend
from support_env import AGENT_A, AGENT_B, ORG_A, ORG_B, PAT_A, PAT_B, b2_probe
from support_executor import FakeExecutor
from support_server import FakeHTTPServer

import b2_transports


def edge_factory(origin: str, ca_file: str | None, timeout: float):
    # The armed handler is the production deadline path over plain HTTP, so the
    # suite exercises the same arming the HTTPS handler uses.
    return b2_probe.EdgeTransport(
        origin,
        ca_file,
        timeout,
        opener_factory=lambda jar: urllib.request.build_opener(
            b2_transports._ArmedHTTPHandler(),
            urllib.request.HTTPCookieProcessor(jar),
        ),
    )


class ProbeCase(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = Backend()
        self.server = FakeHTTPServer(self.backend)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)
        self.tmp = Path(tempfile.mkdtemp(prefix="b2-probe-"))
        self.ca_file = self.tmp / "ca.crt"
        self.ca_file.write_text("test-ca", encoding="utf-8")
        self.input_path = str(self.tmp / "input.json")
        self.origin = f"http://127.0.0.1:{self.server.server_port}"

    def _stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self, **overrides: object) -> dict[str, object]:
        config: dict[str, object] = {
            "edge_origin": self.origin,
            "ca_file": str(self.ca_file),
            "orgs": {
                "a": b2_probe.OrgConfig("a", PAT_A, ORG_A, AGENT_A),
                "b": b2_probe.OrgConfig("b", PAT_B, ORG_B, AGENT_B),
            },
            "timeout_seconds": 2.0,
            # A poll window the size of a scheduler tick loses its whole budget to
            # setup work before the first detail request, so the chat leg failed on
            # a TimeoutError instead of exercising the leg. One second keeps the
            # fixture fast while leaving real headroom.
            "poll_seconds": 1.0,
            "inventory_file": None,
        }
        config.update(overrides)
        return config

    def run_probe(
        self, *, deps: dict[str, object] | None = None, **overrides: object
    ) -> tuple[dict[str, object], FakeExecutor]:
        executor = FakeExecutor(self.backend)
        values: dict[str, object] = {
            "edge_factory": edge_factory,
            "executor": executor,
            "identity": {
                "commit": "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
                "dirty": False,
                "dirty_path_digest": None,
                "dirty_basis": "test",
            },
            "evidence_root": self.tmp / "evidence",
            "jitter": lambda: 0.5,
        }
        values.update(deps or {})
        probe = b2_probe.Probe(
            self.config(**overrides),
            input_path=self.input_path,
            command="python3 infra/scripts/probes/b2_probe.py input.json",
            deps=b2_probe.ProbeDeps(**values),
        )
        evidence = probe.run()
        return evidence, executor

    def evidence_text(self, evidence: dict[str, object]) -> str:
        self.assertIsInstance(evidence["source"], dict)
        matches = list((self.tmp / "evidence").glob("*/run.json"))
        self.assertEqual(len(matches), 1)
        return matches[0].read_text(encoding="utf-8")
