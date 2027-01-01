# IBEX Worker service — multi-stage, non-root, uv-managed.
#
# Build:
#   docker build -t ibex-worker:local -f services/worker/Dockerfile .
#
# Run:
#   docker run --rm \
#     -e REDIS_URL=redis://redis:6379/0 \
#     -e REDIS_DB_QUEUE=1 \
#     -e REDIS_DB_RESULTS=3 \
#     ibex-worker:local

FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS deps

# UV_HTTP_TIMEOUT bounds a slow registry fetch; it does not change what is installed.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=0 \
    UV_NO_BUILD=1 \
    UV_HTTP_TIMEOUT=300

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app/services/worker

COPY packages/ibex_async_db /app/packages/ibex_async_db
COPY packages/ibex_credentials /app/packages/ibex_credentials
COPY packages/ibex_idempotency /app/packages/ibex_idempotency
COPY packages/ibex_jcs /app/packages/ibex_jcs
RUN mkdir -p /wheels && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_async_db \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_credentials \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_idempotency \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_jcs
COPY services/worker/pyproject.toml services/worker/uv.lock ./

RUN uv sync --frozen --no-build --no-install-project --find-links /wheels \
    --no-install-package ibex-async-db --no-install-package ibex-idempotency \
    --no-install-package ibex-credentials --no-install-package ibex-jcs \
    && uv pip install --no-deps --no-index --find-links /wheels \
    "ibex-async-db==0.1.0" "ibex-idempotency==0.1.0" "ibex-credentials==0.1.0" \
    "ibex-jcs==0.1.0"

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/services/worker/.venv/bin:$PATH" \
    IBEX_WORKER_BEAT_SCHEDULE_FILE=/var/lib/ibex/celerybeat/celerybeat-schedule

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
    && useradd -u 10001 -g ibex -r -s /sbin/nologin ibex \
    && mkdir -p /var/lib/ibex/celerybeat \
    && chown -R ibex:ibex /var/lib/ibex

WORKDIR /app

# Keep the venv at the same absolute path as the deps stage: uv console-script
# shebangs are absolute, and the worker/beat commands use `celery` directly.
COPY --from=deps /app/services/worker/.venv /app/services/worker/.venv
COPY services/worker/app ./app
COPY services/worker/scripts ./scripts

RUN chmod +x scripts/healthcheck.sh

USER 10001:10001

HEALTHCHECK --interval=15s --timeout=10s --start-period=30s --retries=3 \
    CMD ["./scripts/healthcheck.sh"]

CMD ["celery", "-A", "app.celery_app:celery_app", "worker", \
     "-n", "ibex-worker@%h", \
     "-Q", "extraction,embedding,maintenance,mcp_audit", \
     "--loglevel=info"]
