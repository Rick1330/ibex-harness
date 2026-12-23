# Third-party notices

This file records the third-party material that ships in IBEX Harness release artifacts, the
notice each component requires, and the components whose terms are not yet established.

It covers the artifacts described in `engineering/RELEASING.md`, not the development
environment. A package that is installed for a build and is absent from every published
artifact is out of scope, and is named below only where it is commonly mistaken for a shipped
dependency.

## 1. How this file is maintained

The inventory is derived from the lockfiles and from the published artifacts, not from the
package manifests alone. A manifest records intent; the artifact records what shipped.

- `pnpm-lock.yaml` — Node.
- `go.sum` and `go list -m -deps` — Go.
- `uv.lock` — Python.
- The published image and the deployed site output — the authority when the two disagree.

Two rules apply to every entry.

1. **Claims are evidence-backed.** A component is listed as present only when it was found in a
   published artifact. `unverified` is the label when the record does not exist; it is not a
   synonym for "probably fine".
2. **A repository license is not evidence for a data file.** A blob that carries no terms of
   its own is unresolved even when the code that reads it is permissively licensed.

## 2. Apache-2.0 components that require NOTICE propagation

Apache-2.0 §4(d) requires that a NOTICE file accompanying the work is reproduced in
distributed copies. The following modules are linked into the Go binaries, carry a NOTICE
file, and currently reach an image without it. Their NOTICE text must travel with the binary.

| Module | NOTICE holder | Binary |
|---|---|---|
| `github.com/prometheus/client_golang` | The Prometheus Authors | proxy, relay |
| `github.com/prometheus/client_model` | The Prometheus Authors | proxy, relay |
| `github.com/prometheus/common` | The Prometheus Authors | proxy, relay |
| `github.com/prometheus/procfs` | The Prometheus Authors | proxy, relay |
| `google.golang.org/grpc` | gRPC authors | proxy, relay |
| `gopkg.in/yaml.v3` | Canonical Ltd. | proxy, relay |
| `github.com/pquerna/otp` | The otp authors | auth |

The generated section is produced by `infra/scripts/generate-third-party-notices.sh` and is
appended below. Until that command has run against a candidate release, this section is
**incomplete** and the release is blocked.

## 3. Weak-copyleft components

### 3.1 Eclipse ELK — `elkjs` 0.9.3 — EPL-2.0

`elkjs` is a client-side layout engine used by Mermaid. Version 0.9.3 is compiled into the
deployed site bundle (`_nuxt/B97CrdGr.js`) and is fetched only when a diagram selects the ELK
layout. Versions 0.10.2 and 0.11.1 are installed for other tooling and do not reach a
published artifact.

EPL-2.0 §3.1(a) requires that the Program also be made available as Source Code, accompanied
by a statement that the Source Code is available under this Agreement and how to obtain it.
§3.2(b) requires that a copy of the Agreement accompany each copy of the Program.

Required on the deployed site:

- a copy of the EPL-2.0 text at `/licenses/epl-2.0.txt`;
- a statement naming Eclipse ELK, the version, the license, and the source location
  (`https://github.com/eclipse/elk` and the `elkjs` repository at the matching version);
- the same statement in this file.

Status: **not yet satisfied.** The bundle currently carries no EPL-2.0 text and no
source-availability statement.

### 3.2 libvips — not shipped

`sharp` and `@img/sharp-libvips-*` are LGPL-3.0-or-later and are used at build time to render
Open Graph images. They are present in the local SSR build output and in **no** published
artifact: the site deployment uploads `site/.output/public`, and the console image installs
only the console workspace.

If `site/.output/server` is ever published, §4 of the LGPL applies in full and none of its
conditions is currently met.

Status: **not triggered.** Re-verify before any change to the site deployment target.

## 4. Permissive components with attribution requirements

### 4.1 Fonts — SIL OFL-1.1

| Font | Copyright | Ships in |
|---|---|---|
| Geist Bold, Geist Regular | Copyright 2024 The Geist Project Authors | site `fonts/` |
| Inter 400, Inter 700 (latin subset) | Copyright 2016 The Inter Project Authors | site `_og-static-fonts/` |

