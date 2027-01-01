# Console-demo parity PR 9 — memory Lineage map and lifecycle chain

Recorded: 2026-12-31
Base: `origin/main` `a6e1135f079e85c9773b5f405d09a79137235f9f` (after PR 8 `6a9fc90093a5`)
Branch: `feat/console-parity-lineage`

## What changed

- **Memory lineage map** in `MemoryLineageView.vue`: `IxPanel` titled **Memory lineage** (`Origin, changes and use`)
  with the demo's dotted-canvas three-column map — Origin (source-session link or honest "No source session
  recorded" + proposed chip; primary supersedes/superseded-by links), Record (`status · confidence`, short id,
  category, tombstoned marker), Uses (served retrieval counter linking to `/memories/:id/retrievals`, else
  "No retrievals recorded"). Collapses to one column below 1100px; no horizontal scroll region; holds at 390.
- **Lifecycle events chain**: `IxPanel` with the demo's vertical `ol.chain` and dot markers — source/extraction
  step (created stamp, source label + confidence, source session link, `MemoryNotExposedChip` for source turn and
  extractor), primary supersession steps, proposed-supersedes step when named, current-record step.
- **Helpers/tests**: pure `memoryLineageRelations`, `memoryLineageOrigin`, `memoryLineageUse`,
  `memoryLifecycleSteps` in `app/lib/memory-detail.ts` with unit coverage; `live-parity-detail.spec.ts` lineage
  route asserts the map and chain plus honest origin/uses copy at 1600/390 both themes; existing Merged from /
  Supersedes / Related panels remain.
- **Docs**: `CONFORMANCE.md` §18.

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 103 files, 1190 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Live parity | `playwright test -c playwright.live.config.ts live-parity.spec.ts` | 22 passed (3.5m) (`live-parity-run.txt`) |
| Detail parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> playwright test -c playwright.live.config.ts live-parity-detail.spec.ts` | 6 passed (3.2m) (`live-parity-detail-run.txt`) |

Builder verification also ran `live-d1.spec.ts` (12 passed, 1.9m) and `console-boundaries.spec.ts --workers=1`
(37 passed, 4.5m) on the same change set, and the full `live-parity-detail.spec.ts` (6 passed, 2.9m). On the final
CodeRabbit-fix commit the local full detail run twice hit Chromium `ERR_INSUFFICIENT_RESOURCES` on the first session
route (not an assertion); the memory-lineage test passed in isolation (`memory-lineage-run.txt`), and PR CI
`console-quality` verifies the full suite.

## Screenshots

`memory-lineage-1600-{light,dark}.png` and `memory-lineage-390-{light,dark}.png`.

## Remaining differences (CONFORMANCE §18 + earlier)

Demo-only source message body, fixed "Preference confirmed" event, sample-turn timeline and retrieval-session
cards in the Uses column are not in the served contract; replaced by served counters/session links and
not-exposed markers rather than invented. Still open for later PRs: list-surface toolbar/facets/inspector layout,
selectable timeline lanes, selected-span inspector and other-runs list, operations-preview 8 routes + explore run
coverage, settings/preferences card + Compact display, demo breakpoints 1240/1000/850/720/520, detail-table card
reflow, Memory record/Usefulness owner decision.
