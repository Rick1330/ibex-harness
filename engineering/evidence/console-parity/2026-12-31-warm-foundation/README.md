# Console-demo parity PR 1 — warm visual-system foundation evidence

Date: 2026-12-31
Branch: `feat/console-warm-foundation`
Scope: token palette, shell/brand chrome and shared primitive recipes (`services/console/app/assets/css/main.css`,
shell/header/sidebar components, `Ix*` primitives, tables/charts CSS, theme-color meta and the token-contrast gate).
No page data, contracts, preview fixtures, mutation code or status claims changed.

## What the screenshots show

The six PNGs in this directory were captured by `services/console/e2e/live-parity.spec.ts` through the live loopback
harness (`playwright.live.config.ts` -> `e2e/live-stack.mjs`), with `IBEX_PARITY_SCREENSHOT_DIR` pointing here:

| File | Surface | Viewport | Theme |
|---|---|---|---|
| `overview-1600-light.png` / `overview-1600-dark.png` | Overview (`/`) | 1600×1000 | light / dark |
| `agents-detail-1440-light.png` / `agents-detail-1440-dark.png` | Agent detail (`/agents/{id}`) | 1440×900 | light / dark |
| `overview-390-light.png` / `overview-390-dark.png` | Overview (`/`) | 390×844 | light / dark |

They use the live-stack stand-in API fixtures (not production data) and show the warm paper/carbon canvas, ink accent,
oxide annotation marks and shell geometry; the desktop screenshots also show the theme-specific brand mark (the mobile
sidebar is hidden by design). They are loopback visual parity evidence, not a production screenshot.

## Commands and results (final branch state, based on `origin/main` `7ec6e461e`)

Executed from the worktree root on 2026-12-31:

- `pnpm --filter @ibex/console test` -> 101 files, 1157 tests passed.
- `pnpm --filter @ibex/console typecheck` -> exit 0.
- `pnpm --filter @ibex/console lint` -> 0 errors, 30 warnings (existing repo warnings).
- `pnpm --filter @ibex/console check:surfaces` -> 2 files, 16 tests passed.
- `pnpm --filter @ibex/console check:contracts` -> generated Console contracts match `services/api/openapi.snapshot.json`.
- `IBEX_PARITY_SCREENSHOT_DIR="$PWD/engineering/evidence/console-parity/2026-12-31-warm-foundation" pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-parity.spec.ts` -> 3 passed (52.0s); raw output in `live-parity-run.txt`.
- `pnpm --filter @ibex/console test:e2e:live` (all live specs) -> 21 passed, 1 failed: `tenant-journey.spec.ts` "org A's session cannot read org B's record" failed with Chromium `net::ERR_INSUFFICIENT_RESOURCES` during a dev-mode `page.goto` after many module requests. The same spec failed with the same error in a detached control worktree at `0ec8a8f49` (the `origin/main` commit at the time; the later `7ec6e461e` P0-05 change does not alter these Console e2e specs), so it is a pre-existing dev-server/Chromium environment failure, not caused by this change. The same symlinked-`node_modules` environment can also surface as a hydration timeout on a fresh run. `live-parity.spec.ts` (3) and the mainline `live-agent-mutation.spec.ts` (2) passed in that run.
- `python3 infra/scripts/check-status-vocabulary.py` -> four surfaces consistent.
- `bash infra/scripts/agent-docs-check.sh fast` -> claims check and docs check passed.

Environment caveat: this worktree used symlinked root and `services/console` `node_modules` from another worktree.
Vite dev then logs `outside of Vite serving allow list` for the Geist font files (font requests 403); that is a
worktree-local artifact and not part of this change. The normal `playwright.config.ts` e2e suite was therefore not used
as the gate here; `live-parity.spec.ts` and the live harness run against the real Nuxt server path.

## Notes

- The token-contrast test recomputes contrast for the warm palette and asserts the accent is `fg-1`, signal is oxide,
  no base canvas hue remains in the cool 240/255 range, and `fg-3` clears 4.5:1 on the oxide-selected and critical tints.
- `live-parity.spec.ts` waits for the theme's brand PNG to decode before capturing, so the light screenshots include the
  light mark rather than the empty logo slot while the asset is in flight.
- PR 2–PR 6 cover the remaining surface-by-surface visual pass and refreshed visual baselines (see
  `engineering/console-v2/CONFORMANCE.md`).
