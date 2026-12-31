# P0-04 — clean-browser Console journey evidence

Recorded: 2026-12-31T15:26:27Z
Code head: `e5746475970b6a7ff0f1b66fe5a4d9611846a7b4` (tree `31bff4ae509f1c49e0dc33c79eeb1fb818a01d3c`)
Profile: `IBEX_REAL_PROFILE=development` (reduced real stack)

## What ran

`services/console/e2e/real-clean-browser-journey.spec.ts` under
`services/console/e2e/playwright.real.config.ts` against the reduced real stack started by
`services/console/e2e/real-stack.mjs`: test PostgreSQL, AuthService, the Python API over TLS, and the Nuxt
Console + Nitro BFF over TLS. TEI, memory, workers and ClickHouse are not started for this reduced profile.

The browser is Playwright Chromium with an empty cookie jar and no `storageState`: no fixture token or
seeded session is supplied. The stack's bootstrap PAT is read from the launcher's 0600 state file and is
never written to this evidence.

## Command and result

```bash
cd services/console
IBEX_REAL_PROFILE=development ../../node_modules/.bin/playwright test \
  -c e2e/playwright.real.config.ts real-clean-browser-journey.spec.ts
```

Result: **2 passed (1.4m)**; raw transcript in `playwright-transcript.txt`.

1. `a clean browser signs in, reads a live page, rotates an access cookie, and signs out` — 42.1s.
   A fresh browser loads `/?demo=0` with no session, signs in through the login form with the bootstrap
   PAT, reads a live page, reloads with only the refresh cookie and receives a rotated access cookie, then
   signs out with the browser cookies cleared.
2. `development logout clears cookies but does not revoke the access token (known limitation)` — 5.7s.
   This characterises the development-profile logout limitation: cookies are cleared in the browser, but
   the API skips auth-side revocation under `IBEX_ENV=development`. It is not a production-session
   revocation proof; P0-22 owns the non-development/supported-profile proof.

## Host capacity limit for full-profile runs

A full-profile run (`infra/scripts/v1-b2-journey.sh`, TEI embedder + memory service + workers +
ClickHouse + Console) is capacity-blocked on this host. The journey's pre-start host-memory gate requires
`MemAvailable` >= 10,760,192 kB (10,508 MiB = measured TEI peak 8,460 MiB + 2,048 MiB application-plane
reserve; `engineering/evidence/c2b/README.md`). At `2026-12-31T15:53:14Z` the host measured
`MemTotal` 15,322,288 kB, `MemAvailable` 6,806,384 kB, `SwapTotal` 4,194,300 kB, `SwapFree` 480 kB:
a 3,953,808 kB shortfall against the gate, with swap exhausted. No full-profile stack was started for this
evidence and a full-profile result cannot be produced on this host; the recorded journey uses the reduced
development profile. Matches the `blocked-capacity` record at
`engineering/evidence/c2b/20261223T044746Z-6845c2586ebe-KBQDUD/` (4,787,468 kB measured then) and the
2026-12-31 `P0-21` local-suite record.

## Scope and limits

- Reduced development stack, not hosted/HA and not the production supported profile.
- Logout clears browser cookies only on this profile; the access token remains valid until expiry (P0-22).
- `real-clean-browser-journey.spec.ts` remains outside the default Playwright project and `test:e2e:real`
  has no CI caller; this is a recorded local evidence run, not a CI gate.
- An earlier attempt at 15:24Z hit a hydration timeout in the second test before the stack settled; the
  immediate rerun recorded here passed both tests unchanged.

## Metadata

`run-evidence.json` records the redacted run metadata (no PAT, cookies, or credentials).
