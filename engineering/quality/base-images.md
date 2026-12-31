# Base images — recorded pins

Every `FROM` in this repository pins a digest. This file records **what each digest is, when it was pinned, and what
the build therefore inherits**, so that a base refresh is a reviewable change instead of an opaque one-line edit.

This is a record, not a policy. `DEPENDENCIES.md` §10 states which images are preferred; where the two disagree, this
file describes what actually ships and the disagreement is a defect to fix, not a choice to make. The Alpine-to-Debian runtime-base decision for `auth`, `proxy`, and `relay` is recorded in [ADR-0100](../adr/0100-debian-runtime-base-for-go-services.md).

## Security patches are applied at build time

Every runtime stage that installs Debian or Alpine packages now runs an upgrade of the
packages the base already carries (`apt-get upgrade --no-install-recommends` /
`apk upgrade --no-cache`). It adds no repository. For the upgrade-only stages it installs
nothing new; the exceptions are `auth`, `proxy` and `relay`, whose Debian runtime stages also
install `ca-certificates` and `wget` explicitly (see "What a build inherits"). The one Debian
image that does **not** run an upgrade is `infra/compose/v1-single-node/postgres`, whose gap is
recorded under "What a build inherits".

This supersedes the earlier note that a digest refresh alone carries the fixes. On
2026-12-01 the newest published `python:3.12-slim-bookworm` and `node:22-bookworm-slim`
digests still shipped `libpam-modules 1.5.2-6+deb12u2` and `libzstd1 1.5.4+dfsg2-5`, while
`bookworm-security` already carried `+deb12u3` and `+deb12u1`. Refreshing the digest changed
nothing; the build-time upgrade moved both, and a scan of the rebuilt image with
`--ignore-unfixed --severity HIGH,CRITICAL` reports no remaining fixable finding.

Consequence: the image scan no longer measures how fresh the digest is. It measures the
package set, and a base refresh is still required for kernel-level or toolchain changes.

### The upgrade layer goes stale in the build cache

That upgrade has a cache key made of its parent layers and its own instruction text. Debian
publishing a new point release changes neither, so `cache-from: type=gha,scope=<service>` in
`docker-publish.yml` restores the layer from cache and it does not re-run until a parent layer
changes — which is why the same commit can scan clean in one build and red in another. The image
then keeps whatever package revisions were current when the layer was built: the scan measures
the cache, not the archive. The layer is not old in the sense of age — the upgrade line landed on
2026-12-01 (`bd8cb554`) — it is stale relative to the archive.

Observed on 2026-12-09 on the **pull-request ref** for #1387 (branch `test/c2b-prepared-probe`;
its only Dockerfile change is a `COPY` at `runtime 9/9`, downstream of the upgrade at
`runtime 3/9`, which is why that layer stayed `CACHED`). All seven `scan-image-*` jobs reported
`Total: 10 (HIGH: 10, CRITICAL: 0)` — ten findings from exactly two advisories, one per affected
binary package:

| CVE | Packages | Installed (cached layer) | Fixed (archive) |
|---|---|---|---|
| CVE-2026-53613 | `bsdutils`, `libblkid1`, `libmount1`, `libsmartcols1`, `libuuid1`, `mount`, `util-linux`, `util-linux-extra` | `2.38.1-5+deb12u3` (`bsdutils` carries the epoch: `1:2.38.1-5+deb12u3`) | `2.38.1-5+deb12u4` |
| CVE-2026-136270 | `libc6`, `libc-bin` | `2.36-9+deb12u14` | `2.36-9+deb12u15` |

The same commit rebuilt cold, with the layer actually re-executed, resolved both advisories from
the archive the image already trusts (`apt-get update` with default signature verification,
`--no-install-recommends`, no new repository) and scanned clean on all seven. The ten findings were
all Debian packages; no Python or Node package carried one in either scan, and the interpreter
versions were unchanged (`Python 3.12.16` in `api`, `context`, `embedder`, `memory`, `worker`;
`Python 3.13.18` in `mcp-memory`, which is a different base digest; `Node v22.23.4` in `console`).

**`main`'s scans were green, but its images were not fixed.** The 2026-12-07 build was 37/37 green
and also served the upgrade layer as `CACHED`; the `image-sboms` artifact from that run records
`bsdutils 1:2.38.1-5+deb12u3`, `util-linux 2.38.1-5+deb12u3`, `libmount1 2.38.1-5+deb12u3` and
`libc6`/`libc-bin 2.36-9+deb12u14` in **all seven** Debian images it pushed to `:latest`. The
2026-12-08 12:52 run pushed nine more images from the same cached layer before `sbom-images` and
`publish-gate` failed and `push-console` was cancelled; the 2026-12-08 14:01 and 2026-12-09 runs
were scheduled-CI triggers, and the change detector is gated to push-triggered CI, so every build,
scan and push job was skipped and only `notify` ran.

