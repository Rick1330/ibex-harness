# IBEX Evidence Relay — multi-stage, non-root, static Go binary.
#
# Build:
#   podman build -t ibex-relay:local -f services/relay/Dockerfile .
#   docker build -t ibex-relay:local -f services/relay/Dockerfile .
#
# The daemon is default-off: with IBEX_RELAY_ENABLED=false it validates its
# configuration, logs why it is inert, and exits 0 without connecting to
# anything. Enabling it requires IBEX_RELAY_POSTGRES_DSN and
# IBEX_RELAY_CLICKHOUSE_DSN (services/relay/README.md, ADR-0085).
#
# The runtime image is inert on start by design, so a restart policy turns a
# disabled container into a restart loop: enable the gate before deploying it.
# GAP-011 stays open (no hosted/HA profile enables this daemon).

# golang:1.26.12-alpine3.24 — the same build pin as services/proxy and
# services/auth. The build copies the whole packages tree, which includes the
# generated protobuf stubs (packages/proto/gen/go/…, gitignored): the relay
# reaches ibex.auth.v1 through packages/pgtenant, so `buf generate` must run
# before the image build, exactly as it does for auth and proxy.
FROM golang:1.26.12-alpine3.24@sha256:f473c015711368d851c672cbbffac9492ca04923772cac4ca142e41a1c18f183 AS build
WORKDIR /src
ARG TARGETOS=linux
ARG TARGETARCH=amd64
COPY go.mod go.sum ./
RUN go mod download -x
COPY packages ./packages
COPY services/relay ./services/relay
RUN CGO_ENABLED=0 GOOS="${TARGETOS}" GOARCH="${TARGETARCH}" \
    go build -trimpath -o /out/relay ./services/relay/cmd/relay

FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS runtime
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/
# Shared Debian 13 (trixie-slim) runtime base with services/auth and
# services/proxy: Alpine v3.25 had no official multi-arch arm64 BusyBox at the
# fixed revision (1.38.0-r12+; full floor 1.38.0-r13), so relay uses the current
# Debian stable instead. The pinned digest is a multi-arch OCI index. apt-get
# upgrade applies Debian security revisions at build time; ca-certificates
# preserves system CA trust and wget preserves the image HEALTHCHECK below.
# Setuid/setgid bits are stripped from the Debian base userland because the
# static Go service and wget probe do not need them. The image scan gate blocks
# CRITICAL/HIGH. See engineering/quality/base-images.md.
RUN apt-get update \
  && apt-get upgrade -y --no-install-recommends \
  && apt-get install -y --no-install-recommends ca-certificates wget \
  && rm -rf /var/lib/apt/lists/* \
  && rm -f /var/log/apt/history.log /var/log/apt/term.log /var/log/apt/eipp.log.xz /var/log/dpkg.log /var/log/alternatives.log /var/cache/ldconfig/aux-cache \
  && groupadd -g 10001 ibex \
  && useradd -u 10001 -g ibex -r -s /usr/sbin/nologin ibex \
  && find / -xdev -perm /6000 -exec chmod u-s,g-s {} +
USER 10001:10001
COPY --from=build /out/relay /usr/local/bin/relay
EXPOSE 8081
# Liveness only. /ready is the dependency gate (Postgres + ClickHouse) and
# belongs to the deployment, not to the image; /health proves the process is
# serving. The Go siblings carry no HEALTHCHECK because every profile that runs
# them declares one — no profile runs the relay today, so the image carries it.
# Like the Python images (services/context, services/console), Podman 5.7
# defaults to the OCI format, which drops HEALTHCHECK: build with
# `podman build --format docker` to keep it.
#
# Shell form on purpose: the probe resolves IBEX_PORT when the check runs, from
# the same variable and default (8081) the HTTP server binds to
# (services/relay/internal/config/env_config.go). The exec form would freeze the
# port at build time and report a relay on a non-default port as unhealthy.
# DL3025 is suppressed for this instruction only: hadolint 2.13+ extends the rule
# to the HEALTHCHECK CMD, which is not a container CMD/ENTRYPOINT, and the exec
# form is exactly the defect described above.
# hadolint ignore=DL3025
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
    CMD wget -qO- "http://127.0.0.1:${IBEX_PORT:-8081}/health"
ENTRYPOINT ["/usr/local/bin/relay"]
