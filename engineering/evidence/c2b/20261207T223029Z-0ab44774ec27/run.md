# C2b/B2 integrated journey

- outcome: **pass**
- failing step: `None`
- started: 2026-12-07T22:30:29Z
- finished: 2026-12-07T22:34:49Z
- source commit: `0ab44774ec2759ea21654d2c000fe63e9c51d800` (dirty: False)
- compose digest: `38a7cc187d13369feb30cb6da56eeae220cf8a5df585724a226cd237597f43e9`
- .env digest: `3af0e72990b73ad16b61cb37424fafdaac8e62eac7c722463d68e2fd00123850`
- edge port: 8443
- journey project: `ibex-b2-journey` (default `ibex-b2-journey`, explicit override: False)
- existing Postgres volume: journey's own default project, reused
- images: reused (12 build services)
- posture: staging, LLM `mock`
- application-plane reserve: 2048 MiB
- project pre-existing: False; started by this run: True

## Memory timeline

| chunk | MemAvailable (kB) | services RSS (bytes) |
|---|---|---|
| A | 10880592 | objectstore=116371456, postgres=24387584, redis=4648960 |
| B | 3694528 | objectstore=117600256, postgres=25206784, redis=4657152, tei=8610238464 |
| C | 3497920 | auth=79364096, embedder=85798912, objectstore=115703808, postgres=26718208, redis=6213632, tei=8611864576 |
| D | 3591748 | auth=81285120, embedder=84463616, memory=204537856, objectstore=116760576, postgres=28246016, redis=5685248, tei=8593743872 |
| E | 3221064 | api=123478016, auth=81522688, context=82751488, edge=55828480, embedder=76218368, memory=178225152, objectstore=71270400, postgres=41250816, redis=6586368, tei=8595865600, worker=361725952 |
| F | 2946644 | api=123650048, auth=82628608, console=84447232, context=81973248, edge=55975936, embedder=76148736, memory=178495488, objectstore=95956992, postgres=50278400, proxy=119799808, redis=7991296, tei=8498135040, worker=336773120 |

- TEI peak: 8887648256 bytes (cap 9332326400), embed status 200, reserve held: True

## Legs

| leg | observed |
|---|---|
| write status | 201 |
| write memory_id | `8fc41a75-44fc-4371-93be-f133888f2c83` |
| write org/agent | `a0e2405c-56b4-4e43-ab7e-9ab7f1f1b844` / `3ec45b73-faf1-4993-8a64-3edc6fece1bb` |
| write content_tokens | 14 |
| write is_duplicate | False |
| write no-token | 401 |
| search paraphrase | status=200 id=8fc41a75-44fc-4371-93be-f133888f2c83 match=True rank=1 similarity=0.7192026972770691 |
| search exact content | status=200 id=8fc41a75-44fc-4371-93be-f133888f2c83 rank=1 similarity=1.0 |
| search org-mismatch | 403 (ORG_MISMATCH) |
| search own-org control | 200 found=True |
| chat status | 200 |
| chat request_id | `0cbdf39c-e4dc-4f80-b519-995925514e0f` |
| chat echo matches | True |
| chat fallback / memories / tokens | false / 4 / 220 |
| chat attempts | 1 |
| evidence found | True |
| evidence run_id / final_rank | `8b6e36f7-d9cd-49d9-9480-4f2895ea0e65` / 1 |
| evidence exclusion / similarity | included / 1.0 |
| chat skip-memory | 200 context_headers=False |
| console login | 200 |
| console detail | 200 id=True agent=True tombstoned=False |
| console no-cookie / random | 401 / 404 |
| cross-tenant strength | weak-random-uuid |

## Provenance

- org_id / agent_id: `a0e2405c-56b4-4e43-ab7e-9ab7f1f1b844` / `3ec45b73-faf1-4993-8a64-3edc6fece1bb`
- organizations in profile: 1
- marker digest (content not stored): `b973a78b3a152d87d7ccf62b5dc2911cd9fdf389378e3af260233a56fb9769d9`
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
  - `docker.io/library/ibex-b2-journey-console:latest`: `1231ad3f1356` (sha256:7e7e5b102b50953e4c74923c0576eef53b83c76944b760123022dce284e824a6)
  - `docker.io/library/ibex-b2-journey-context:latest`: `5b782ce980d7` (sha256:f94d7f52d95c420d3e61606bd32e08d6f56979368ee9f9856630b17a9fc3e71e)
  - `docker.io/library/ibex-b2-journey-embedder:latest`: `77b8295f3fea` (sha256:273055c3dd598593aaa931faad3f3b763cd8ab11ec594a6800baa50846833701)
  - `docker.io/library/ibex-b2-journey-memory:latest`: `ba1041375616` (sha256:72c27fe74d485e3e2782aa9c380efc3233ae1bbf4c44cd583b204d2d51ad09af)
  - `docker.io/library/ibex-b2-journey-migrate:latest`: `159f9720110c` (sha256:d8741999fa008743687eb8bac8710ed25ecf53bf0eca786c3d360c211ef82cf5)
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

