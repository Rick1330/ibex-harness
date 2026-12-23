# C2b/B2 integrated journey

- outcome: **pass**
- failing step: `None`
- started: 2026-12-08T03:33:35Z
- finished: 2026-12-08T03:39:20Z
- source commit: `8acb84d5f8708ed5590766ac9b16393291d4df73` (dirty: False)
- compose digest: `8922f9744fefd1b0fea48b0f2903767d9ec2501563737e23ed2152e71e8ded77`
- .env digest: `3af0e72990b73ad16b61cb37424fafdaac8e62eac7c722463d68e2fd00123850`
- edge port: 8443
- journey project: `ibex-b2-journey-h1` (default `ibex-b2-journey`, explicit override: True)
- existing Postgres volume reuse: explicitly allowed
- images: reused (12 build services)
- bootstrap bind: `/home/rick/.local/state/ibex/journey-bootstrap/ibex-b2-journey-h1` (private to this project)
- bootstrap PAT present in private dir: True
- posture: staging, LLM `mock` (source: proxy)
- application-plane reserve: 2048 MiB
- reserve reconciliation: the plan reserved 3072 MiB; applied 2048 MiB; measured application plane 1404190720 bytes with 743292928 bytes headroom at the applied value
- reserve note: The plan reserved 3 GiB. The measured application plane on this host class is ~1.2-1.4 GiB, so the 2 GiB default is a measured floor with headroom above that plane, not the plan's original 3 GiB. The reference 16 GB host keeps several GiB free above it.
- project pre-existing: False; started by this run: True

## Scope

With IBEX_LLM_MODE=mock, this run proves transport and pipeline plumbing, not model quality or production readiness. The mock provider returns a fixed body.

Establishes:
- edge TLS termination and path routing
- PAT authentication and tenant scoping on the exercised routes
- memory write and search plumbing, including embedding retrieval and the semantic paraphrase
- chat transport through the proxy with context assembly, response headers and durable evidence attribution
- console BFF session login and operator memory read
- the exercised negative paths (401, 403 cross-org agent, 404, skip-memory)
- cross-tenant isolation against a real second organization provisioned through the product's bootstrap: the owner reads its own row 200 while the other tenant reads it 404

Does not establish:
- LLM model quality or answer quality: the mock provider returns a fixed body
- production readiness, capacity, latency SLOs or HA/failover behaviour
- real-provider cost, rate limits or vendor behaviour

## Memory timeline

| chunk | MemAvailable (kB) | services RSS (bytes) |
|---|---|---|
| A | 10866884 | objectstore=138317824, postgres=28139520, redis=7720960 |
| B | 3742248 | objectstore=135831552, postgres=29417472, redis=9019392, tei=8594141184 |
| C | 3594568 | auth=85131264, embedder=97677312, objectstore=141205504, postgres=30720000, redis=8491008, tei=8597639168 |
| D | 3511624 | auth=86958080, embedder=90927104, memory=201084928, objectstore=129904640, postgres=31322112, redis=9072640, tei=8597622784 |
| E | 2875096 | api=125407232, auth=87261184, context=83120128, edge=53604352, embedder=83959808, memory=189030400, objectstore=123322368, postgres=46956544, redis=11096064, tei=8603176960, worker=382074880 |
| F | 2790324 | api=119189504, auth=87375872, console=87273472, context=83189760, edge=54038528, embedder=83431424, memory=188289024, objectstore=128991232, postgres=53436416, proxy=126181376, redis=12439552, tei=8428797952, worker=380354560 |

- TEI peak: 8869998592 bytes (cap 9332326400), embed status 200, reserve held: True

## Legs

