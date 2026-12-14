"""Run the real memory app under uvicorn for the unhandled-error log-path test.

This module is a test harness, not production code. It exists so the regression
test can observe what a real ASGI server writes, which ``TestClient`` never
shows: Starlette re-raises an unhandled exception after the handler has sent the
500 envelope, and uvicorn logs the traceback of that re-raised exception.

The seam is the token validator: it is the first dependency on a production
route, it receives the request's bearer token, and a ``RuntimeError`` raised
from it is not converted by any registered handler, so it escapes. The token is
request content, which makes the framework's traceback the exact path S14 is
about.
"""

from __future__ import annotations

import sys

import uvicorn

from app.config import Settings
from app.main import create_app


class _RaisingValidator:
    """A validator that fails with a message built from the request token."""

    async def validate(self, token: str) -> None:
        raise RuntimeError(f"validator rejected {token}")

    async def ready(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


def main() -> None:
    port = int(sys.argv[1])
    app = create_app(settings=Settings(database_url=""), validator=_RaisingValidator())
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
