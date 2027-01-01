# Console-demo parity PR 12 — browser-local Compact display preference

Recorded: 2026-12-31
Base: `origin/main` `aa10cb366dcd7ca965bb88ecdc9fea75b6005bd1` (after PR 11)
Branch: `feat/console-parity-compact-display`

## What changed

- New `app/lib/display-density.ts` (pure `ibex-density` parse/serialise helpers) and
  `app/composables/useCompactDisplay.ts` (SSR-safe reactive compact state backed by `localStorage` key
  `ibex-density`, applying/removing `html.compact`). `layouts/default.vue` hydrates it before marking the app
  hydrated so the preference applies on every page and survives reload.
- `SettingsDisplay.vue`: the `Density` row now renders a real labelled **Compact display** checkbox bound to the
  preference (other display rows stay read-only chips); `SettingsView.vue` wires it. Data rows remain illustrative
  and read-only — this is a browser-local presentation preference, no request/write is issued.
- `assets/css/main.css`: `html.compact` overrides `--ix-table-row-height: 2rem`, `--ix-table-header-height:
  1.75rem`, `--ix-panel-header-height: 2.5rem`, `--ix-tab-height: 2.125rem` (demo compact intent); no colour or
  contrast changes.
- `live-parity-detail.spec.ts`: new focused test checks the checkbox, default comfortable token, check →
  `html.compact` + compact token + `ibex-density=compact` + axe both themes (with captures), reload persistence,
  390 overflow/axe, then unchecks and verifies class/state/storage cleared.
- `CONFORMANCE.md` §21 documents the pass; the demo's site-only `BrowserPreferences` consent panel is not
  reproduced; data routes remain read-only; no status/surface/route/contract change.

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 104 files, 1193 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Detail parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> playwright test -c playwright.live.config.ts live-parity-detail.spec.ts` | 8 passed (4.6m) (`live-parity-detail-run.txt`) |

Builder verification also ran `live-parity.spec.ts` (22 passed, 3.6m), `live-d1.spec.ts` (12 passed, 1.9m) and
`console-boundaries.spec.ts --workers=1` (37 passed, 4.7m); an earlier full detail run hit a transient server
`socket hang up` fetching the brand asset on the existing platform-preview test and passed all 8 on retry.

## Screenshots (4 PNGs)

`settings-compact-1600-{light,dark}.png` and `settings-compact-390-{light,dark}.png`.

## Remaining differences

See CONFORMANCE §21 and earlier sections: list-surface toolbar/facets/inspector layout and table row/meter
chrome, explore selected-span inspector + other-runs list, demo responsive breakpoints 1240/1000/850/720/520,
detail-table `IxDataTable` card reflow, `Memory record`/`Usefulness` owner decision. The demo's site-only
BrowserPreferences consent panel is intentionally not reproduced.