So the green scans of 2026-12-07/08 measure the vulnerability database of that moment, not a fixed
package set: the advisories surfaced on 2026-12-09. The published `:latest` tags carry the
vulnerable revisions and need a refresh **and a republish**. This workflow performs the first only.

### Scheduled cache refresh

`.github/workflows/image-security-refresh.yml` refreshes the cache of **the default branch** — a
scheduled run always executes there, and a `workflow_dispatch` writes whichever ref it is
dispatched on. Weekly (Monday 05:30 UTC) and on demand, for ten published Debian service images
(`api`, `auth`, `console`, `context`, `embedder`, `mcp-memory`, `memory`, `proxy`, `relay`,
`worker`), it:

1. rebuilds the image **once per published architecture** (`linux/amd64` and `linux/arm64`) with
   `no-cache-filters: runtime`, so the `runtime` stage — the one that carries the upgrade — is
   built without cache. `uv`, `stubs`, `deps` and `build` keep theirs **where that platform's
   cache index still holds them**: the second build of a service finds only the first platform's
   chains and rebuilds its earlier stages;
2. scans each architecture's archive separately with this file's policy (`--severity
   CRITICAL,HIGH --ignore-unfixed --exit-code 1`) and prints, from each built image, the Debian
   version and the five package versions the inventory step queries (`libc6`, `libc-bin`,
   `bsdutils`, `libmount1`, `util-linux`);
3. writes the new layers back to the `scope=<service>` entries that `docker-publish.yml` reads and
   writes on that branch.

A separate `refresh-postgres` job builds `infra/compose/v1-single-node/postgres/Dockerfile` fresh
(`no-cache: true`) for both `linux/amd64` and `linux/arm64`, scans both archives with the same
policy (`--severity CRITICAL,HIGH --ignore-unfixed --exit-code 1`, with a scanner failure that
produces no findings table distinguished from findings), uploads the
`image-security-refresh-postgres` evidence artifact, and writes no BuildKit cache scope (postgres
has no `docker-publish.yml` consumer). The refresh remains cache/evidence-only and does not
publish.

Both architectures are covered because `docker-publish.yml` publishes
`linux/amd64,linux/arm64` while its blocking `scan-image-*` jobs scan only the amd64 archive; an
amd64-only refresh would leave arm64 refreshed by nothing and scanned by nothing. Three limits are
recorded rather than smoothed over. The two platform exports share one scope and the second
replaces the first's cache index, so amd64 is built last and stays warm while arm64 rebuilds from
the archive on the next publish. The refresh and `docker-publish.yml` share one concurrency group
per ref (`image-cache-write-<ref>`) with `queue: max`, so the two cannot export to the same cache
scope at the same time: a publish that began before a refresh cannot write its stale runtime layer
after it. `queue: max` queues up to 100 pending runs in FIFO order instead of replacing the pending
one, but it is not an unbounded durable queue: once the group holds 100 pending runs, GitHub cancels
any further run and it is not preserved, so a refresh or publish lost that way has to be re-run by
hand. The lock also serialises them, so on `main` a publish waits for a running refresh (bounded by
its `timeout-minutes: 300`) and a refresh waits for a running publish. And a
**pull-request ref has its own cache namespace**, which this workflow
neither invalidates nor rewrites: clearing a specific PR's stale cache is a separate act on that
ref, not something a default-branch refresh achieves.

