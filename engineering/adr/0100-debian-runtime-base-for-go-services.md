---
title: "ADR-0100: Use Debian 13 trixie-slim for auth, proxy, and relay runtime images"
description: "Architecture decision record 0100: replace the Alpine runtime bases for the auth, proxy, and relay Go services with the digest-pinned Debian 13 trixie-slim multi-arch index after Alpine v3.25 had no fixed official multi-arch arm64 BusyBox artifact."
adrId: "0100"
status: "Accepted"
date: "2026-12-19"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Accepted" date="2026-12-19" id="0100"}
::

# ADR-0100: Use Debian 13 trixie-slim for auth, proxy, and relay runtime images

- **Status:** Accepted
- **Date:** 2026-12-19
- **Authors:** Elshaday Mengesha (@Rick1330)
- **Related:** [base-images.md](../quality/base-images.md), PR #1475, issue #1474
- **Depends on:** [ADR-0097](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0097-v1-supported-profile.md)
  (the supported single-node profile whose runtime images this decision applies to)

## Context

The runtime stages for `services/auth`, `services/proxy`, and `services/relay` build static Go binaries with
`CGO_ENABLED=0` and run them as numeric user `10001:10001`. Their pinned Alpine base images — `alpine:3.24.4`
(`sha256:f59abe65…`, used by `auth`/`proxy`) and `alpine:3.24.2` (`sha256:294b683c…`, used by `relay`) —
shipped BusyBox `1.37.0-r31` in both their amd64 and arm64 manifests. The `v3.24` aarch64 package repository
APKINDEX carried `1.37.0-r32` as its latest revision, and the built runtime images (which run
`apk upgrade --no-cache`) failed the repository's exact HIGH/CRITICAL Trivy image policy with BusyBox `1.37.0-r32`
installed on CVE-2026-124747 and CVE-2026-38754; both `r31` and `r32` are below the applicable v3.24 fix floors
(`1.37.0-r35` and `1.37.0-r33`).

The planned Alpine 3.25.1 refresh could not clear both published architectures. The official `alpine:3.25.1` OCI
index (`sha256:deacde40308b…`, also current `latest`, `3.25`, and `3`) shipped BusyBox `1.38.0-r9` in both amd64
and arm64 manifests; the official `v3.25` aarch64 APKINDEX and package page carried only `1.38.0-r9` (x86_64 carried
`1.38.0-r13`), and `busybox-1.38.0-r12.apk`/`r13.apk` returned HTTP 404 for aarch64. The `v3.25` security database
records CVE-2026-124747 fixed in `1.38.0-r12` and CVE-2026-38755 in `1.38.0-r13` (full floor `r13`), so arm64 r9
remained below the required floor. Alpine's v3.24 fix floors (`1.37.0-r35`/`r33`) do not apply to v3.25, and no
newer stable official multi-arch Alpine tag or repository fixed both architectures as of 2026-12-19.

The runtime contract requires system CA trust (for provider HTTPS, OTLP, and TLS-enabled dependencies), DNS and
`/etc/resolv.conf` behavior, the existing proxy `/etc/ibex` and `/app` layout, numeric nonroot execution, and the
existing `wget` healthchecks plus `cat` PAT-read path used by Compose and CI. Changing probes or scripts was outside
this bounded security remediation.

## Options Considered

1. **Wait for a refreshed official Alpine v3.25+ arm64 artifact and multi-arch digest.** Preserves the smallest image,
   but leaves arm64 below the fix floor indefinitely and keeps the shared image-scan blocker open; rejected for this
   change.
2. **Move to a static/scratch or distroless runtime.** Reduces OS package surface, but lacks the shell, `wget`, and
   `cat` behaviors the existing Compose/CI probes and rootful PAT-read path depend on, and would require broader probe
   and script changes plus explicit CA-bundle and layout management; rejected as the smallest secure fit.