| leg | observed |
|---|---|
| write status | 201 |
| write memory_id | `9e1a7aac-5a17-4494-8097-c3f407918ae4` |
| write org/agent | `2a236a01-5880-48d2-b055-584624ca502e` / `7e8f56ea-a418-4e6b-a2a7-1157d181f238` |
| write content_tokens | 14 |
| write is_duplicate | False |
| write no-token | 401 |
| search paraphrase | status=200 id=9e1a7aac-5a17-4494-8097-c3f407918ae4 match=True rank=1 similarity=0.7838092083874112 |
| search exact content | status=200 id=9e1a7aac-5a17-4494-8097-c3f407918ae4 rank=1 similarity=0.9283397155010548 |
| search org-mismatch | 403 (ORG_MISMATCH) |
| search own-org control | 200 found=True |
| chat status | 200 |
| chat request_id | `45305fb3-e6e2-4d04-9906-efd3c85bff68` |
| chat echo matches | True |
| chat fallback / memories / tokens | false / 6 / 351 |
| chat attempts | 1 |
| evidence found | True |
| evidence run_id / final_rank | `dfc21f2c-2c56-4aa8-8f15-fe5cde0b450c` / 1 |
| evidence exclusion / similarity | included / 0.9283397197723389 |
| chat skip-memory | 200 context_headers=False candidates=0 evidence_run=True |
| console login | 200 |
| console detail | 200 id=True agent=True tombstoned=False |
| console no-cookie | 401 |
| second org (own read) | login 200 own detail 200 id=True agent=True org=6e88224f-964a-430c-b67f-9f863102ed19 |
| second org (cross-tenant) | org A reads org B 404 body_has_b_identifier=False |
| second org (controls) | org A login 200 own 200 / org B re-read 200 |
| chat negatives | unauthenticated 401 / cross-org agent 403 AGENT_NOT_AUTHORIZED / own agent 200 |

## Provenance

- org_id / agent_id: `2a236a01-5880-48d2-b055-584624ca502e` / `7e8f56ea-a418-4e6b-a2a7-1157d181f238`
- organizations in profile: 2
- marker digest (content not stored): `5f3fdf1a114be347f79c0b640250be4636c9e96d6fdacd9eea0a5ef22b6f4dbd`

Images actually running (reference, image ID, container image ID):

