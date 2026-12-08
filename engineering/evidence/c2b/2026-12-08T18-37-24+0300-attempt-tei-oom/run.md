# C2B probe attempt — blocked by host capacity (labelled reconstruction)

- **Outcome: `blocked-capacity` (attempt failed; not a pass).**
- **`is_evidence_for_legs`: `false`.** This is not evidence for any leg (write, search, chat, console, skip, auth).
- **Reconstruction status:** this record is a labelled reconstruction written after the fact from host logs and notes. It
  is not a contemporaneous machine record.

## Time (local vs UTC)

- Attempt clock reading, host local: **2026-12-08 18:37:24 +03:00**
- Attempt instant, UTC: **2026-12-08 15:37:24Z** (derived by applying the stated +03:00 offset)
- Offset: **+03:00**
- The directory name carries the offset for that reason. The earlier directory label
  `2026-12-08T18-37-24Z-attempt-tei-oom` was wrong: it printed a host-local clock reading with a `Z` suffix, which
  asserts UTC. The `Z` must not be read as an observation here.

## Source commit

- Source commit: **unknown / not established.**
- The earlier record named `7d6be2d09cff43aa96e7d35988f4b17b98cb6f9b` on branch `test/c2b-prepared-probe`. That commit was
  authored *after* the attempt instant above, and nothing in this record ties the running tree to it. It is not
  evidence for what ran.
- Command attempted: `make v1-up`. The probe
  (`python3 infra/scripts/probes/b2_probe.py <input.json>`) was never reached.

## Observed failure

The kernel OOM killer terminated a `text-embeddings` process at anon-rss 5,897,124 kB under a **global OOM** while the
profile was starting. The host reported 14 GB total memory and roughly 6 GB available, with swap fully used at
4095/4095 MB. Bring-up never completed, so no observation leg ran.

## Attribution limits (unverified)

- **Container-to-attempt attribution is unverified.** The OOM log was read in libpod/cgroup terms, but the profile logs
  show Docker-style container names. Which manager owned the killed cgroup, and whether it belonged to this attempt at
  all, was not established. Do not cite this as proof that *this* install's `text-embeddings` was killed.
- **Memory figures are host-reported observations, not measurements by this probe.** They are not a capacity budget or a
  guarantee about a prepared install.
- No `run.json`/`run.md` observation evidence was produced by this attempt, and its image inventory and source record
  were never measured.

## Aftermath

Docker Desktop became unresponsive. The partial project was torn down. No probe operation was performed on the
installation.
