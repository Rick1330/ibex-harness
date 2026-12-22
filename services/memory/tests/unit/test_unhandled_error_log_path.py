"""S14: the unhandled-exception log path, observed from a real ASGI server.

Starlette's ``ServerErrorMiddleware`` sends the 500 envelope and then re-raises
the exception, so uvicorn logs the traceback of the *thrown* exception. That
framework behaviour is asserted here rather than assumed, because it is the
reason S14 is a rule for raise sites instead of a logging suppression.

The two guarantees this test pins are the ones the application owns:

* the response is the fixed envelope and carries no request content;
* the handler's own record names the exception type, method and path, and
  carries no request content.

The request token is the sentinel, so the traceback line is genuine request
content flowing through the framework. The validator is a test double because
no production path raises with request text today (see the S14 issue).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

SERVICE_ROOT = Path(__file__).resolve().parents[2]
SENTINEL = "S14-SENTINEL-REQUEST-CONTENT"
AGENT_ID = "00000000-0000-0000-0000-000000000001"
ORG_ID = "00000000-0000-0000-0000-000000000002"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_ready(port: int, proc: subprocess.Popen[str], deadline: float = 30.0) -> None:
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        if proc.poll() is not None:
            raise AssertionError(f"probe exited early with {proc.returncode}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"uvicorn did not listen on {port}")


def test_unhandled_error_log_path_keeps_the_handler_record_content_free() -> None:
    port = _free_port()
    # app.main calls create_app() at import time, so the child's environment, not
    # the probe's explicit Settings, decides whether startup succeeds. Strip the
    # ambient IBEX_*/OTEL_* variables so the probe is hermetic under any shell.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("IBEX_", "OTEL_"))
    }
    env["PYTHONPATH"] = str(SERVICE_ROOT)
    proc = subprocess.Popen(
        [sys.executable, "-m", "tests.unit._uvicorn_error_log_probe", str(port)],
        cwd=SERVICE_ROOT,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_ready(port, proc)
        response = httpx.get(
            f"http://127.0.0.1:{port}/v1/memories/hot",
            params={"agent_id": AGENT_ID},
            headers={
                "Authorization": f"Bearer {SENTINEL}",
                "X-Ibex-Org-Id": ORG_ID,
            },
            timeout=10.0,
            # The probe is on loopback: never route it through an ambient
            # HTTP_PROXY. httpx enables environment proxies by default, and the
            # child-env filter above does not apply to this parent request.
            trust_env=False,
        )
    finally:
        proc.terminate()
        try:
            log, _ = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            log, _ = proc.communicate()

    # The response is the fixed envelope and never carries the request value.
    assert response.status_code == 500
    error = response.json()["error"]
    assert set(response.json()) == {"error"}
    assert error["code"] == "INTERNAL_ERROR"
    assert error["message"] == "An unexpected error occurred"
    assert error["request_id"]
    assert error["timestamp"].endswith("Z")
    assert response.headers["X-Request-ID"] == error["request_id"]
    assert response.headers.get_list("X-Request-ID") == [error["request_id"]]
    assert "detail" not in error
    assert "RuntimeError" not in response.text
    assert SENTINEL not in response.text

    # The handler's record keeps the diagnostics an operator needs, and no content.
    handler_lines = [line for line in log.splitlines() if "unhandled exception type=" in line]
    assert handler_lines, log
    handler_line = handler_lines[0]
    assert "type=RuntimeError" in handler_line
    assert "method=GET" in handler_line
    assert "path=/v1/memories/hot" in handler_line
    assert f"request_id={error['request_id']}" in handler_line
    assert SENTINEL not in handler_line
    # The handler logs request.url.path, not request.url: a query-string leak
    # would carry the agent_id even when the bearer sentinel stayed out.
    assert AGENT_ID not in handler_line

    # Framework behaviour, asserted rather than claimed clean: uvicorn logs the
    # re-raised exception, and its final line carries the thrown message.
    assert "Exception in ASGI application" in log
    assert f"RuntimeError: validator rejected {SENTINEL}" in log

    # The sentinel appears exactly once, in the framework traceback asserted
    # above. A second occurrence would mean some other record leaked it.
    assert log.count(SENTINEL) == 1, log

    # The probe must also shut down cleanly: a half-implemented validator
    # double would log a lifespan error that the assertions above would not see.
    # The positive signal is the real check; the negative is a version-coupled
    # backstop for uvicorn 0.52's exact wording.
    assert "Application shutdown complete." in log
    assert "Exception in 'lifespan' protocol" not in log