3. **Use the digest-pinned official Debian 13 `trixie-slim` multi-arch OCI index.** Current Debian stable with full
   support through 2028-08, official signed Debian archives, standard shell/coreutils/DNS/CA behavior, and explicit
   `ca-certificates` and `wget` packages preserve the existing contract. Accepted, with hardening and follow-up
   obligations recorded below.

## Decision

Pin the runtime stages of `services/auth`, `services/proxy`, and `services/relay` to
`debian@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0` (Debian 13 `trixie-slim` OCI
image index, built 2026-11-23) as stage `runtime`. Each runtime stage:

- runs `apt-get update && apt-get upgrade -y --no-install-recommends` to apply Debian security revisions at build
  time and installs only `ca-certificates` and `wget` with `--no-install-recommends`, then removes
  `/var/lib/apt/lists/*`;
- creates group and user `10001` (`ibex`, `nologin`, locked) and runs as `USER 10001:10001`;
- strips setuid/setgid bits from the Debian base userland (`find / -xdev -perm /6000 -exec chmod u-s,g-s {} +`)
  because the static Go services and `wget` probe do not need them;
- preserves the existing binaries, license material, proxy manifest/deprecations layout and `WORKDIR`, ports, and
  relay `HEALTHCHECK`, with no vulnerability suppressions or waivers.

The decision is recorded in `engineering/quality/base-images.md`, `engineering/THIRD-PARTY-NOTICES.md`, and the
comment-only scope update in `.github/workflows/image-security-refresh.yml`; the completion-matrix evidence citations
were refreshed for the shifted documentation line ranges.

## Consequences

- Alpine BusyBox is removed from all three runtime images on both amd64 and arm64. Cold-built images and exact-policy
  Trivy scans on both architectures reported 0 CRITICAL/HIGH fixable findings (Debian 13.8, 88 packages), and
  both-architecture smoke checks passed nonroot startup, `/health`/`/ready` readiness, relay default-off exit 0, and
  the relay image `HEALTHCHECK`.
- The runtime images are larger and carry a broader Debian userland/package surface than Alpine. Build-time
  resolution remains unpinned against mutable `trixie`/`trixie-updates`/`trixie-security` indexes, consistent with the
  other Debian images; reproducibility also remains unmet (matrix P1-10) and requires a separate builder decision.
- Debian security updates enter through the build-time upgrade and digest refresh. `auth`, `proxy`, and `relay` are
  currently outside the scheduled `image-security-refresh.yml` matrix, and the blocking `docker-publish.yml`
  `scan-image-*` jobs scan only the amd64 archive; both are recorded follow-up gaps in `base-images.md`. The local
  both-architecture evidence in this change is not a protected arm64 CI gate.
- Existing deployment profiles and data paths are unchanged; no application code, API/proto contract, migration, or
  tenancy behavior changes. Reverting to another runtime base requires a new ADR that supersedes this one.

## Rollout / Migration Plan

Build and scan both target architectures before publish, exercise both-architecture nonroot/health/readiness smoke
checks, and let the normal Docker Publish workflow rebuild the auth, proxy, and relay images. There is no data or
schema migration. Rollback must follow the superseding-ADR rule: create a new ADR that supersedes this one, select a
base that has fixed revisions for both amd64 and arm64 (or a previously scanned image digest), and run the
both-architecture Trivy scan before publish. A plain revert to the prior Alpine base would rebuild the v3.24 aarch64
repository's BusyBox `1.37.0-r32`, which is below the fix floor, so it would not restore a passing image on both
architectures; an already-published Alpine image does not pass through this gate when redeployed. Future digest refresh
must update `engineering/quality/base-images.md` and add the services to the refresh matrix as a separate change.

## References

- [Base images — recorded pins](../quality/base-images.md)
- [Issue #1474](https://github.com/Rick1330/ibex-harness/issues/1474) and PR #1475
- Alpine v3.25 security database: <https://secdb.alpinelinux.org/v3.25/main.json>
- Alpine v3.25 aarch64 BusyBox package page: <https://pkgs.alpinelinux.org/package/v3.25/main/aarch64/busybox>
- Debian releases and support: <https://www.debian.org/releases/>
