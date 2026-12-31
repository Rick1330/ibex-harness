# IBEX Context Assembly service — multi-stage, non-root, uv-managed.
#
# HEALTHCHECK is only emitted for a Docker-format build. Podman 5.7 defaults to
# OCI, which drops it: build with `--format docker` or declare an
# equivalent compose `healthcheck`.
#
# Build:
#   podman build -t ibex-context:local -f services/context/Dockerfile .
#
# Run (binds loopback only — ADR-0096; reach it from a sidecar sharing the
# network namespace, not from the host or another container):
#   podman run --rm \
#     -e IBEX_ENV=development \
#     -e IBEX_CONTEXT_MEMORY_BASE_URL=http://memory:8005 \
#     -e IBEX_CONTEXT_MEMORY_API_TOKEN=<memory API token> \
#     -e IBEX_CONTEXT_GRPC_SERVICE_TOKEN=<32-512 char token> \
#     ibex-context:local
#
# Required env at startup:
#   IBEX_ENV                       explicit deployment profile: development,
#                                  staging, or production (never silently
#                                  defaults; unknown/missing fails startup)
#   IBEX_CONTEXT_MEMORY_BASE_URL    memory service base URL (required)
#   IBEX_CONTEXT_MEMORY_API_TOKEN   memory API token (required for retrieval)
#   IBEX_CONTEXT_GRPC_SERVICE_TOKEN shared caller token (required, 32-512 chars;
#                                   must differ from the memory token)
# Protected-profile (staging/production) policy verification:
#   IBEX_CONTEXT_POLICY_PUBLIC_KEYS / _FILE
#                                   policy-snapshot public key set JSON (inline
#                                   wins; protected profiles fail startup
#                                   without keys). Development without keys
#                                   preserves legacy unsigned compatibility;
#                                   development with keys always verifies.
#   IBEX_CONTEXT_POLICY_MIN_EPOCH   minimum accepted snapshot epoch; staging
#                                   and production require >= 1
#   IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS
#                                   comma-separated revoked signing key ids
# Optional:
#   IBEX_CONTEXT_GRPC_ADDR          loopback host:port (default 127.0.0.1:9092)

# --------------------------------------------------------------------------- #
# Stage 1 — copy pinned uv binary (no pip install / setup.py execution)       #
# --------------------------------------------------------------------------- #
FROM ghcr.io/astral-sh/uv:0.7.20@sha256:2fd1b38e3398a256d6af3f71f0e2ba6a517b249998726a64d8cfbe55ab34af5e AS uv

# --------------------------------------------------------------------------- #
# Stage 2 — generate the Python protobuf stubs from the repository protos.    #
#                                                                              #
# grpcio-tools==1.83.1 is pinned through the `stubs` extra in                 #
# services/context/uv.lock, so the generator and its transitive dependencies  #
# come from the lockfile instead of resolving at build time. The stubs are    #
# generated here because packages/proto/gen/ is gitignored and not vendored.  #
# --------------------------------------------------------------------------- #
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS stubs

# UV_HTTP_TIMEOUT bounds a slow registry fetch; it does not change what is installed.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_BUILD=1 \
    UV_HTTP_TIMEOUT=300

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app/services/context

COPY services/context/pyproject.toml services/context/uv.lock ./
COPY packages/ibex_async_db /app/packages/ibex_async_db
COPY packages/ibex_credentials /app/packages/ibex_credentials
COPY packages/ibex_jcs /app/packages/ibex_jcs

RUN mkdir -p /wheels \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_async_db \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_credentials \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_jcs \
    && uv sync --frozen --extra stubs --no-install-project --find-links /wheels \
      --no-install-package ibex-async-db \
      --no-install-package ibex-credentials \
      --no-install-package ibex-jcs \
    && uv pip install --no-deps --no-index --find-links /wheels \
      "ibex-async-db==0.1.0" "ibex-credentials==0.1.0" "ibex-jcs==0.1.0"

COPY packages/proto/proto /src/packages/proto/proto

RUN mkdir -p /gen \
    && /app/services/context/.venv/bin/python -m grpc_tools.protoc \
      -I /src/packages/proto/proto \
      --python_out=/gen \
      --grpc_python_out=/gen \
      /src/packages/proto/proto/ibex/context/v1/context.proto \
      /src/packages/proto/proto/ibex/auth/v1/auth.proto \
      /src/packages/proto/proto/ibex/auth/v1/principal_context.proto

# --------------------------------------------------------------------------- #
# Stage 3 — dependency install (wheels only; no sdist setup.py execution)     #
# --------------------------------------------------------------------------- #
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS deps

# UV_HTTP_TIMEOUT bounds a slow registry fetch; it does not change what is installed.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=0 \
    UV_NO_BUILD=1 \
    UV_HTTP_TIMEOUT=300

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app/services/context

# Copy only lockfile + project manifest first for layer cache efficiency.
COPY services/context/pyproject.toml services/context/uv.lock ./
COPY packages/ibex_async_db /app/packages/ibex_async_db
COPY packages/ibex_credentials /app/packages/ibex_credentials
COPY packages/ibex_jcs /app/packages/ibex_jcs

# Install third-party dependencies from lockfile (wheels only — Sonar S8541).
RUN mkdir -p /wheels \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_async_db \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_credentials \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_jcs \
    && uv sync --frozen --no-build --no-install-project --find-links /wheels \
      --no-install-package ibex-async-db \
      --no-install-package ibex-credentials \
      --no-install-package ibex-jcs \
    && uv pip install --no-deps --no-index --find-links /wheels \
      "ibex-async-db==0.1.0" "ibex-credentials==0.1.0" "ibex-jcs==0.1.0"

# --------------------------------------------------------------------------- #
# Stage 4 — runtime image                                                      #
# --------------------------------------------------------------------------- #
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/

# /gen holds the generated ibex.* stubs; /app holds the app package.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app:/gen"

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

# Copy virtualenv from build stage.
COPY --from=deps /app/services/context/.venv ./.venv

# Copy application source last (cache busting only when code changes).
COPY services/context/app ./app

# Generated gRPC/protobuf stubs (ibex.context.v1.*, ibex.auth.v1.*).
COPY --from=stubs /gen /gen

USER 10001:10001

EXPOSE 9092

# Readiness surface: the standard grpc.health.v1.Health service is registered
# and the server reports SERVING only after it has started, so the health
# surface is now real readiness rather than only a TCP listener. Health RPCs
# stay unauthenticated like the standard protocol. The HEALTHCHECK below stays
# a cheap TCP liveness probe. Resolve the host/port from
# IBEX_CONTEXT_GRPC_ADDR so a ::1 bind is probed on the address that was
# actually opened.
HEALTHCHECK --interval=15s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import os, socket; addr = os.environ.get('IBEX_CONTEXT_GRPC_ADDR', '127.0.0.1:9092'); host, _, port = addr.rpartition(':'); host = host.strip('[]') or '127.0.0.1'; s = socket.create_connection((host, int(port)), timeout=2); s.close()"]

CMD ["python", "-m", "app"]
