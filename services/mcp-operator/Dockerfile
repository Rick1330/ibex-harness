# IBEX MCP operator gateway — multi-stage, non-root, uv-managed.
#
# Build:
#   podman build -t ibex-mcp-operator:local -f services/mcp-operator/Dockerfile .
#
# Run (gateway is inert unless explicitly enabled; the image binds 0.0.0.0 so
# it requires a protected profile — development requires a loopback bind):
#   podman run --rm -p 8091:8091 \
#     -e IBEX_ENV=staging \
#     -e IBEX_MCP_OPERATOR_ENABLED=true \
#     -e IBEX_MCP_OPERATOR_DATABASE_URL=postgresql+asyncpg://ibex_app:...@postgres:5432/ibex \
#     -e IBEX_MCP_OPERATOR_REDIS_URL=redis://redis:6379/0 \
#     -e IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS='{"v1":"-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----\n"}' \
#     -e IBEX_AUTH_GRPC_ADDR=auth:9091 \
#     -e IBEX_AUTH_GRPC_CA_FILE=/etc/ibex/auth-grpc-ca.pem \
#     -v /etc/ibex/auth-grpc-ca.pem:/etc/ibex/auth-grpc-ca.pem:ro \
#     -e IBEX_MCP_OPERATOR_RESOURCE_URL=http://127.0.0.1:8091/mcp \
#     ibex-mcp-operator:local

# --------------------------------------------------------------------------- #
# Stage 1 — copy pinned uv binary (no pip install / setup.py execution)        #
# --------------------------------------------------------------------------- #
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# --------------------------------------------------------------------------- #
# Stage 2 — dependency install (wheels only; no sdist setup.py execution)      #
# --------------------------------------------------------------------------- #
FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 AS deps

# UV_HTTP_TIMEOUT bounds a slow registry fetch; it does not change what is installed.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=0 \
    UV_NO_BUILD=1 \
    UV_PYTHON=/usr/local/bin/python \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_HTTP_TIMEOUT=300

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app/services/mcp-operator

COPY packages/apierror_py /app/packages/apierror_py
COPY packages/authclient /app/packages/authclient
COPY packages/mcp_gateway /app/packages/mcp_gateway
COPY packages/mcp_runtime /app/packages/mcp_runtime
COPY packages/mcp_tool_descriptors /app/packages/mcp_tool_descriptors
COPY packages/ibex_async_db /app/packages/ibex_async_db
COPY packages/ibex_jcs /app/packages/ibex_jcs
# Trusted monorepo wheels only — UV_NO_BUILD=1 blocks uv build globally (Sonar S8541).
RUN mkdir -p /wheels \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/apierror_py \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/authclient \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/mcp_gateway \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/mcp_runtime \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/mcp_tool_descriptors \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_async_db \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_jcs
COPY services/mcp-operator/pyproject.toml services/mcp-operator/uv.lock ./

# Install third-party dependencies from lockfile (wheels only — Sonar S8541).
RUN uv sync --python "$UV_PYTHON" --frozen --no-build --no-install-project --find-links /wheels \
        --no-install-package apierror-py \
        --no-install-package authclient \
        --no-install-package mcp-gateway \
        --no-install-package mcp-runtime \
        --no-install-package mcp-tool-descriptors \
        --no-install-package ibex-async-db \
        --no-install-package ibex-jcs \
    && uv pip install --python /app/.venv/bin/python --no-cache --force-reinstall --no-index --no-deps \
        /wheels/apierror_py-*.whl \
        /wheels/authclient-*.whl \
        /wheels/mcp_gateway-*.whl \
        /wheels/mcp_runtime-*.whl \
        /wheels/mcp_tool_descriptors-*.whl \
        /wheels/ibex_async_db-*.whl \
        /wheels/ibex_jcs-*.whl

# --------------------------------------------------------------------------- #
# Stage 3 — runtime image                                                      #
# --------------------------------------------------------------------------- #
FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 AS runtime
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    IBEX_MCP_OPERATOR_HOST=0.0.0.0 \
    IBEX_MCP_OPERATOR_PORT=8091

# Debian security patches are applied at build time. The slim base lags
# `bookworm-security`: the newest published digest still ships libpam 1.5.2-6+deb12u2
# and libzstd1 1.5.4+dfsg2-5 while the fixed revisions are already in the security
# suite, so refreshing the digest alone does not close them. The upgrade below is
# scoped to packages the base already has, installs nothing new, and is verified by
# scanning the built image for fixable HIGH/CRITICAL advisories (none remain).
# See engineering/quality/base-images.md.
RUN python -m pip uninstall --yes setuptools wheel || true \
    && rm -rf /usr/local/lib/python3.*/site-packages/pip* \
       /usr/local/lib/python3.*/ensurepip \
       /usr/local/bin/pip* \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends libpcre2-8-0=10.42-1+deb12u2 \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /var/log/apt/history.log /var/log/apt/term.log /var/log/apt/eipp.log.xz /var/log/dpkg.log /var/log/alternatives.log /var/cache/ldconfig/aux-cache \
    && groupadd -g 10001 ibex \
    && useradd -u 10001 -g ibex -r -s /sbin/nologin ibex

WORKDIR /app

COPY --from=deps /app/.venv ./.venv
COPY services/mcp-operator/app ./app

USER 10001:10001

EXPOSE 8091

HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8091/health')"]

CMD ["sh", "-c", "exec uvicorn app.main:app --host \"${IBEX_MCP_OPERATOR_HOST:?IBEX_MCP_OPERATOR_HOST must be set}\" --port \"${IBEX_MCP_OPERATOR_PORT}\""]
