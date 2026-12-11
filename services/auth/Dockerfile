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

FROM alpine@sha256:69447917796609cfd4bc55d0e4989e311549510ca3c5ee4eb768e25dce5f78bc
LABEL org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Rick1330/ibex-harness"
COPY LICENSE NOTICE engineering/THIRD-PARTY-NOTICES.md engineering/licenses /usr/share/doc/ibex/
# CVE-2026-14456: openssl 3.5.7 → 3.5.8 (alpine 3.24 image lag vs package index)
# CVE-2026-85091: zlib 1.3.2-r0 → 1.3.2-r1
# CVE-2026-107891: musl and musl-utils 1.2.6-r2 → 1.2.6-r3
RUN apk upgrade --no-cache \
  && adduser -D -H -u 10001 ibex
USER 10001:10001
COPY --from=build /out/auth /usr/local/bin/auth
COPY --from=build /out/bootstrap /usr/local/bin/ibex-bootstrap
EXPOSE 8081
ENTRYPOINT ["/usr/local/bin/auth"]
