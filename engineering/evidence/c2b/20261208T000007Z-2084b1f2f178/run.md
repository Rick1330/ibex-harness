# C2b/B2 integrated journey

- outcome: **pass**
- failing step: `None`
- started: 2026-12-08T00:00:07Z
- finished: 2026-12-08T00:05:59Z
- source commit: `2084b1f2f17867569c7f0a737d84f09aeaa40a1d` (dirty: False)
- compose digest: `38a7cc187d13369feb30cb6da56eeae220cf8a5df585724a226cd237597f43e9`
- .env digest: `3af0e72990b73ad16b61cb37424fafdaac8e62eac7c722463d68e2fd00123850`
- edge port: 8443
- journey project: `ibex-b2-journey-final` (default `ibex-b2-journey`, explicit override: True)
- images: built-missing (9 build services, 60s)
- profile PAT backup: taken=True digest=945ee39c4e5bfa0c3ce6811c5ea28511db8194e00c6b2902531cde54a36bcb5b
- profile PAT reconcile: changed=False restored=False removed=None unchanged=True digest=None
- posture: staging, LLM `mock` (source: proxy)
- application-plane reserve: 2048 MiB
- project pre-existing: False; started by this run: True

## Scope

With IBEX_LLM_MODE=mock, this run proves transport and pipeline plumbing, not model quality or production readiness. The mock provider returns a fixed body.

Establishes:
- edge TLS termination and path routing
- PAT authentication and tenant scoping on the exercised routes
- memory write and search plumbing, including embedding retrieval and the semantic paraphrase
- chat transport through the proxy with context assembly, response headers and durable evidence attribution
- console BFF session login and operator memory read
- the exercised negative paths (401, 403 ORG_MISMATCH, 404, skip-memory)

Does not establish:
- LLM model quality or answer quality: the mock provider returns a fixed body
- production readiness, capacity, latency SLOs or HA/failover behaviour
- real-provider cost, rate limits or vendor behaviour
- cross-tenant isolation against a genuinely foreign memory where only a random UUID was available; the run records that strength

## Memory timeline

| chunk | MemAvailable (kB) | services RSS (bytes) |
|---|---|---|
| A | 10832360 | objectstore=198897664, postgres=141516800, redis=18558976 |
| B | 3959748 | objectstore=150519808, postgres=72896512, redis=18362368, tei=8540168192 |
| C | 3771692 | auth=91533312, embedder=104288256, objectstore=150732800, postgres=76369920, redis=18362368, tei=8543141888 |
| D | 3639432 | auth=93302784, embedder=99086336, memory=198496256, objectstore=152408064, postgres=78229504, redis=18472960, tei=8542875648 |
| E | 3030936 | api=131588096, auth=93577216, context=88702976, edge=62091264, embedder=95563776, memory=197570560, objectstore=151293952, postgres=87429120, redis=18706432, tei=8222326784, worker=381497344 |
| F | 2890852 | api=129507328, auth=93904896, console=80850944, context=85938176, edge=62496768, embedder=94035968, memory=197574656, objectstore=151150592, postgres=92942336, proxy=119291904, redis=18255872, tei=8023351296, worker=381546496 |

- TEI peak: 8817344512 bytes (cap 9332326400), embed status 200, reserve held: True

## Legs