The font name tables carry the copyright line and an OFL URL. OFL-1.1 requires the license
text to accompany the font files; no OFL text file is currently shipped. Add
`/licenses/ofl-1.1.txt` and name both families.

### 4.2 Tailwind CSS

The generated stylesheet carries a `MIT License` banner comment. That banner is a notice, not
the license text. The repository `LICENSE` is Apache-2.0, so it no longer supplies the MIT text for the
retained portions; that text is `engineering/licenses/mit.txt`. Tailwind's own copyright line
is not covered by either and belongs in the generated section.

### 4.3 `vaul-vue` 0.4.1

Ships to the browser (`site/.output/public/_nuxt/C4zlVU8P.js`) as a hard runtime dependency of
`@nuxt/ui` 4.12.0's drawer component, on every page that renders a drawer. The full module is
in the bundle, not a fragment of it, and the bundle carries no license text.

The published tarball is five files — `dist/index.js`, `dist/index.umd.cjs`, `dist/index.d.ts`,
`package.json`, `README.md` — and contains **no `LICENSE`**, and `package.json` declares **no
`license` field**. The omission is a packaging bug, not a licensing choice: the package lives in
a workspace subdirectory upstream, and npm only auto-includes a licence file from the package
directory, where none exists. No later version fixes it; 0.4.1 is the latest.

The repository at the commit the 0.4.1 tarball was built from (`1b1f6df`) carries a standard MIT
licence naming **Copyright (c) 2025 unovue**.

`vaul-vue` is a port of `vaul`, MIT, **Copyright (c) 2023 Emil Kowalski**. The port's README
credits the original in prose and links to it, but neither the tarball nor the repository
reproduces Kowalski's copyright line. MIT requires the copyright notice and the permission
notice to travel with copies and substantial portions, so both lines are reproduced here.

Required notice text:

```text
vaul-vue — MIT — Copyright (c) 2025 unovue
Portions derived from vaul — MIT — Copyright (c) 2023 Emil Kowalski
```

A recipient of the deployed site cannot determine any of this from the artifact, which is why
it is written down here.

### 4.4 `khroma` 2.1.0

Ships in the client bundle on the Mermaid path. MIT, Copyright (c) 2019-present Fabio
Spampinato and Andrew Maney. The license text is present in the installed package; reproduce
the copyright line here.

## 5. Components with an informal or absent terms record

### 5.1 OpenAI BPE data blobs embedded in the proxy binary

The proxy binary embeds four byte-pair-encoding tables, all byte-identical to the encodings
published by OpenAI:

| Encoding | Bytes | `sha256` prefix | Origin |
|---|---:|---|---|
| `o200k_base` | 3,613,922 | `446a9538` | repository asset, `//go:embed` |
| `cl100k_base` | 1,681,126 | `223921b7` | `tiktoken-go-loader` |
| `p50k_base` | 836,186 | `94b5ca7d` | `tiktoken-go-loader` |
| `r50k_base` | 835,554 | `306cd27f` | `tiktoken-go-loader` |

Total 6,966,788 bytes, shipped inside an air-gapped installable binary.

`openai/tiktoken` is MIT, and its `expected_hash` values confirm these are the upstream bytes.
That establishes the origin. The terms of the data rest on a maintainer statement rather than
a licence clause, and both halves of that sentence need recording.

**The statement.** In `openai/tiktoken` issue #92 ("License for tokenizer models are unclear",
opened 2023-04-02), collaborator `hauntsaninja` — the same person named in the repository's
copyright line — replied on 2023-04-05: *"The license in this repo applies to the encoding
files as well. Thanks!"* The issue was closed as completed the same day. A follow-up request in
the same thread on 2023-04-12 asked for that to be stated in the `LICENSE` file rather than a
GitHub issue; it was never answered, and the `LICENSE` is still unmodified MIT over "the
Software" with no scope definition.

