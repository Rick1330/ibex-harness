# C2b/B2 integrated journey

- outcome: **blocked-capacity**
- failing step: `preflight-memory`
- started: 2026-12-23T04:24:28Z
- finished: 2026-12-23T04:24:28Z
- source commit: `97818c61912440b3ef6fb9e34dea4069f60e6bf1` (dirty: False)
- compose digest: `None`
- .env digest: `None`
- edge port: None
- journey project: `None` (default `None`, explicit override: None)
- posture: None, LLM `None` (source: None)
- application-plane reserve: 2048 MiB
- host memory required before start: 10509 MiB (TEI 8461 MiB + reserve 2048 MiB)
- reserve reconciliation: the plan reserved 3072 MiB; applied 2048 MiB; measured application plane n/a bytes with n/a bytes headroom at the applied value
- reserve note: The plan reserved 3 GiB. The measured application plane on this host class is ~1.2-1.4 GiB, so the 2 GiB default is a measured floor with headroom above that plane, not the plan's original 3 GiB. The reference 16 GB host keeps several GiB free above it.
- project pre-existing: None; started by this run: None

## Scope

This run did not reach any journey leg; it establishes none of the planned journey capabilities.

Does not establish:
- LLM model quality or answer quality
- production readiness, capacity, latency SLOs or HA/failover behaviour
- real-provider cost, rate limits or vendor behaviour
- cross-tenant isolation against a real second organization: the second-org leg did not complete

## Memory timeline

| chunk | MemAvailable (kB) | services memory.current (bytes) |
|---|---|---|

- capacity block before start: MemAvailable 5059696 kB vs required 10761216 kB (shortfall 5838356480 bytes); no stack was started

## Legs

No journey leg was reached; no leg observations are recorded.

## Provenance

- org_id / agent_id: `None` / `None`
- organizations in profile: None
- marker digest (content not stored): `None`

## Teardown

- performed: False
- preserved volumes: True
- down clean: None