Both queue facts are from GitHub's own references: the
[concurrency guide](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
states that `queue: max` allows up to 100 pending runs and that "when the queue is full, any
additional jobs or workflow runs are canceled", and the
[Actions limits](https://docs.github.com/en/actions/reference/limits) caps the concurrency group
queue at 100 workflow runs.

Normal PR and publish builds keep full cache reuse for the platform the refresh leaves warm
(amd64); the other leg rebuilds from the archive on the next publish after a refresh. The run
bounds how stale the default branch's
Debian resolution can get, but it is not the only thing that re-runs the layer — any change to an
earlier stage does too — and it does not republish, so a green run is not an attestation of the
image on GHCR. A scan failure or an unreachable vulnerability database fails the job — a database
download error is never reported as a clean image. The first run also builds the arm64 stages under
QEMU, so it is the slowest one.

Verification status: on 2026-12-09 the seven images were rebuilt cold and scanned clean for
**amd64 only** (`Debian 12.15`, `libc6`/`libc-bin 2.36-9+deb12u15`, `bsdutils`
`1:2.38.1-5+deb12u4`, `libmount1`/`util-linux` `2.38.1-5+deb12u4`). No arm64 result is claimed
here until the workflow itself produces one. No workflow result is claimed here yet for the three
added matrix entries (`auth`, `proxy`, `relay`) or the `refresh-postgres` job.

The refresh does **not** publish. `docker-publish.yml` has no `push:` trigger: it runs from
`workflow_run` after a CI run on `main`, and only when that push set `run_docker` or `run_go` —
that is, when it matched the publish path filters or changed Go — or from `workflow_dispatch`. A
refreshed image therefore reaches GHCR on the next `main` push that matches those filters, or with
`gh workflow run docker-publish.yml -f image_tag=latest`. A docs-only or workflow-only push sets
neither flag, so `resolve-tag` is skipped and `:latest` keeps the image it had. `refresh-postgres`
likewise publishes nothing; postgres has no GHCR publish path. Whether a scheduled refresh should
publish by itself is a release policy decision and is not taken here (unchanged).

Consequence for local verification: a plain `docker build` after a security refresh may still
report the old package versions, because it reuses the same cached layer. Verify a security fix
with `--no-cache-filter runtime` (or a cold cache), never with the cached build — and note that the
filter selects a stage by name, so it applies only to Dockerfiles whose final stage is named
`runtime`; `infra/migrations` remains Alpine with no named final stage (see the verification note
below).

## Scope and provenance

- **13 Dockerfiles, 33 `FROM` lines, 8 distinct images**, counted from the tree with the command in
  [Regenerating](#regenerating).
- The **11 `services/*/Dockerfile` files (30 `FROM` lines)** carry the recorded tag immediately before the digest
  (`python:3.12-slim-bookworm@sha256:…`): the tag lets Dependabot resolve the intended update line instead of
  `latest`, while the digest remains the immutable content pin. The 2 `infra/` Dockerfiles (3 `FROM` lines:
  `infra/migrations/Dockerfile`, `infra/compose/v1-single-node/postgres/Dockerfile`) remain digest-only and outside
  P2-25's Dependabot docker coverage; for those, the **tag** column is the digest's
  `org.opencontainers.image.version` annotation in the registry, which is how the upstream publisher names the tag
  that produces that digest.
- **Pinned** is the date the digest entered that particular file on `origin/main`
  (`git log -1 --format=%ad -S<digest> -- <file>`). The same digest can show different dates in different files
  because the file itself was added later.
- **Base built** is the `org.opencontainers.image.created` timestamp of the manifest's `amd64` entry
  (`podman manifest inspect`). `pgvector/pgvector` publishes no annotations, so its date comes from the image config
  and its version was read from the image (`vector.control` `default_version = 0.8.6`, `PG_MAJOR=16`).

## Distinct base images

| Image | Digest | Base built | First pinned in the tree |
|---|---|---|---|
| `alpine:3.24.1` | `sha256:28bd5fe8b56d1bd048e5babf5b10710ebe0bae67db86916198a6eec434943f8b` | 2026-06-16 | 2026-09-19 |
| `debian:trixie-slim` | `sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0` | 2026-11-23 | 2026-12-19 |
| `ghcr.io/astral-sh/uv:0.7.20` | `sha256:2fd1b38e3398a256d6af3f71f0e2ba6a517b249998726a64d8cfbe55ab34af5e` | 2025-07-09 | 2026-08-25 |
| `golang:1.26.12-alpine3.24` | `sha256:f473c015711368d851c672cbbffac9492ca04923772cac4ca142e41a1c18f183` | 2026-12-08 | 2026-12-11 |
| `node:22-bookworm-slim` | `sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070` | 2026-12-09 | 2026-12-16 |
| `pgvector/pgvector:0.8.6-pg16` | `sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b` | 2026-08-13 | 2026-11-14 |
| `python:3.12-slim-bookworm` | `sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64` | 2026-11-24 | 2026-12-16 |
| `python:3.13-slim-bookworm` | `sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3` | 2026-11-24 | 2026-12-16 |

## Every `FROM` in the tree

| Dockerfile | Stage | Image | Digest | Pinned |
|---|---|---|---|---|
| `infra/compose/v1-single-node/postgres/Dockerfile` | final | `pgvector/pgvector:0.8.6-pg16` | `sha256:ccc6e83d6e35…` | 2026-11-14 |
| `infra/migrations/Dockerfile` | build | `golang:1.26.12-alpine3.24` | `sha256:f473c0157113…` | 2026-12-11 |
| `infra/migrations/Dockerfile` | final | `alpine:3.24.1` | `sha256:28bd5fe8b56d…` | 2026-09-19 |
| `services/api/Dockerfile` | uv | `ghcr.io/astral-sh/uv:0.7.20` | `sha256:2fd1b38e3398…` | 2026-09-09 |
| `services/api/Dockerfile` | deps | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/api/Dockerfile` | runtime | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/auth/Dockerfile` | build | `golang:1.26.12-alpine3.24` | `sha256:f473c0157113…` | 2026-12-11 |
| `services/auth/Dockerfile` | runtime | `debian:trixie-slim` | `sha256:8aa5a7bf5a19…` | 2026-12-19 |
| `services/console/Dockerfile` | build | `node:22-bookworm-slim` | `sha256:bb1bfa8eeb0e…` | 2026-12-16 |
| `services/console/Dockerfile` | runtime | `node:22-bookworm-slim` | `sha256:bb1bfa8eeb0e…` | 2026-12-16 |
| `services/context/Dockerfile` | uv | `ghcr.io/astral-sh/uv:0.7.20` | `sha256:2fd1b38e3398…` | 2026-11-07 |
| `services/context/Dockerfile` | stubs | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/context/Dockerfile` | deps | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/context/Dockerfile` | runtime | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/embedder/Dockerfile` | uv | `ghcr.io/astral-sh/uv:0.7.20` | `sha256:2fd1b38e3398…` | 2026-08-25 |
| `services/embedder/Dockerfile` | deps | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/embedder/Dockerfile` | runtime | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/mcp-memory/Dockerfile` | uv | `ghcr.io/astral-sh/uv:0.7.20` | `sha256:2fd1b38e3398…` | 2026-08-25 |
| `services/mcp-memory/Dockerfile` | deps | `python:3.13-slim-bookworm` | `sha256:f0fa218d5b06…` | 2026-12-16 |
| `services/mcp-memory/Dockerfile` | runtime | `python:3.13-slim-bookworm` | `sha256:f0fa218d5b06…` | 2026-12-16 |
| `services/mcp-operator/Dockerfile` | uv | `ghcr.io/astral-sh/uv:0.7.20` | `sha256:2fd1b38e3398…` | 2026-10-20 |
| `services/mcp-operator/Dockerfile` | deps | `python:3.13-slim-bookworm` | `sha256:f0fa218d5b06…` | 2026-12-16 |
| `services/mcp-operator/Dockerfile` | runtime | `python:3.13-slim-bookworm` | `sha256:f0fa218d5b06…` | 2026-12-16 |
| `services/memory/Dockerfile` | uv | `ghcr.io/astral-sh/uv:0.7.20` | `sha256:2fd1b38e3398…` | 2026-08-26 |
| `services/memory/Dockerfile` | deps | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/memory/Dockerfile` | runtime | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/proxy/Dockerfile` | build | `golang:1.26.12-alpine3.24` | `sha256:f473c0157113…` | 2026-12-11 |
| `services/proxy/Dockerfile` | runtime | `debian:trixie-slim` | `sha256:8aa5a7bf5a19…` | 2026-12-19 |
| `services/relay/Dockerfile` | build | `golang:1.26.12-alpine3.24` | `sha256:f473c0157113…` | 2026-12-11 |
| `services/relay/Dockerfile` | runtime | `debian:trixie-slim` | `sha256:8aa5a7bf5a19…` | 2026-12-19 |
| `services/worker/Dockerfile` | uv | `ghcr.io/astral-sh/uv:0.7.20` | `sha256:2fd1b38e3398…` | 2026-08-31 |
| `services/worker/Dockerfile` | deps | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |
| `services/worker/Dockerfile` | runtime | `python:3.12-slim-bookworm` | `sha256:44cf1793efa7…` | 2026-12-16 |

Two divergences are visible in the table and are not resolved here, because each one changes a published digest and
that is its own change:

- `infra/migrations` remains on `alpine:3.24.1`; `auth`, `proxy` and `relay` moved to
  `debian:trixie-slim` (see the Alpine note below), while the other Debian images run `bookworm-slim`.
- `mcp-memory` and `mcp-operator` run `python:3.13-slim-bookworm`, while the other Python services run `3.12`.

## What a build inherits

Each image below is listed with the package manager it actually runs, what it pins, and every index those managers
resolve against at build time. An **index** is mutable: nothing in this repository pins its contents, so two builds of
the same commit can resolve different bytes from it. The base digest pins the packages already inside the image; it
does not pin what a package manager installs on top.

| Dockerfile | OS package manager | Pinned packages | Other resolution at build time | Mutable indexes |
|---|---|---|---|---|
| `infra/compose/v1-single-node/postgres` | `apt-get` (final) | `pgbackrest=2.60.0-1.pgdg12+1` | — | Debian `bookworm`, `bookworm-updates`, `bookworm-security` (`deb.debian.org`) **and** PGDG `bookworm-pgdg` (`apt.postgresql.org`) |
| `infra/migrations` | `apk` (final) | none — upgrade only | `go mod download` (build; `go.sum`-verified) | Alpine `v3.24` main + community; Go module proxy |
| `services/api` | `apt-get` (runtime) | `libpcre2-8-0=10.42-1+deb12u2` | `uv sync --frozen` from `uv.lock` (deps) | Debian; PyPI (lockfile-pinned) |
| `services/auth` | `apt-get` (runtime) | none — upgrade + `ca-certificates`, `wget` | `go mod download` (build; `go.sum`-verified) | Debian `trixie`, `trixie-updates`, `trixie-security`; Go module proxy |
| `services/console` | `apt-get` (runtime) | none — upgrade only | `corepack prepare pnpm@9.15.9`; `pnpm install --frozen-lockfile` from `pnpm-lock.yaml` | Debian; npm registry (pnpm tarball, dependency tarballs) |
| `services/context` | `apt-get` (runtime) | `libpcre2-8-0=10.42-1+deb12u2` | `uv sync --frozen` (stubs, deps) | Debian; PyPI (lockfile-pinned) |
| `services/embedder` | `apt-get` (runtime) | `libpcre2-8-0=10.42-1+deb12u2` | `uv sync --frozen` from `uv.lock` (deps) | Debian; PyPI (lockfile-pinned) |
| `services/mcp-memory` | `apt-get` (runtime) | `libpcre2-8-0=10.42-1+deb12u2` | `uv sync --frozen` from `uv.lock` (deps) | Debian; PyPI (lockfile-pinned) |
| `services/mcp-operator` | `apt-get` (runtime) | `libpcre2-8-0=10.42-1+deb12u2` | `uv sync --frozen` from `uv.lock` (deps) | Debian; PyPI (lockfile-pinned) |
| `services/memory` | `apt-get` (runtime) | `libpcre2-8-0=10.42-1+deb12u2` | `uv sync --frozen` from `uv.lock` (deps) | Debian; PyPI (lockfile-pinned) |
| `services/proxy` | `apt-get` (runtime) | none — upgrade + `ca-certificates`, `wget` | `go mod download` (build; `go.sum`-verified) | Debian `trixie`, `trixie-updates`, `trixie-security`; Go module proxy |
| `services/relay` | `apt-get` (runtime) | none — upgrade + `ca-certificates`, `wget` | `go mod download` (build; `go.sum`-verified) | Debian `trixie`, `trixie-updates`, `trixie-security`; Go module proxy |
| `services/worker` | `apt-get` (runtime) | `libpcre2-8-0=10.42-1+deb12u2` | `uv sync --frozen` from `uv.lock` (deps) | Debian; PyPI (lockfile-pinned) |

All thirteen Dockerfiles run an OS package manager. `services/console` runs `apt-get` only to
upgrade what the base already carries — it names no package to install — and separately enables
`corepack`, installs `pnpm@9.15.9`, runs a frozen install from `pnpm-lock.yaml`, and deletes npm,
npx and corepack from the runtime stage. Its extra drift surface is the npm registry.

**Debian — twelve images: `postgres` plus eleven `apt-get` services, ten of which publish.** All
eleven services run `apt-get update && apt-get upgrade -y --no-install-recommends` in the runtime
stage. Seven of them then install one exact pin, `libpcre2-8-0=10.42-1+deb12u2`:

- upgrade **and** the exact pin: `api`, `context`, `embedder`, `mcp-memory`, `mcp-operator`,
  `memory`, `worker`
- upgrade only, no named package: `console`
- upgrade and install unpinned `ca-certificates` and `wget`: `auth`, `proxy`, `relay` (the explicit
  packages preserve system CA trust and the existing `wget` healthcheck/CI probes; these three use
  `trixie-slim`, while the other Debian images remain on `bookworm-slim`). Their runtime layers also
  clear setuid/setgid bits from the Debian base userland (`find / -xdev -perm /6000`), which the
  static Go binaries and `wget` probe do not need.

`services/mcp-operator` is the one that carries the pin without being published
(`docker-publish.yml` records why), so no job in `docker-publish.yml` scans it and the refresh
below does not cover it. The refresh matrix covers the ten published Debian service images above
(including `auth`, `proxy` and `relay`), and its `refresh-postgres` job covers `postgres`; the
refresh remains cache/evidence-only and does not publish, so a green scheduled refresh is not an
attestation of the image on GHCR.

Local verification for the three 2026-12-19 `trixie-slim` images on both `linux/amd64` and
`linux/arm64`: cold `podman build --no-cache`; Trivy v0.72.0 (DB updated 2026-12-18) with
`--severity CRITICAL,HIGH --ignore-unfixed --exit-code 1` reported 0 findings on each exact exported
archive (Debian 13.8, 88 packages); container smoke on both architectures confirmed nonroot
`10001(ibex)`, `/health` and `/ready` HTTP 200 for auth/proxy/relay against temporary Postgres,
Redis and ClickHouse, relay default-off exit 0, and the relay image `HEALTHCHECK` healthy. This is
local evidence, not a protected CI arm64 gate: `docker-publish.yml`'s blocking `scan-image-*` jobs
still scan only the amd64 archive.

The upgrade is how security revisions enter the published images: for the upgrade-only stages it
installs nothing new, and all stages add no repository and resolve against the mutable
`bookworm-security` index (or `trixie-security` for `auth`, `proxy` and `relay`) — which is why the
cache invalidation described above exists. An attempt on 2026-12-09 to replace it with exact pins
for the two affected packages was withdrawn: the pin layer sat *before* the upgrade, so it was
shadowed by it and could only ever be redundant or, once Debian supersedes those point releases, a
build breaker in every file that carried it.

`infra/compose/v1-single-node/postgres` is the exception among the Debian images: it runs no
upgrade and pins only `pgbackrest`. As of 2026-12-09 it still ships `libc6 2.36-9+deb12u14` and
`util-linux 2.38.1-5+deb12u3` from `pgvector/pgvector:0.8.6-pg16`, i.e. both advisories above.
No job in `docker-publish.yml` scans it (postgres is not published there); the refresh workflow's
`refresh-postgres` job builds it fresh for both architectures and scans both archives with the
same policy, writes no cache scope, and does not publish.

`libpcre2-8-0=10.42-1+deb12u2` resolves only while the index still publishes that version.
Bookworm carries it today (verified 2026-11-17), and Bookworm still carries it on 2026-12-09.
Because the upgrade runs first, a superseded pin fails the build with
`Version '10.42-1+deb12u2' for 'libpcre2-8-0' was not found` rather than silently drifting, so
the pin has to move whenever the archive does.

`infra/compose/v1-single-node/postgres` is one of the twelve Debian images and the only one that resolves against a **second**
index. It pins `pgbackrest=2.60.0-1.pgdg12+1`, a PGDG build that does not exist in Debian. The upstream `postgres`
image writes `/etc/apt/sources.list.d/pgdg.list`
(`deb … http://apt.postgresql.org/pub/repos/apt bookworm-pgdg main 16`), so this image's `apt-get update` reads
Debian's `debian.sources` and the PGDG index together; the Dockerfile adds no source of its own. Both are visible in the
upstream `pgvector/pgvector:0.8.6-pg16` image this Dockerfile starts from. `bookworm-pgdg` carries both
`2.60.1-1.pgdg12+1` and `2.60.0-1.pgdg12+1` today (verified 2026-11-17), so the pin resolves but is one revision behind
the newest PGDG build: a base refresh moves the base image, not pgBackRest.

**Alpine — one image: `migrations`.** It runs a bare `apk upgrade --no-cache` with no named package
list, so each build takes whatever the `v3.24` index
(`dl-cdn.alpinelinux.org/alpine/v3.24/{main,community}`) carries at that moment;
`infra/migrations` remains on `alpine:3.24.1`.

`auth`, `proxy` and `relay` left Alpine on 2026-12-19 because no official published multi-arch
Alpine source fixed BusyBox on both architectures. The registered `alpine:latest`, `3.25`, `3.25.1`
and `3` tags all resolved to OCI index `sha256:deacde40…` (built 2026-12-16), whose amd64 and arm64
manifests both contained BusyBox `1.38.0-r9`; `pkgs.alpinelinux.org/package/v3.25/main/aarch64/busybox`
and the fresh `v3.25` aarch64 APKINDEX carried only `1.38.0-r9` (x86_64 carried `1.38.0-r13`), and
`busybox-1.38.0-r12.apk`/`busybox-1.38.0-r13.apk` returned HTTP 404 for aarch64. The v3.25 secdb
fixed CVE-2026-124747 in `1.38.0-r12` and CVE-2026-38755 in `1.38.0-r13` (full floor `r13`), so
arm64 r9 was below the floor; v3.24's `1.37.0-r35`/`r33` floors do not apply to v3.25. `auth`,
`proxy` and `relay` now pin `debian:trixie-slim` (multi-arch OCI index `sha256:8aa5a7bf5a19…`,
built 2026-11-23), install `ca-certificates` and `wget` explicitly, and run the build-time upgrade.

## Refresh procedure

1. **Resolve the registry index digest — never `RepoDigests[0]`.** `podman image inspect --format
   '{{index .RepoDigests 0}}' <image>:<tag>` can return a *platform* manifest digest. On this machine Podman 5.7 lists
   the `linux/amd64` manifest of `alpine:3.24` at `RepoDigests[0]` and the index at `RepoDigests[1]`, so following that
   instruction would replace a multi-architecture pin with an amd64-only one, silently and greenly. Ask the registry
   instead, and refuse anything that is not an index:

   ```bash
   # shellcheck shell=bash
   ref='docker.io/library/alpine:3.24.2'

   digest=$(docker buildx imagetools inspect "$ref" --format '{{.Manifest.Digest}}')
   media_type=$(docker buildx imagetools inspect "$ref" --format '{{.Manifest.MediaType}}')

   case "$media_type" in
     application/vnd.oci.image.index.v1+json | application/vnd.docker.distribution.manifest.list.v2+json) ;;
     *)
       printf 'refusing %s: %s is not a multi-architecture index\n' "$ref" "$media_type" >&2
       exit 1
       ;;
   esac

   printf '%s@%s  (%s)\n' "$ref" "$digest" "$media_type"
   ```

   Only two media types are acceptable for a pin: `application/vnd.oci.image.index.v1+json` (an OCI image index) and
   `application/vnd.docker.distribution.manifest.list.v2+json` (a Docker manifest list).
   `application/vnd.oci.image.manifest.v1+json` and `application/vnd.docker.distribution.manifest.v2+json` are a single
   platform's manifest; do not pin them.

   Confirm the index before editing any Dockerfile — an index prints a `Manifests:` block with one `Name:` per platform,
   a platform manifest prints no such block:

   ```bash
   docker buildx imagetools inspect "docker.io/library/alpine@${digest}"
   ```

   Worked example, run 2026-11-17: the snippet returns
   `sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6` with
   `application/vnd.oci.image.index.v1+json` for `docker.io/library/alpine:3.24.2` — the digest `relay` pinned from
   2026-11-17 to 2026-12-19, while `auth` and `proxy` pinned the `alpine:3.24.4` digest `sha256:f59abe65…` from
   2026-11-21 to 2026-12-19 — and inspecting that digest lists 16 platform manifests. The same local storage's `alpine:3.24`
   shows the trap: `RepoDigests[0]` is `sha256:0f49f331…`, whose media type is
   `application/vnd.oci.image.manifest.v1+json` (one platform, `linux/amd64`), while the index `sha256:f59abe65…` sits
   at `RepoDigests[1]`. Take the readable tag from the index's `org.opencontainers.image.version` annotation, which
   `docker buildx imagetools inspect <repo>@<digest>` prints with the platform list.
2. Replace the digest in **every** file that uses it — a partial refresh is how the `alpine` divergence above happened.
   In the 11 service Dockerfiles, replace the adjacent tag with the new digest's recorded tag in the same edit so a
   `FROM` never carries an old tag on a new digest; the 3 `infra/` `FROM` lines remain digest-only.
3. Build the affected images and run the blocking scan. The selection is the one `docker-publish.yml` enforces on every
   blocking pass — `--severity CRITICAL,HIGH --ignore-unfixed --exit-code 1` — with the locally built tag in place of
   the workflow's `--input /tmp/<service>.tar` OCI archive. Where a job writes SARIF it does so in a second pass with
   `--exit-code 0`, so the report still uploads and the job still fails on the blocking pass. Without `--exit-code 1`
   Trivy prints findings and exits 0, so this step cannot fail:

   ```bash
   docker build --no-cache-filter runtime -t ibex-api:local -f services/api/Dockerfile .
   trivy image --severity CRITICAL,HIGH --ignore-unfixed --exit-code 1 ibex-api:local
   ```

   `--no-cache-filter runtime` is what makes this a measurement of the archive rather than of the
   cached upgrade layer (see "Scheduled cache refresh"). It selects a stage by name, so it applies
   only to Dockerfiles whose final stage is named `runtime` — the Python/Node Debian service images
   and `auth`, `proxy`, `relay`. `infra/migrations` ends with a bare `FROM alpine@…` and has no
   named final stage, so the filter matches nothing there and the build can reuse the cached
   `apk upgrade` layer; use `--no-cache` for it, or name the stage first. Drop the flag only when
   the question is "what does a normal build produce".

   `--ignore-unfixed` stays on both sides: a finding with no fixed version is not something this step can act on.
4. Update the tables here in the same change, including the pin date, and the package-inventory row if a pin moved.
5. If the refresh changes a CVE disposition, update the exemption record it belongs to.

## Regenerating

```bash
# Every FROM, with the stage alias (33 lines today)
grep -rn '^\s*FROM ' --include='Dockerfile*' .

# The package-manager table: one line per Dockerfile. The second column is this output;
# every other column is read from the Dockerfile by hand plus the pins below.
# Every file prints at least one manager today; services/console prints apt-get only.
find . -name 'Dockerfile*' -not -path './node_modules/*' -print0 |
  sort -z |
  while IFS= read -r -d '' f; do
    printf '%-52s ' "$f"
    grep -o -E 'apt-get (update|install|upgrade)|apk (add|upgrade)|corepack prepare|pnpm install|go mod download|uv (sync|pip install)' "$f" |
      sort -u | tr '\n' ' '
    printf '\n'
  done

# The pinned versions, and which instruction carries them
grep -rn -E -A2 'apt-get install|apk upgrade' --include='Dockerfile*' .

# The registry index digest and its media type (see Refresh procedure)
docker buildx imagetools inspect <ref> --format '{{.Manifest.Digest}} {{.Manifest.MediaType}}'

# What a digest actually is: an index prints a Manifests: block, a platform manifest does not
docker buildx imagetools inspect <repo>@sha256:<digest>

# When it entered a given file
git log -1 --format=%ad --date=short origin/main -S'sha256:<digest>' -- <path>
```

## Reproducibility status

The builder configuration below was executed in a local two-build proof recorded in [`engineering/evidence/reproducible-builds/proof-2026-12-31.json`](../evidence/reproducible-builds/proof-2026-12-31.json): two cold Podman/Buildah builds of `auth` and `embedder` each produced the same image config ID and identical rootfs diffIDs (five layers for `auth`, eight for `embedder`). This is the measured two-service result; an OCI image manifest-digest comparison or an executed Buildx/BuildKit proof is not claimed from it.

The output is stable because:

- `.github/actions/source-date-epoch` resolves `SOURCE_DATE_EPOCH` from the checked-out commit timestamp and exports it to every image build job in `docker-publish.yml` and `image-security-refresh.yml` (including `refresh-postgres`).
- Both workflows pin `docker/setup-buildx-action` (v4.4.1 action; installs Buildx `v0.35.0`) and the BuildKit image `moby/buildkit:buildx-stable-1@sha256:806a47f64ca083ba5729962932a9a5221cce2caf09948e20e671161835091f0c`; the build exports set `rewrite-timestamp=true` (the `docker` artifacts and `image` push/registry outputs), and inline attestations are disabled (`provenance: false`, `sbom: false`). The workflow's separate `attest-provenance` job and Syft SBOM job are unchanged.
- Every service Dockerfile removes the wall-clock apt/dpkg logs, the apt EIPP log (`/var/log/apt/eipp.log.xz`) and the `ldconfig` aux-cache from its runtime apt layer. A pre-fix pair of cold `embedder` builds differed only in the apt EIPP log (compressed apt EIPP log whose `APT-ID` values differ per apt run, e.g. `65581` vs `65590`), and the cleanup now removes it; the apt package versions themselves come from the pinned base digest and the build-time upgrade described above.
- `infra/scripts/check-image-build-reproducibility.sh` guards the Dockerfile cleanup, builder pins, timestamp/provenance settings, refresh matrix and `refresh-postgres` job; `infra/scripts/verify-image-reproducibility.sh` performs the two-build comparison locally.

Executed proof: 2026-12-31, built from the working tree committed as `b0edd6c04b6b205174a2ba550f80a086e9aac2e6` (tree `4b1e2053bee4f18d8d5c0cb2ca24c0ff7c838449`; `services/auth/Dockerfile` sha256 `c8ea9d1a4988c7df2cdb154931f438854ad31e2f46ba58698fe7bb1fbcd0ef26`, `services/embedder/Dockerfile` sha256 `b363e7d18cb3ec50f661f99af09a2e64a198626f84f86fa71c995098e0ec62d7`) with generated proto stubs for `auth`, `SOURCE_DATE_EPOCH=1798725416` from the same HEAD commit (`2026-12-31T13:56:56Z`), Podman 5.7.0 / Buildah 1.42.1 on `linux/amd64`, two cold `--no-cache --source-date-epoch=1798725416 --rewrite-timestamp` builds per service (both builds used podman `--network host` for fetch transport through a wrapper, changing only fetch transport). Both `auth` builds produced image config ID `7b16e590e6c3e4759b4f80d78351048546ec29a9af754df65292a618536878f3` and identical five-layer rootfs diffIDs (build A 607 s, build B 1393 s); both `embedder` builds produced image config ID `8f1898569c252f44b61588ec692cd9b407374e7ee0f95daf9e4fa3ba29e63352` and identical eight-layer rootfs diffIDs (build A 1627 s, build B 1862 s). Exact layers, the pre-fix `eipp.log.xz` finding, and input identity are recorded in [`engineering/evidence/reproducible-builds/proof-2026-12-31.json`](../evidence/reproducible-builds/proof-2026-12-31.json).

Scope and limits. The proof is a same-archive-snapshot result: build-time `apt-get upgrade` still resolves against the mutable Debian archive, so a rebuild after a Debian point release can produce a different digest; removing or pinning that upgrade remains an owner decision and is not changed here. The executed local proof covers one Debian runtime service (`auth`, trixie) and one Python/uv service (`embedder`, bookworm); the other Python services and the Node `console` class were not locally executed, so their reproducibility is not claimed beyond the shared guarded Dockerfile cleanup and builder configuration. The local proof uses Podman/Buildah on `linux/amd64`; CI uses the pinned Buildx and BuildKit image, and no OCI manifest-digest/Buildx execution proof and no arm64 or hosted/HA claim is made.
