"""The stub process executor the injected probe dependency receives.

It accepts only the fixed ``dev-tool.sh v1 memory-http`` command and dispatches
the request it was handed through the real memory client module, so the probe is
exercised exactly as it runs against the container adapter.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from support_backend import Backend
from support_env import b2_memory_client, b2_probe


class FakeExecutor:
    def __init__(self, backend: Backend):
        self.backend = backend
        self.calls: list[list[str]] = []

    def run(self, argv: list[str], stdin_text: str, timeout: float):
        expected = ["bash", str(b2_probe.DEV_TOOL), "v1", "memory-http"]
        if argv != expected:
            raise AssertionError(f"unexpected adapter command: {argv!r}")
        self.calls.append(argv)
        if self.backend.executor_exit_code:
            return SimpleNamespace(returncode=self.backend.executor_exit_code, stdout="", stderr="")
        if self.backend.executor_garbage:
            return SimpleNamespace(returncode=0, stdout="not json", stderr="")
        payload = json.loads(stdin_text)
        envelope = b2_memory_client.handle_request(payload, opener=self.backend.opener())
        return SimpleNamespace(returncode=0, stdout=json.dumps(envelope), stderr="")