| service | reference | image id | container image id | matches | image created |
|---|---|---|---|---|---|
| api | `docker.io/library/ibex-b2-journey-h1-api:latest` | `3b06dbe531b55a1e9f6267424429e2ce77de4f61deb6b99ad4ae24b355675c6d` | `3b06dbe531b55a1e9f6267424429e2ce77de4f61deb6b99ad4ae24b355675c6d` | True | 2026-12-07 19:42:38.095411688 +0000 UTC |
| auth | `docker.io/library/ibex-v1-auth:local` | `1234dba3e598de90539fb8cc37817c7553326a85853aac2f4b0e13d0c05eb7b7` | `1234dba3e598de90539fb8cc37817c7553326a85853aac2f4b0e13d0c05eb7b7` | True | 2026-12-07 19:40:14.541181531 +0000 UTC |
| console | `docker.io/library/ibex-b2-journey-h1-console:latest` | `1231ad3f1356e41e5e404259c1a064de761a8cf961873736ef28f1f18663767c` | `1231ad3f1356e41e5e404259c1a064de761a8cf961873736ef28f1f18663767c` | True | 2026-12-07 19:43:14.475339591 +0000 UTC |
| context | `docker.io/library/ibex-b2-journey-h1-context:latest` | `5b782ce980d7f1312ed1e1bab0ca01c531b3ce53fb546c996ee0eede528f510c` | `5b782ce980d7f1312ed1e1bab0ca01c531b3ce53fb546c996ee0eede528f510c` | True | 2026-12-07 19:47:42.674405619 +0000 UTC |
| edge | `docker.io/library/caddy@sha256:0bbb055bda6793c999bde78b1b5ce3e89f829fb031af2cf50056ea1246559fee` | `5813f7eb9b94fac4970f9f576695fe1ed1d53d41586fd3eaa350caf7c4627d9c` | `5813f7eb9b94fac4970f9f576695fe1ed1d53d41586fd3eaa350caf7c4627d9c` | True | 2026-11-05 19:37:08.620385055 +0000 UTC |
| embedder | `docker.io/library/ibex-b2-journey-h1-embedder:latest` | `77b8295f3feaf0f50a9bdd628e6da429ae0ce4b80904f45e5cedad6c5432c512` | `77b8295f3feaf0f50a9bdd628e6da429ae0ce4b80904f45e5cedad6c5432c512` | True | 2026-12-07 19:41:24.365442066 +0000 UTC |
| memory | `docker.io/library/ibex-b2-journey-h1-memory:latest` | `ba10413756162341202061e5a31bde2028efa3207fb53ebf9678d9634c6521da` | `ba10413756162341202061e5a31bde2028efa3207fb53ebf9678d9634c6521da` | True | 2026-12-07 19:45:27.777151494 +0000 UTC |
| objectstore | `cgr.dev/chainguard/minio@sha256:bd014394a80898e68c149f2311fdf8d5a2c2f3bb2c33b9327ae6d02b4b065ae1` | `346be9cc3f4743f7e57bce36d4037f165ab44f7a0d14920739c8839189cd36d7` | `346be9cc3f4743f7e57bce36d4037f165ab44f7a0d14920739c8839189cd36d7` | True | 2026-09-24 02:26:45 +0000 UTC |
| postgres | `localhost/ibex-v1-postgres:local` | `9405d737b7807bf621c8cc709710be0e36ab5eaa9749258dfa5bbf85481d40fa` | `9405d737b7807bf621c8cc709710be0e36ab5eaa9749258dfa5bbf85481d40fa` | True | 2026-11-15 09:46:19.395037956 +0000 UTC |
| proxy | `docker.io/library/ibex-b2-journey-h1-proxy:latest` | `329f89461725c6ea74e5d834faa3605e8049f848c6adcb7163ebb2d6b5a4c5ee` | `329f89461725c6ea74e5d834faa3605e8049f848c6adcb7163ebb2d6b5a4c5ee` | True | 2026-12-07 19:40:35.383440279 +0000 UTC |
| redis | `docker.io/library/redis@sha256:fbdbaea47b9ae4ecc2082ecdb4e1cea81e32176ffb1dcf643d422ad07427e5d9` | `65750d044ac86b73a473c01a854d5f7f2b55a77b43f007d0e10a5db5dd1d926f` | `65750d044ac86b73a473c01a854d5f7f2b55a77b43f007d0e10a5db5dd1d926f` | True | 2025-01-06 16:14:31 +0000 UTC |
| tei | `ghcr.io/huggingface/text-embeddings-inference@sha256:2538ea1c9640d3763b15af668039d24172d063b42337b0c27796fc2be180c78d` | `8ce0330d3eae11511627a5b3eeef7001f76970ad3633d771147b57915c021dd7` | `8ce0330d3eae11511627a5b3eeef7001f76970ad3633d771147b57915c021dd7` | True | 2026-09-15 09:01:24.827533538 +0000 UTC |
| worker | `docker.io/library/ibex-b2-journey-h1-worker:latest` | `2aaa8208c8d27f56629eb36a6b21c924703506c825e7a7530e0e5ad92e17a651` | `2aaa8208c8d27f56629eb36a6b21c924703506c825e7a7530e0e5ad92e17a651` | True | 2026-12-07 19:47:17.512784792 +0000 UTC |

- image source binding: **unknown**
- source commit / dirty: `8acb84d5f8708ed5590766ac9b16393291d4df73` / False
- provenance note: The application images carry no revision label. A build performed by this run is bound to the tested commit and dirty state; a reused image is recorded as unknown rather than inheriting the harness SHA, which does not prove the image is fresh. The image table records each running image's build timestamp.

- embedding: TEI `BAAI/bge-m3` revision `5617a9f61b028005a4858fdac845db406aefb181`; embedder profile `gpu` model `BAAI/bge-m3` dim 1024

## Teardown

- performed: True
- preserved volumes: True
- down clean: True
- bootstrap bind: valid
