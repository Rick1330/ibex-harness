# C2B probe attempt — blocked by host capacity

- **Outcome: `blocked-capacity` (attempt failed, not a pass).**
- Attempted at: 2026-12-08T18:37:24Z
- Source commit: 7d6be2d09cff43aa96e7d35988f4b17b98cb6f9b (branch `test/c2b-prepared-probe`)
- Command: `make v1-up` (the probe `python3 infra/scripts/probes/b2_probe.py <input.json>` was never reached)

> This is an attempt record, not a pass. It is **not** evidence for any leg (write, search, chat, console, skip, auth),
> and it must not be presented as evidence for one.

## Observed failure

The kernel OOM killer terminated the `text-embeddings` process at anon-rss 5,897,124 kB under a **global OOM** while the
profile was starting. The host had 14 GB total memory and roughly 6 GB available, with swap fully used at
4095/4095 MB. Bring-up never completed, so no observation leg ran.

## Aftermath

Docker Desktop became unresponsive. The partial project was torn down. No `run.json`/`run.md` observation evidence was
produced by this attempt, and the image inventory / source record for it is not a measured result.
