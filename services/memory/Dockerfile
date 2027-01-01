# IBEX Memory service — multi-stage, non-root, uv-managed.
#
# Build:
#   docker build -t ibex-memory:local -f services/memory/Dockerfile .
#
# Run:
#   docker run --rm -p 8005:8005 \
#     -e IBEX_MEMORY_DATABASE_URL=postgresql+asyncpg://ibex:ibex@postgres:5432/ibex \
#     ibex-memory:local

FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS deps

# UV_HTTP_TIMEOUT bounds a slow registry fetch; it does not change what is installed.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=0 \
    UV_NO_BUILD=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_HTTP_TIMEOUT=300

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app/services/memory

COPY packages/apierror_py /app/packages/apierror_py
COPY packages/authclient /app/packages/authclient
COPY packages/ibex_async_db /app/packages/ibex_async_db
COPY packages/ibex_idempotency /app/packages/ibex_idempotency
COPY packages/ibex_jcs /app/packages/ibex_jcs
# Trusted monorepo wheel only — UV_NO_BUILD=1 blocks uv build globally (Sonar S8541).
RUN mkdir -p /wheels && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/apierror_py \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/authclient \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_async_db \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_idempotency \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_jcs
COPY services/memory/pyproject.toml services/memory/uv.lock ./

RUN uv sync --frozen --no-build --no-install-project --find-links /wheels \
    --no-install-package apierror-py --no-install-package authclient \
    --no-install-package ibex-async-db --no-install-package ibex-idempotency \
    --no-install-package ibex-jcs \
    && uv pip install --no-cache --force-reinstall --no-deps --no-index --find-links /wheels \
    "apierror-py==0.1.3" "authclient==0.1.5" "ibex-async-db==0.1.0" \
    "ibex-idempotency==0.1.0" "ibex-jcs==0.1.0"

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
# services/memory ships contributor-authored code retained under MIT (see NOTICE).
LABEL org.opencontainers.image.licenses="Apache-2.0 AND MIT" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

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

COPY services/memory/app ./app

USER 10001:10001

EXPOSE 8005

HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8005/health')"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8005"]