| leg | observed |
|---|---|
| write status | 201 |
| write memory_id | `fecd9226-3c9a-406e-8674-2bb7f66774a7` |
| write org/agent | `902cb34e-fc69-4add-bb68-4e5f3e4f77ee` / `3ca2d127-fcc3-42ca-8394-941e3bfdcfeb` |
| write content_tokens | 14 |
| write is_duplicate | False |
| write no-token | 401 |
| search paraphrase | status=200 id=fecd9226-3c9a-406e-8674-2bb7f66774a7 match=True rank=1 similarity=0.7635332801063838 |
| search exact content | status=200 id=fecd9226-3c9a-406e-8674-2bb7f66774a7 rank=1 similarity=1.0 |
| search org-mismatch | 403 (ORG_MISMATCH) |
| search own-org control | 200 found=True |
| chat status | 200 |
| chat request_id | `462dff16-6fc2-4fa1-854c-60e206123eed` |
| chat echo matches | True |
| chat fallback / memories / tokens | false / 1 / 80 |
| chat attempts | 1 |
| evidence found | True |
| evidence run_id / final_rank | `5ff60861-1e0e-4c7f-b843-b9e32a3f084f` / 1 |
| evidence exclusion / similarity | included / 1.0 |
| chat skip-memory | 200 context_headers=False candidates=0 evidence_run=True |
| console login | 200 |
| console detail | 200 id=True agent=True tombstoned=False |
| console no-cookie / random | 401 / 404 |
| cross-tenant strength | weak-random-uuid |
| console second org available | False |

## Provenance