**The caveat.** The repository contains no `NOTICE`, no data-licence file, and no
`LICENSES/` directory. The position exists only as an issue comment. It is not a signature, it
does not enumerate the encodings it covers, and it says nothing about sublicensing or
attribution. Whether a maintainer comment binds OpenAI as licensor is a legal question this
repository cannot answer.

**What is shipped.** The bytes are byte-identical to what `tiktoken` pins by hash, and the
proxy binary carries all four. `engineering/spdx-license-map.toml` records them as MIT with
OpenAI as the holder, which is the position above expressed as a licence claim.

Legal sign-off on this entry is recommended before the first Apache-2.0 release. If that
sign-off is refused, the alternatives are to stop embedding the three loader blobs (the
package already supports an operator-supplied asset directory) or to replace the encoding
entirely, which changes token counts and needs its own parity evidence.

### 5.2 Generated inventory

The mechanical inventory in §9 is produced by `infra/scripts/generate-third-party-notices.sh`.
The script runs in `--check` mode in CI and fails when the committed block differs from the
tree, so the inventory cannot silently drift from the dependencies. Run it with `--write`
after any dependency change.

§9 records identity and license, not license text. The texts themselves are bundled from the
base images and the installed packages; see §7 for which artifact carries which file.

## 6. Base images and operating-system packages

The images build on `debian:trixie-slim` (auth, proxy, relay), `alpine:3.24.x` (migrations),
`python:3.12.16-slim-bookworm` / `python:3.13.18-slim-bookworm` / `node:22.23.4-bookworm-slim` (the
remaining service images), and `pgvector/pgvector:0.8.6-pg16` (the v1 PostgreSQL image). Debian-based
images already carry `/usr/share/common-licenses/*` and `/usr/share/doc/*/copyright`. Alpine images
carry SPDX identifiers in the apk database but no license texts.

Each Dockerfile must attach the license label and copy `LICENSE`, `NOTICE` and this file into
the image. OS package texts are supplied by the base image; do not duplicate them.

## 7. What each artifact must carry

| Artifact | `LICENSE` | `NOTICE` | this file | EPL-2.0 and OFL texts |
|---|---|---|---|---|
| GitHub source archive | yes | yes | yes | no (source only, no EPL code) |
| Contributor-retained MIT text | yes | — | — | — |
| `auth`, `proxy`, `relay` images | yes | yes | yes | no |
| Python service images | yes | yes | yes | no |
| `console` image | yes | yes | yes | no |
| Deployed site (`site/.output/public`) | yes | yes | yes | **yes** |

## 8. Unresolved list

| Item | State | Why |
|---|---|---|
| Why `vaul-vue`'s tarball carries no licence | explained, not fixed | Upstream workspace packaging omits the file; the licence is reproduced in §4.3 instead of patching a dependency |
| Whether the BPE maintainer statement binds OpenAI | **legal, undecided** | §5.1 records the statement and its limits; sign-off recommended before release |
| Whether an SPDX SBOM reference discharges §4(d) | undecided | Legal question; the SBOMs carry identities, not NOTICE text |
| Full base-image package enumeration | `unverified` | Alpine exposes SPDX ids; Debian `copyright` files were not read in full |
| Whether `@comark/vue` code is in a client chunk | `unverified` | No identifying string in the deployed output; absence of a string is weak evidence |

## 9. Generated inventory

The block between the markers is generated. Do not edit it by hand: run
`infra/scripts/generate-third-party-notices.sh --write` instead. CI runs the same script
without `--write` and fails if the committed block differs.

<!-- BEGIN GENERATED -->

Generated from `go list -m all`. Do not edit by hand.

This block covers the material that ships **without its own licence text**: Go modules
carrying a `NOTICE` or `NOTICE.txt`, which Apache-2.0 section 4(d) requires to travel
with the binary. Node and Python texts ship inside their packages and are bundled by the
build.

