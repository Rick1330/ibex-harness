# IBEX Console — Nuxt 4 SSR (node-server preset), multi-stage, non-root, pnpm.
#
# HEALTHCHECK is only emitted for a Docker-format build. Podman 5.7 defaults to
# OCI, which drops it: build with `--format docker` or declare an
# equivalent compose `healthcheck`.
#
# Build:
#   podman build -t ibex-console:local -f services/console/Dockerfile .
#
# Run (the operator API origin stays server-side; never expose it to the
# browser as a public runtime config value):
#   podman run --rm -p 3000:3000 \
#     -e IBEX_OPERATOR_API_ORIGIN=https://<edge-origin> \
#     -e IBEX_OPERATOR_API_INTERNAL_ORIGIN=http://<internal-api-origin> \
#     -e IBEX_OPERATOR_SESSION_COOKIE_NAME=ibex_session \
#     ibex-console:local
#
# The origin must be the HTTPS edge URL. The BFF refuses to set the session
# cookie over a non-HTTPS origin (services/console/server/utils/operator/http.ts;
# ADR-0097 §4), so an `http://` upstream value here would authenticate and then
# fail to persist the session.
#
# The internal origin is a separate, server-only probe target for `/ready`. It
# is never exposed to the browser and the probe is credential-free. Unset keeps
# `/ready` at "console is serving" without checking upstream health.
#
# Runtime env read by the Nitro BFF / server:
#   IBEX_OPERATOR_API_ORIGIN          upstream operator API base URL (edge HTTPS)
#   IBEX_OPERATOR_API_INTERNAL_ORIGIN server-only `/ready` upstream probe origin
#   IBEX_OPERATOR_SESSION_COOKIE_NAME session cookie name (default ibex_session)
#   NUXT_PUBLIC_IBEX_ENV              public environment label (no secrets)
#   HOST / PORT                       Nitro listen address (0.0.0.0:3000 here)
#
# Secrets are injected at run time. No credential or upstream origin is baked
# into this image.
#
# npm, npx and corepack are removed from stage 2: the SSR server never calls them
# (`CMD` is `node .output/server/index.mjs`), and npm's bundled node_modules was
# the source of every HIGH finding this image used to scan with. The base image's
# yarn shim stays — it carries no dependency tree of its own and scans clean.

# --------------------------------------------------------------------------- #
# Stage 1 — workspace install and production build.                            #
# --------------------------------------------------------------------------- #
FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS build

ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0

RUN corepack enable && corepack prepare pnpm@9.15.9 --activate

WORKDIR /src

# Workspace configuration and every workspace manifest pnpm needs for a frozen
# filtered install. .npmrc is part of the install contract (node-linker=hoisted).
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
COPY site/package.json ./site/package.json
COPY packages/proto/package.json ./packages/proto/package.json
COPY services/console/package.json ./services/console/package.json

RUN pnpm install --frozen-lockfile --filter @ibex/console...

# Copy the application source after the dependency layer.
COPY services/console ./services/console

RUN NODE_ENV=production pnpm --filter @ibex/console build

# --------------------------------------------------------------------------- #
# Stage 2 — runtime image (Nitro node-server output only).                     #
# --------------------------------------------------------------------------- #
FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS runtime
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/

ENV NODE_ENV=production \
    HOST=0.0.0.0 \
    PORT=3000

# Debian security patches are applied at build time: the pinned node base lags
# `bookworm-security`, so a digest refresh alone leaves fixable HIGH advisories in
# libpam, libzstd and zlib. The upgrade installs nothing new and is verified by
# scanning the built image. See engineering/quality/base-images.md.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /var/log/apt/history.log /var/log/apt/term.log /var/log/apt/eipp.log.xz /var/log/dpkg.log /var/log/alternatives.log /var/cache/ldconfig/aux-cache \
    && groupadd -g 10001 ibex \
    && useradd -u 10001 -g ibex -r -s /usr/sbin/nologin ibex

# Drop the package managers. The runtime entrypoint is `node
# .output/server/index.mjs`; npm, npx and corepack are never invoked after the
# build stage, and every HIGH finding this image used to scan with (all ten:
# brace-expansion x5, ip-address, pacote, picomatch, sigstore) resolved under
# /usr/local/lib/node_modules/npm/node_modules/. The build stage keeps them —
# `corepack prepare pnpm@9.15.9` needs corepack. The trees and the shims that
# point into them go together, and the check is build-time so a base-image change
# that brings npm back fails here instead of reaching the scanner.
RUN rm -rf /usr/local/lib/node_modules/npm \
           /usr/local/lib/node_modules/corepack \
           /usr/local/bin/npm \
           /usr/local/bin/npx \
           /usr/local/bin/corepack \
    && ! command -v npm \
    && ! command -v npx \
    && ! command -v corepack \
    && node --version

WORKDIR /app

COPY --from=build /src/services/console/.output ./.output

USER 10001:10001

EXPOSE 3000

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD ["node", "-e", "const p = process.env.NITRO_PORT || process.env.PORT || '3000'; fetch(`http://127.0.0.1:${p}/`).then((res) => process.exit(res.ok ? 0 : 1)).catch(() => process.exit(1))"]

CMD ["node", ".output/server/index.mjs"]
