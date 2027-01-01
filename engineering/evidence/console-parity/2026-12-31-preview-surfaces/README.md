# Console-demo parity PR 10 — platform preview surfaces and explore run coverage

Recorded: 2026-12-31
Base: `origin/main` `b7869d2be7e3bbac35b1fca920717ac0b43bee34` (after PR 9)
Branch: `feat/console-parity-preview-coverage`

## What changed

- `live-parity-detail.spec.ts` adds a seventh test covering the eight platform-tier preview routes
  (`/audit`, `/incidents`, `/drift`, `/budgets`, `/analytics`, `/providers`, `/mcp-tools`, `/access`) and
  `/explore/r/[runId]` at 1600/390 in both themes with axe, horizontal-overflow checks and captures
  (`preview-<surface>-{1600,390}-{light,dark}`, `explore-run-*`). Each preview route asserts its heading,
  the persistent `Illustrative preview` banner and the preview copy; the run detail asserts the live run
  heading/trace without a preview banner.
- Each route runs in a fresh page so the long single-worker browser does not accumulate the Nuxt dev module
  graph across nine reloads; all existing assertions are unchanged.
- Real defect fixed: `IxQueryBar.vue` action row could not wrap at 390 (Analytics overflowed `main` to 546px
  on a 375px client); it now wraps (`min-width: 0; max-width: 100%; flex: 0 1 auto; flex-wrap: wrap`).
- `CONFORMANCE.md` §19 records the coverage and the intentional difference that these eight routes remain
  dedicated preview views (with PreviewBanner + illustrative labels) rather than the demo's generic FixtureList.

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 103 files, 1190 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Detail parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> playwright test -c playwright.live.config.ts live-parity-detail.spec.ts` | 7 passed (4.3m) (`live-parity-detail-run.txt`) |
| Live parity | `playwright test -c playwright.live.config.ts live-parity.spec.ts` | 22 passed (3.5m) (`live-parity-run.txt`) |

Builder verification also ran `live-d1.spec.ts` (12 passed) and `console-boundaries.spec.ts --workers=1`
(37 passed) on the same change set.

## Screenshots (36 PNGs)

`preview-{audit,incidents,drift,budgets,analytics,providers,mcp-tools,access}-{1600,390}-{light,dark}.png`
and `explore-run-{1600,390}-{light,dark}.png`.

## Remaining differences

See CONFORMANCE §19 and earlier sections. The eight platform-tier routes stay dedicated preview views with
PreviewBanner/illustrative labels rather than the demo's generic FixtureList (intentional honesty/a11y
divergence). Still open for later passes: list-surface toolbar/facets/inspector layout, selectable timeline
lanes, explore selected-span inspector and other-runs list, settings/preferences demo card + Compact display,
demo responsive breakpoints 1240/1000/850/720/520, detail-table `IxDataTable` card reflow, and the
`Memory record`/`Usefulness` owner decision.