| Module | Version | Notice file |
|---|---|---|
| `github.com/apache/thrift` | v0.16.0 | NOTICE |
| `github.com/aws/aws-sdk-go` | v1.49.6 | NOTICE.txt |
| `github.com/aws/aws-sdk-go-v2` | v1.16.16 | NOTICE.txt |
| `github.com/aws/smithy-go` | v1.13.3 | NOTICE |
| `github.com/docker/docker` | v28.3.3+incompatible | NOTICE |
| `github.com/go-openapi/jsonpointer` | v1.0.0 | NOTICE |
| `github.com/go-openapi/jsonreference` | v1.0.0 | NOTICE |
| `github.com/go-openapi/runtime` | v0.33.0 | NOTICE |
| `github.com/moby/patternmatcher` | v0.6.0 | NOTICE |
| `github.com/pquerna/otp` | v1.5.0 | NOTICE |
| `github.com/prometheus/client_golang` | v1.23.2 | NOTICE |
| `github.com/prometheus/client_model` | v0.6.2 | NOTICE |
| `github.com/prometheus/common` | v0.68.1 | NOTICE |
| `github.com/prometheus/procfs` | v0.16.1 | NOTICE |
| `go.yaml.in/yaml/v2` | v2.4.4 | NOTICE |
| `go.yaml.in/yaml/v3` | v3.0.5 | NOTICE |
| `google.golang.org/grpc` | v1.83.2 | NOTICE.txt |
| `gopkg.in/yaml.v3` | v3.0.1 | NOTICE |

Notice text for each module follows.

### github.com/apache/thrift v0.16.0

```text
Apache Thrift
Copyright (C) 2006 - 2019, The Apache Software Foundation

This product includes software developed at
The Apache Software Foundation (http://www.apache.org/).
```

### github.com/aws/aws-sdk-go v1.49.6

```text
AWS SDK for Go
Copyright 2015 Amazon.com, Inc. or its affiliates. All Rights Reserved.
Copyright 2014-2015 Stripe, Inc.
```

### github.com/aws/aws-sdk-go-v2 v1.16.16

```text
AWS SDK for Go
Copyright 2015 Amazon.com, Inc. or its affiliates. All Rights Reserved.
Copyright 2014-2015 Stripe, Inc.
```

### github.com/aws/smithy-go v1.13.3

```text
Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
```

### github.com/docker/docker v28.3.3+incompatible

```text
Docker
Copyright 2012-2017 Docker, Inc.

This product includes software developed at Docker, Inc. (https://www.docker.com).

This product contains software (https://github.com/creack/pty) developed
by Keith Rarick, licensed under the MIT License.

The following is courtesy of our legal counsel:


Use and transfer of Docker may be subject to certain restrictions by the
United States and other governments.
It is your responsibility to ensure that your use and/or transfer does not
violate applicable laws.

For more information, please see https://www.bis.doc.gov

See also https://www.apache.org/dev/crypto.html and/or seek legal counsel.
```

### github.com/go-openapi/jsonpointer v1.0.0

```text
Copyright 2015-2025 go-swagger maintainers

// SPDX-FileCopyrightText: Copyright 2015-2025 go-swagger maintainers
// SPDX-License-Identifier: Apache-2.0

This software library, github.com/go-openapi/jsonpointer, includes software developed
by the go-swagger and go-openapi maintainers ("go-swagger maintainers").

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this software except in compliance with the License.

You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0.

This software is copied from, derived from, and inspired by other original software products.
It ships with copies of other software which license terms are recalled below.

The original software was authored on 25-02-2013 by sigu-399 (https://github.com/sigu-399, sigu.399@gmail.com).

github.com/sigu-399/jsonpointer
===========================

// SPDX-FileCopyrightText: Copyright 2013 sigu-399 ( https://github.com/sigu-399 )
// SPDX-License-Identifier: Apache-2.0

Copyright 2013 sigu-399 ( https://github.com/sigu-399 )

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

### github.com/go-openapi/jsonreference v1.0.0

```text
Copyright 2015-2025 go-swagger maintainers

// SPDX-FileCopyrightText: Copyright 2015-2025 go-swagger maintainers
// SPDX-License-Identifier: Apache-2.0

This software library, github.com/go-openapi/jsonreference, includes software developed
by the go-swagger and go-openapi maintainers ("go-swagger maintainers").

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this software except in compliance with the License.

