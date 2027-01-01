# Console-demo parity PR 11 — selectable turn lanes on the session timeline

Recorded: 2026-12-31
Base: `origin/main` `2cd029a39ec482f4b59e882949d5aa8fbccd405d` (after PR 10)
Branch: `feat/console-parity-timeline-lanes`

## What changed

- `SessionTimelineView.vue`: **Turns as lanes** turn headers are now `<button type="button">` controls with
  `aria-pressed` and a default first selected column (`data-selected="true"` on the header and lane cells).
  Selected cells use the existing selection token treatment (raised background, line-strong ring, ink-accent inset
  edge) with contrast-safe `text-fg-2` primary text in both themes; missing fields keep their `not exposed`
  markers. Added the demo intro copy "Select a turn to inspect its context and response." under the panel title.
  Focusable scroll region, grid geometry, headings/roles and responsivity stay.
- `live-parity-detail.spec.ts`: session-timeline route asserts the intro copy, the focusable scroll region, the
  selectable turn buttons (`Turn N` accessible names), exactly one `aria-pressed="true"` default (first column),
  `data-selected="true"` cells scoped to the selected turn, and selecting another column when the fixture has
  more than one (restoring the default before the 390 pass). Existing assertions/axe/overflow unchanged.
- `CONFORMANCE.md` §20 records the pass and remaining intentional differences (stage-row matrix vs demo card
  buttons, missing-field disclosures, no separate inspector panel, separate Turn requests table). No status,
  surface, route, contract or fixture change.

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 103 files, 1190 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Detail parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> playwright test -c playwright.live.config.ts live-parity-detail.spec.ts` | 7 passed (4.5m) (`live-parity-detail-run.txt`) |

Builder verification also ran `live-parity.spec.ts` (22 passed, 3.6m), `live-d1.spec.ts` (12 passed, 1.8m) and
`console-boundaries.spec.ts --workers=1` (37 passed, 4.6m) on the same change set.

## Screenshots

`session-timeline-1600-{light,dark}.png` and `session-timeline-390-{light,dark}.png`.

## Remaining differences

See CONFORMANCE §20 and earlier sections: list-surface toolbar/facets/inspector layout, explore selected-span
inspector and other-runs list, settings/preferences demo card + Compact display, demo responsive breakpoints
1240/1000/850/720/520, detail-table `IxDataTable` card reflow, and the `Memory record`/`Usefulness` owner decision.
