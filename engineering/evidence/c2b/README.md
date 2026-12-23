# C2b/B2 integrated journey evidence

This directory holds recorded C2b/B2 journey artifacts for the `v1-single-node`
profile. No record here is a substitute for a current-head full-profile pass:
read each outcome and its scope before citing it.

## Records

| Record | Schema / outcome | What it establishes | Limits |
|---|---|---|---|
| `20261208T033335Z-8acb84d5f870/` | `ibex.c2b.b2-journey.v1` / `pass` | Historical pre-merge run at source `8acb84d5f870` (dirty false), staging posture with `IBEX_LLM_MODE=mock`: transport, edge routing, PAT auth and tenant scoping, memory write/search with embedding retrieval, chat context assembly and evidence attribution, console BFF read, and a second-organization cross-tenant control. Started with `MemAvailable` 10,834,436 kB; measured TEI cgroup peak 8,869,998,592 bytes. | `build.mode: reused`, 12 build services, `provenance.image_source_binding: unknown`; staging+mock, not production or model quality; its source is `8acb84d5`, not current `main`; it does not establish current-head RS256, full-store, or supported-profile acceptance. |
| `2026-12-08T18-37-24+0300-attempt-tei-oom/` | `c2b.attempt.v1` / `blocked-capacity` | Labelled reconstruction of an OOM attempt: bring-up never completed, `is_evidence_for_legs: false`. | Attribution of the killed process to this attempt is unverified; not a pass and not evidence for any journey leg. |
| `20261223T044746Z-6845c2586ebe-KBQDUD/` | `ibex.c2b.b2-journey.v1` / `blocked-capacity` | Harness-produced pre-start capacity block at source `6845c2586ebe` (dirty false): `MemAvailable` 4,787,468 kB against the 10,760,192 kB requirement (shortfall 6,116,069,376 bytes); no stack, lock, or container was started and `scope.establishes` is empty. | Records that this host cannot run the full profile; it is not a pass and cannot close P0-06, P0-21, P2-07, or T1.7. |

## Pre-start host capacity gate

The journey now checks host `MemAvailable` before taking the project lock,
checking credentials, rendering Compose, or touching a container. The default
requirement is the measured TEI peak recorded by the only full-profile pass
(8,869,998,592 bytes = 8,459.09 MiB, rounded up to 8,460 MiB) plus the
application-plane reserve (2,048 MiB): **10,508 MiB = 10,760,192 kB**. If TEI's
cap is configured lower, the smaller cap is used;
`IBEX_JOURNEY_MIN_AVAILABLE_MB` overrides the total and the default stays
recorded in `capacity_requirement`. `--through chunk-A` exits before TEI starts
and requires only the application-plane reserve (2,048 MiB by default, TEI
0 MiB). Numeric overrides must be positive base-10 integers without leading
zeros; `IBEX_JOURNEY_RESERVE_MB`, `IBEX_V1_JOURNEY_TEI_MAX_MB` and
`IBEX_JOURNEY_MIN_AVAILABLE_MB` are validated before arithmetic and refused
with exit 2 otherwise.

- Below the requirement the run writes `outcome: blocked-capacity`,
  `failing_step: preflight-memory`, `capacity_requirement`, and
  `capacity_blocked` (measured/required/reserve/TEI/shortfall), then exits
  non-zero without starting the stack.
- An unreadable `MemAvailable`, `MemTotal` or `SwapFree` writes
  `blocked-memory-probe` instead of guessing.
- A blocked record has no leg table; `scope.establishes` is empty and
  `teardown.started_by_run` is false.

Reproduce the reading and the gate:

```bash
awk '/^MemAvailable:/{print $2}' /proc/meminfo
bash infra/scripts/v1-b2-journey.sh
```

On 2026-12-23 this host's committed record has `MemTotal` 15,322,296 kB in
`host`, the gate reading `capacity_blocked.mem_available_kb` 4,787,468 kB
against the 10,760,192 kB requirement (shortfall 6,116,069,376 bytes), and
`host.swap_used_kb` 4,192,128 kB; the full profile cannot be started safely
here. Run the journey on a host that clears the capacity requirement before
citing a full-profile C2b/B2 result.
