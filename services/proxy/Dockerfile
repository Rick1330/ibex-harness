# golang:1.26.12-alpine3.24 — bumped for GO-2026-7037/7039/7049/7051/7052 (net/http,
# mime/multipart); 1.26.11 for GO-2026-6859 (net/http); 1.26.10 for GO-2026-6809 (crypto/x509)
FROM golang@sha256:f473c015711368d851c672cbbffac9492ca04923772cac4ca142e41a1c18f183 AS build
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

FROM alpine@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/
# Alpine 3.25.1 base carries busybox 1.38.0-r9+ (the upgrade resolves 1.38.0-r13
# on amd64; arm64 stays 1.38.0-r9), fixing CVE-2026-124747 (fixed 1.37.0-r35) and
# CVE-2026-38754 (fixed 1.37.0-r33) on both published architectures (amd64, arm64).
RUN apk upgrade --no-cache \
  && adduser -D -H -u 10001 ibex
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