- org_id / agent_id: `902cb34e-fc69-4add-bb68-4e5f3e4f77ee` / `3ca2d127-fcc3-42ca-8394-941e3bfdcfeb`
- organizations in profile: 1
- marker digest (content not stored): `ed433aa6f0dc81ea84d99cbc8e9e42b016ff8298c3481df0d61562192c6d7c53`
- images:
  - `docker.io/library/ibex-b2-journey-195513-api:latest`: `3b06dbe531b5` (sha256:91d37d16d8397c44589b61f51906beb21f7ca084d14389d8a27ffebc553005c9)
  - `docker.io/library/ibex-b2-journey-195513-console:latest`: `1231ad3f1356` (sha256:7e7e5b102b50953e4c74923c0576eef53b83c76944b760123022dce284e824a6)
  - `docker.io/library/ibex-b2-journey-195513-context:latest`: `5b782ce980d7` (sha256:f94d7f52d95c420d3e61606bd32e08d6f56979368ee9f9856630b17a9fc3e71e)
  - `docker.io/library/ibex-b2-journey-195513-embedder:latest`: `77b8295f3fea` (sha256:273055c3dd598593aaa931faad3f3b763cd8ab11ec594a6800baa50846833701)
  - `docker.io/library/ibex-b2-journey-195513-memory:latest`: `ba1041375616` (sha256:72c27fe74d485e3e2782aa9c380efc3233ae1bbf4c44cd583b204d2d51ad09af)
  - `docker.io/library/ibex-b2-journey-195513-migrate:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-195513-provision:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-195513-proxy:latest`: `329f89461725` (sha256:bb1b90c0b7f8f654c85a8c2b3a7e35e82c46e50d6862e90ae7ab29617d8001ac)
  - `docker.io/library/ibex-b2-journey-195513-worker:latest`: `2aaa8208c8d2` (sha256:f9646d87d5e3b2b6055703dc491957427629516cae529b1dd611ad252a113507)
  - `docker.io/library/ibex-b2-journey-api:latest`: `3b06dbe531b5` (sha256:91d37d16d8397c44589b61f51906beb21f7ca084d14389d8a27ffebc553005c9)
  - `docker.io/library/ibex-b2-journey-c2b-api:latest`: `3b06dbe531b5` (sha256:91d37d16d8397c44589b61f51906beb21f7ca084d14389d8a27ffebc553005c9)
  - `docker.io/library/ibex-b2-journey-c2b-console:latest`: `1231ad3f1356` (sha256:7e7e5b102b50953e4c74923c0576eef53b83c76944b760123022dce284e824a6)
  - `docker.io/library/ibex-b2-journey-c2b-context:latest`: `5b782ce980d7` (sha256:f94d7f52d95c420d3e61606bd32e08d6f56979368ee9f9856630b17a9fc3e71e)
  - `docker.io/library/ibex-b2-journey-c2b-embedder:latest`: `77b8295f3fea` (sha256:273055c3dd598593aaa931faad3f3b763cd8ab11ec594a6800baa50846833701)
  - `docker.io/library/ibex-b2-journey-c2b-memory:latest`: `ba1041375616` (sha256:72c27fe74d485e3e2782aa9c380efc3233ae1bbf4c44cd583b204d2d51ad09af)
  - `docker.io/library/ibex-b2-journey-c2b-migrate:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-c2b-provision:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-c2b-proxy:latest`: `329f89461725` (sha256:bb1b90c0b7f8f654c85a8c2b3a7e35e82c46e50d6862e90ae7ab29617d8001ac)
  - `docker.io/library/ibex-b2-journey-c2b-worker:latest`: `2aaa8208c8d2` (sha256:f9646d87d5e3b2b6055703dc491957427629516cae529b1dd611ad252a113507)
  - `docker.io/library/ibex-b2-journey-c2b2-api:latest`: `3b06dbe531b5` (sha256:91d37d16d8397c44589b61f51906beb21f7ca084d14389d8a27ffebc553005c9)
  - `docker.io/library/ibex-b2-journey-c2b2-console:latest`: `1231ad3f1356` (sha256:7e7e5b102b50953e4c74923c0576eef53b83c76944b760123022dce284e824a6)
  - `docker.io/library/ibex-b2-journey-c2b2-context:latest`: `5b782ce980d7` (sha256:f94d7f52d95c420d3e61606bd32e08d6f56979368ee9f9856630b17a9fc3e71e)
  - `docker.io/library/ibex-b2-journey-c2b2-embedder:latest`: `77b8295f3fea` (sha256:273055c3dd598593aaa931faad3f3b763cd8ab11ec594a6800baa50846833701)
  - `docker.io/library/ibex-b2-journey-c2b2-memory:latest`: `ba1041375616` (sha256:72c27fe74d485e3e2782aa9c380efc3233ae1bbf4c44cd583b204d2d51ad09af)
  - `docker.io/library/ibex-b2-journey-c2b2-migrate:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-c2b2-provision:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-c2b2-proxy:latest`: `329f89461725` (sha256:bb1b90c0b7f8f654c85a8c2b3a7e35e82c46e50d6862e90ae7ab29617d8001ac)
  - `docker.io/library/ibex-b2-journey-c2b2-worker:latest`: `2aaa8208c8d2` (sha256:f9646d87d5e3b2b6055703dc491957427629516cae529b1dd611ad252a113507)
  - `docker.io/library/ibex-b2-journey-console:latest`: `1231ad3f1356` (sha256:7e7e5b102b50953e4c74923c0576eef53b83c76944b760123022dce284e824a6)
  - `docker.io/library/ibex-b2-journey-context:latest`: `5b782ce980d7` (sha256:f94d7f52d95c420d3e61606bd32e08d6f56979368ee9f9856630b17a9fc3e71e)
  - `docker.io/library/ibex-b2-journey-embedder:latest`: `77b8295f3fea` (sha256:273055c3dd598593aaa931faad3f3b763cd8ab11ec594a6800baa50846833701)
  - `docker.io/library/ibex-b2-journey-memory:latest`: `ba1041375616` (sha256:72c27fe74d485e3e2782aa9c380efc3233ae1bbf4c44cd583b204d2d51ad09af)
  - `docker.io/library/ibex-b2-journey-migrate:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-proof-api:latest`: `3b06dbe531b5` (sha256:91d37d16d8397c44589b61f51906beb21f7ca084d14389d8a27ffebc553005c9)
  - `docker.io/library/ibex-b2-journey-proof-console:latest`: `1231ad3f1356` (sha256:7e7e5b102b50953e4c74923c0576eef53b83c76944b760123022dce284e824a6)
  - `docker.io/library/ibex-b2-journey-proof-context:latest`: `5b782ce980d7` (sha256:f94d7f52d95c420d3e61606bd32e08d6f56979368ee9f9856630b17a9fc3e71e)
  - `docker.io/library/ibex-b2-journey-proof-embedder:latest`: `77b8295f3fea` (sha256:273055c3dd598593aaa931faad3f3b763cd8ab11ec594a6800baa50846833701)
  - `docker.io/library/ibex-b2-journey-proof-memory:latest`: `ba1041375616` (sha256:72c27fe74d485e3e2782aa9c380efc3233ae1bbf4c44cd583b204d2d51ad09af)
  - `docker.io/library/ibex-b2-journey-proof-migrate:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-proof-provision:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-proof-proxy:latest`: `329f89461725` (sha256:bb1b90c0b7f8f654c85a8c2b3a7e35e82c46e50d6862e90ae7ab29617d8001ac)
  - `docker.io/library/ibex-b2-journey-proof-worker:latest`: `2aaa8208c8d2` (sha256:f9646d87d5e3b2b6055703dc491957427629516cae529b1dd611ad252a113507)
  - `docker.io/library/ibex-b2-journey-proof2-api:latest`: `3b06dbe531b5` (sha256:91d37d16d8397c44589b61f51906beb21f7ca084d14389d8a27ffebc553005c9)
  - `docker.io/library/ibex-b2-journey-proof2-console:latest`: `1231ad3f1356` (sha256:7e7e5b102b50953e4c74923c0576eef53b83c76944b760123022dce284e824a6)
  - `docker.io/library/ibex-b2-journey-proof2-context:latest`: `5b782ce980d7` (sha256:f94d7f52d95c420d3e61606bd32e08d6f56979368ee9f9856630b17a9fc3e71e)
  - `docker.io/library/ibex-b2-journey-proof2-embedder:latest`: `77b8295f3fea` (sha256:273055c3dd598593aaa931faad3f3b763cd8ab11ec594a6800baa50846833701)
  - `docker.io/library/ibex-b2-journey-proof2-memory:latest`: `ba1041375616` (sha256:72c27fe74d485e3e2782aa9c380efc3233ae1bbf4c44cd583b204d2d51ad09af)
  - `docker.io/library/ibex-b2-journey-proof2-migrate:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-proof2-provision:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-proof2-proxy:latest`: `329f89461725` (sha256:bb1b90c0b7f8f654c85a8c2b3a7e35e82c46e50d6862e90ae7ab29617d8001ac)
  - `docker.io/library/ibex-b2-journey-proof2-worker:latest`: `2aaa8208c8d2` (sha256:f9646d87d5e3b2b6055703dc491957427629516cae529b1dd611ad252a113507)
  - `docker.io/library/ibex-b2-journey-provision:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-b2-journey-proxy:latest`: `329f89461725` (sha256:bb1b90c0b7f8f654c85a8c2b3a7e35e82c46e50d6862e90ae7ab29617d8001ac)
  - `docker.io/library/ibex-b2-journey-worker:latest`: `2aaa8208c8d2` (sha256:f9646d87d5e3b2b6055703dc491957427629516cae529b1dd611ad252a113507)
  - `docker.io/library/ibex-memory-context-smoke-auth:latest`: `8a961036e84a` (sha256:849a599021839571feb0b5db783ef193771ce85fd364a01c114638be2c1c57fc)
  - `docker.io/library/ibex-memory-context-smoke-embedder:latest`: `34c1e3fbb7a3` (sha256:db9027b18d0c3790a97398b58c99e19b29e288d2583bb669cf1fee3055e8e026)
  - `docker.io/library/ibex-memory-context-smoke-memory:latest`: `70a9f7ce1746` (sha256:1bf35fdaa7659ccd819bf6895360fa340bdb0aca7a47bb446420916f3de7cf51)
  - `docker.io/library/ibex-memory-context-smoke-migrate:latest`: `361b58b342b1` (sha256:188057370215c86d88995442fdbfa94582c8f60a250ed45b37fdc093ebef15f2)
  - `docker.io/library/ibex-memory-context-smoke-provision:latest`: `2b1ce65688ef` (sha256:7f0b7ee76a245cfde0c36dd98ed241188e3152a9f8722b23159542776ce5f2d8)
  - `docker.io/library/ibex-v1-auth:local`: `1234dba3e598` (sha256:6ee834daf511eb52149681cf31c8b6f6e0f84453af5576d89e5e574c70daa5e9)
  - `docker.io/library/ibex-v1-postgres:local`: `ac43cb51927c` (sha256:2220465940a68f8520570809084ee60930ff3a96433a84288ba2069a310d7d1e)
  - `docker.io/library/ibex-v1-single-node-api:latest`: `3b06dbe531b5` (sha256:91d37d16d8397c44589b61f51906beb21f7ca084d14389d8a27ffebc553005c9)
  - `docker.io/library/ibex-v1-single-node-console:latest`: `1231ad3f1356` (sha256:7e7e5b102b50953e4c74923c0576eef53b83c76944b760123022dce284e824a6)
  - `docker.io/library/ibex-v1-single-node-context:latest`: `5b782ce980d7` (sha256:f94d7f52d95c420d3e61606bd32e08d6f56979368ee9f9856630b17a9fc3e71e)
  - `docker.io/library/ibex-v1-single-node-embedder:latest`: `77b8295f3fea` (sha256:273055c3dd598593aaa931faad3f3b763cd8ab11ec594a6800baa50846833701)
  - `docker.io/library/ibex-v1-single-node-memory:latest`: `ba1041375616` (sha256:72c27fe74d485e3e2782aa9c380efc3233ae1bbf4c44cd583b204d2d51ad09af)
  - `docker.io/library/ibex-v1-single-node-migrate:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-v1-single-node-provision:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
  - `docker.io/library/ibex-v1-single-node-proxy:latest`: `329f89461725` (sha256:bb1b90c0b7f8f654c85a8c2b3a7e35e82c46e50d6862e90ae7ab29617d8001ac)
  - `docker.io/library/ibex-v1-single-node-worker:latest`: `2aaa8208c8d2` (sha256:f9646d87d5e3b2b6055703dc491957427629516cae529b1dd611ad252a113507)
  - `localhost/ibex-api:clean`: `7c74cc330608` (sha256:7434fa18c618aa5804480165c0c96079ab062781e16902eaef7a14d6aa10ee82)
  - `localhost/ibex-api:clean2`: `59e24a21660f` (sha256:28ba41bae5d41e7e1b40fecb66216ab934b52179b5d2b9cc181b024726c17335)
  - `localhost/ibex-api:local`: `5eca563cde94` (sha256:a3e692f6b980edd4ac0e15cdca83d1f547f44910b13559d7b26b2f5a4887c6b1)
  - `localhost/ibex-auth:local`: `ed4fefb2d61d` (sha256:e4dabc8ffa691efe50373bea4296c8881ff62fd9f90d00d56a35eea1adab824a)
  - `localhost/ibex-console:local`: `8dfbf031e189` (sha256:7ace4622e2dbc52244f31475cf680ef55b2cbd139701bbced7089772b17099db)
  - `localhost/ibex-context:local`: `545f248a9fc8` (sha256:ade43705e20847605b70f3d277aa2206b69eadf3803c21a81c12c4e7d0ea1fad)
  - `localhost/ibex-mcp-memory:clean`: `f6fc25045413` (sha256:f0097f1c98356c01ad7f8df7ae6eee320685001f6cf9bf3e7e6b40020e592b6c)
  - `localhost/ibex-mcp-memory:local`: `6785da3690d5` (sha256:454c9a8e86286d7a888660d0d88cdd1d86ee5babb0614e14882eae0901f8c09d)
  - `localhost/ibex-mcp-operator:local`: `1b2a52330b09` (sha256:a2c35c097ea2a0d1b79f1ca68bac45d60837435aadeb0fcd54d8b4f7b4264c15)
  - `localhost/ibex-v1-postgres:local`: `9405d737b780` (sha256:f394029d1234ef5b67e7140a4a4e2b5ad3d74c590ed59d03580eae0b9a9e0329)

## Teardown

- performed: True
- preserved volumes: True
- down clean: True

