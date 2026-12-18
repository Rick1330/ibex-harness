# golang:1.26.12-alpine3.24 — bumped for GO-2026-7037/7039/7049/7051/7052 (net/http,
# mime/multipart); 1.26.11 for GO-2026-6859 (net/http); 1.26.10 for GO-2026-6809 (crypto/x509)
FROM golang@sha256:f473c015711368d851c672cbbffac9492ca04923772cac4ca142e41a1c18f183 AS build
WORKDIR /src
ARG TARGETOS=linux
ARG TARGETARCH=amd64
COPY go.mod go.sum ./
RUN go mod download -x
COPY packages ./packages
COPY services/auth ./services/auth
RUN CGO_ENABLED=0 GOOS="${TARGETOS}" GOARCH="${TARGETARCH}" \
    go build -trimpath -o /out/auth ./services/auth/cmd/auth \
 && CGO_ENABLED=0 GOOS="${TARGETOS}" GOARCH="${TARGETARCH}" \
    go build -trimpath -o /out/bootstrap ./services/auth/cmd/bootstrap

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
COPY --from=build /out/auth /usr/local/bin/auth
COPY --from=build /out/bootstrap /usr/local/bin/ibex-bootstrap
EXPOSE 8081
ENTRYPOINT ["/usr/local/bin/auth"]
