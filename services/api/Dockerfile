# IBEX Management API — multi-stage, non-root, uv-managed.
#
# Build:
#   docker build -t ibex-api:local -f services/api/Dockerfile .
#
# Run:
#   docker run --rm -p 8010:8010 \
#     -e IBEX_API_DATABASE_URL=postgresql+asyncpg://ibex:ibex@postgres:5432/ibex \
#     ibex-api:local

FROM ghcr.io/astral-sh/uv:0.7.20@sha256:2fd1b38e3398a256d6af3f71f0e2ba6a517b249998726a64d8cfbe55ab34af5e AS uv

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS deps

# UV_HTTP_TIMEOUT bounds a slow registry fetch; it does not change what is installed.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=0 \
    UV_NO_BUILD=1 \
    UV_HTTP_TIMEOUT=300

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app/services/api

COPY packages/authclient /app/packages/authclient
COPY packages/ibex_async_db /app/packages/ibex_async_db
COPY packages/ibex_idempotency /app/packages/ibex_idempotency
COPY packages/ibex_jcs /app/packages/ibex_jcs
COPY packages/apierror_py /app/packages/apierror_py
# Trusted monorepo wheel only — UV_NO_BUILD=1 blocks uv build globally (Sonar S8541).
RUN mkdir -p /wheels && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/authclient \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_async_db \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_idempotency \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/ibex_jcs \
    && UV_NO_BUILD=0 uv build --wheel --out-dir /wheels /app/packages/apierror_py
COPY services/api/pyproject.toml services/api/uv.lock ./

RUN uv sync --frozen --no-build --no-install-project --find-links /wheels \
    --no-install-package authclient --no-install-package ibex-async-db \
    --no-install-package ibex-idempotency --no-install-package ibex-jcs \
    --no-install-package apierror-py \
    && uv pip install --no-cache --force-reinstall --no-deps --no-index --find-links /wheels \
    "authclient==0.1.5" "ibex-async-db==0.1.0" "ibex-idempotency==0.1.0" "ibex-jcs==0.1.0" \
    "apierror-py==0.1.3"

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/services/api/.venv/bin:$PATH"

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

# Keep the venv at the same absolute path as the deps stage so uv console-script
# shebangs (absolute by default) remain valid without --relocatable.
WORKDIR /app/services/api

COPY --from=deps /app/services/api/.venv ./.venv

COPY services/api/app ./app

# The deprecation emitter resolves its inputs from the repository root, four
# parents above app/middleware/deprecations.py: /app/services/api/app/middleware
# -> /app. Copy exactly the two files it reads (the record and the route
# registry) to that relative location. The rest of contracts/ (evidence,
# canonicalization vectors, test matrix) is never read at runtime.
COPY engineering/architecture-v2/contracts/deprecations.json \
     /app/engineering/architecture-v2/contracts/deprecations.json
COPY engineering/architecture-v2/contracts/rest-route-registry.json \
     /app/engineering/architecture-v2/contracts/rest-route-registry.json

# The management API validates model patterns against the shared golden corpus.
# app/schemas/model_pattern_normalize.py resolves it from the repository root,
# four parents above app/schemas: /app/services/api/app/schemas -> /app, so the
# image needs /app/packages/modelpolicy/testdata/model_pattern_golden.json.
# Copy that one file: the rest of the Go package is never imported here, and a
# missing copy fails model-policy creation at runtime, not at build time.
COPY packages/modelpolicy/testdata/model_pattern_golden.json \
     /app/packages/modelpolicy/testdata/model_pattern_golden.json

USER 10001:10001

EXPOSE 8010

HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/health')"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010", "--no-proxy-headers"]
