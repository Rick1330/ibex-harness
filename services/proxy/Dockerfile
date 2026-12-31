# golang:1.26.12-alpine3.24 — bumped for GO-2026-7037/7039/7049/7051/7052 (net/http,
# mime/multipart); 1.26.11 for GO-2026-6859 (net/http); 1.26.10 for GO-2026-6809 (crypto/x509)
FROM golang:1.26.12-alpine3.24@sha256:f473c015711368d851c672cbbffac9492ca04923772cac4ca142e41a1c18f183 AS build
WORKDIR /src
ARG TARGETOS=linux
ARG TARGETARCH=amd64
COPY go.mod go.sum ./
RUN go mod download -x
COPY packages ./packages
COPY services/proxy ./services/proxy
COPY infra/provider-capabilities ./infra/provider-capabilities
COPY engineering/architecture-v2/contracts/deprecations.json \
     ./engineering/architecture-v2/contracts/deprecations.json
RUN CGO_ENABLED=0 GOOS="${TARGETOS}" GOARCH="${TARGETARCH}" \
    go build -trimpath -o /out/proxy ./services/proxy/cmd/proxy

FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS runtime
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/
# Debian 13 (trixie-slim) runtime base: Alpine v3.25 had no official multi-arch
# arm64 BusyBox at the fixed revision (1.38.0-r12+; full floor 1.38.0-r13), so
# proxy uses the current Debian stable instead. The pinned digest is a multi-arch
# OCI index. apt-get upgrade applies Debian security revisions at build time;
# ca-certificates preserves system CA trust and wget preserves the existing
# healthcheck/CI probes. Setuid/setgid bits are stripped from the Debian base
# userland because the static Go service and wget probe do not need them.
# See engineering/quality/base-images.md.
RUN apt-get update \
  && apt-get upgrade -y --no-install-recommends \
  && apt-get install -y --no-install-recommends ca-certificates wget \
  && rm -rf /var/lib/apt/lists/* \
  && rm -f /var/log/apt/history.log /var/log/apt/term.log /var/log/apt/eipp.log.xz /var/log/dpkg.log /var/log/alternatives.log /var/cache/ldconfig/aux-cache \
  && groupadd -g 10001 ibex \
  && useradd -u 10001 -g ibex -r -s /usr/sbin/nologin ibex \
  && find / -xdev -perm /6000 -exec chmod u-s,g-s {} +
USER 10001:10001
COPY --from=build /out/proxy /usr/local/bin/proxy
COPY --from=build /src/infra/provider-capabilities/manifest.v1.json /etc/ibex/provider-capabilities/manifest.v1.json
ENV IBEX_PROVIDER_CAPABILITY_MANIFEST=/etc/ibex/provider-capabilities/manifest.v1.json
# The deprecation loader resolves DefaultDeprecationsFile
# (engineering/architecture-v2/contracts/deprecations.json) against the working
# directory and its ancestors, so WORKDIR + the repository-relative path is the
# record's location. WORKDIR /app makes that resolution deterministic instead of
# relying on the image's implicit cwd.
WORKDIR /app
COPY --from=build /src/engineering/architecture-v2/contracts/deprecations.json \
     /app/engineering/architecture-v2/contracts/deprecations.json
EXPOSE 8082
ENTRYPOINT ["/usr/local/bin/proxy"]