You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0.

This software is copied from, derived from, and inspired by other original software products.
It ships with copies of other software which license terms are recalled below.

The original software was authored on 25-02-2013 by sigu-399 (https://github.com/sigu-399, sigu.399@gmail.com).

github.com/sigh-399/jsonreference
===========================

// SPDX-FileCopyrightText: Copyright 2013 sigu-399 ( https://github.com/sigu-399 )
// SPDX-License-Identifier: Apache-2.0

Copyright 2013 sigu-399 ( https://github.com/sigu-399 )

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

### github.com/go-openapi/runtime v0.33.0

```text
Copyright 2015-2025 go-swagger maintainers

// SPDX-FileCopyrightText: Copyright 2015-2025 go-swagger maintainers
// SPDX-License-Identifier: Apache-2.0

This software library, github.com/go-openapi/jsonpointer, includes software developed
by the go-swagger and go-openapi maintainers ("go-swagger maintainers").

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this software except in compliance with the License.

You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0.

This software is copied from, derived from, and inspired by other original software products.
It ships with copies of other software which license terms are recalled below.

The original software was authored in 2014 by Naoya Inada <naoina@kuune.org>

https://github.com/naoina/denco
===========================

// SPDX-FileCopyrightText: Copyright (c) 2014 Naoya Inada <naoina@kuune.org>
// SPDX-License-Identifier: MIT

Copyright (c) 2014 Naoya Inada <naoina@kuune.org>

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

### github.com/moby/patternmatcher v0.6.0

```text
Docker
Copyright 2012-2017 Docker, Inc.

This product includes software developed at Docker, Inc. (https://www.docker.com).

The following is courtesy of our legal counsel:


Use and transfer of Docker may be subject to certain restrictions by the
United States and other governments.
It is your responsibility to ensure that your use and/or transfer does not
violate applicable laws.

For more information, please see https://www.bis.doc.gov

See also https://www.apache.org/dev/crypto.html and/or seek legal counsel.
```

### github.com/pquerna/otp v1.5.0

```text
otp
Copyright (c) 2014, Paul Querna

This product includes software developed by
Paul Querna (http://paul.querna.org/).
```

### github.com/prometheus/client_golang v1.23.2

```text
Prometheus instrumentation library for Go applications
Copyright 2012-2015 The Prometheus Authors

This product includes software developed at
SoundCloud Ltd. (http://soundcloud.com/).


The following components are included in this product:

perks - a fork of https://github.com/bmizerany/perks
https://github.com/beorn7/perks
Copyright 2013-2015 Blake Mizerany, Björn Rabenstein
See https://github.com/beorn7/perks/blob/master/README.md for license details.

Go support for Protocol Buffers - Google's data interchange format
http://github.com/golang/protobuf/
Copyright 2010 The Go Authors
See source code for license details.
```

### github.com/prometheus/client_model v0.6.2

```text
Data model artifacts for Prometheus.
Copyright 2012-2015 The Prometheus Authors

This product includes software developed at
SoundCloud Ltd. (http://soundcloud.com/).
```

### github.com/prometheus/common v0.68.1

```text
Common libraries shared by Prometheus Go components.
Copyright 2015 The Prometheus Authors

This product includes software developed at
SoundCloud Ltd. (http://soundcloud.com/).
```

### github.com/prometheus/procfs v0.16.1

```text
procfs provides functions to retrieve system, kernel and process
metrics from the pseudo-filesystem proc.

Copyright 2014-2015 The Prometheus Authors

This product includes software developed at
SoundCloud Ltd. (http://soundcloud.com/).
```

### go.yaml.in/yaml/v2 v2.4.4

```text
Copyright 2011-2016 Canonical Ltd.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

### go.yaml.in/yaml/v3 v3.0.5

```text
Copyright 2011-2016 Canonical Ltd.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

### google.golang.org/grpc v1.83.2

```text
Copyright 2014 gRPC authors.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

### gopkg.in/yaml.v3 v3.0.1

```text
Copyright 2011-2016 Canonical Ltd.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

<!-- END GENERATED -->
