# Console-demo parity PR 15 — live core list tables on IxDataTable

Recorded: 2027-01-01
Base: `origin/main` `d5589a2f1354` (after PR 14)
Branch: `feat/console-parity-live-list-tables`

## What changed

- Converted the three live core list surfaces that still rendered hand-rolled tables with no
  compact card reflow to the shared `IxDataTable` (desktop table at >=1280, standard card list
  below, one focusable scroll region owned by the primitive):
  - `AgentListView.vue` (`/agents`) — `Agent inventory` grid, `density="tall"`, one labelled grid
    per group when grouped, all columns/widths, spark cells, mono counters, directive honesty,
    Columns menu filtering, skeletons and empty/error states preserved; grid selection/open/escape
    replace the bespoke roving tabindex; page `j`/`k`/`Enter` defer while the grid holds focus.
  - `ExploreRunTable.vue` (`/explore`) — `Runs in this organization` grid preserving columns,
    right-aligned headers, duration bar, status dot, badges, not-exposed markers, grouping,
    skeleton and loading; grid owns selection/open/escape; pinned-column and bespoke tabindex CSS
    removed.
  - `OverviewRunsPanel.vue` (`/`) — `Recent runs` grid preserving the six columns, links, agent,
    status, duration, evidence and timestamp title, skeleton and empty text.
- `app/lib/ix-table.ts` — `isRowControlTarget` now requires the matched control to be nested inside
  the row, so the grid's own focusable `<table tabindex="0">` (an ancestor of every row) no longer
  swallows row keys in table shape; regression case added in `tests/ix-table.test.ts`.
- `expectListShape`/`expectedListShape` moved to `e2e/live-parity-helpers.ts` and used by both the
  detail and live-parity specs; live-parity adds 1600 (table) and 390 (cards) shape assertions for
  `/`, `/explore` and `/agents`. Locators move from `[data-agent-row]`/`[data-run-row]` to the grid
  row's `data-key`. No assertion weakened, no axe exclusion added.

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 106 files, 1225 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Live parity | `IBEX_PARITY_SCREENSHOT_DIR=/tmp/console-parity-live-lists playwright test -c playwright.live.config.ts live-parity.spec.ts` | 25 passed (4.0m) with screenshots (`live-parity-run.txt`); without the env var `captureParity` saves nothing |
| Detail parity | `playwright test -c playwright.live.config.ts live-parity-detail.spec.ts` | 11 passed (5.5m) (`live-parity-detail-run.txt`) |
| Boundaries | `playwright test -c playwright.config.ts --workers=1 console-boundaries.spec.ts` | 37 passed (4.6m) (`console-boundaries-run.txt`) |
| Auth affordance | `playwright test -c playwright.config.ts auth-affordance.spec.ts` | 4 passed (29.4s) (`auth-affordance-run.txt`) |

## Review fixes (CodeRabbit)

1. Space on a focused grid row selects it (Agent preview opens), while Space on nested
   links/buttons/inputs stays native (`gridKeyIntent`/`planGridKey` in `app/lib/ix-table.ts`; jsdom
   unit tests; agents e2e at 1280 opens the preview with Space and closes with Escape).
2. Grid row/card click and double-click handlers call `isRowControlTarget(event.target)`, so an
   agent-link click navigates without also selecting the row and opening the preview (Ctrl/Cmd
   click included); plain-cell clicks still select and double-click still opens. Unit tests cover
   nested descendants of links/buttons/ARIA controls and plain cells.
3. Explore j/k crosses group boundaries: `IxDataTable` gained opt-in `yield-at-ends` (a clamped
   move that cannot change the row does not `preventDefault`, letting the page's flattened-row
   handler run) and `ExploreRunTable` opts in; `ExploreView.move` moves DOM focus with the
   selection when focus was in the list. A fixture-only `/v1/operator/traces` grouping toggle
   (`/__test/grouped-traces`) backs a new live-parity case for two groups.
4. `useGovernShortcuts` skips events with `event.defaultPrevented`; the Explore and Agents pages
   no longer defer by focus, so keys pressed on the grid's table scroll stop are handled by the
   page when the grid does nothing (covered by the grouped e2e).
5. Long cell values truncate within declared column widths: `IxDataTable` applies
   `table-layout: fixed` when the table declares real CSS column widths (`cssColumnWidth` treats
   `auto`/`1fr` as flexible hints) and adds an optional `minWidth` table floor, restored for the
   three converted lists (78rem Agents, 74rem Explore, 46rem Recent runs). Tables with no declared
   widths keep content-based auto layout. Unit tests for width parsing plus an agents e2e probe
   that mutates a cell to a long value and asserts table width/scroll width do not change and the
   link stays inside its cell.
6. Total row-count assertions restored via `expectListRowCount` in `e2e/live-parity-helpers.ts`
   for overview, explore and agents at 1600 and 390 (plus a `[data-key]` total-row check in
   `live-d1.spec.ts`), so an unexpected extra row fails.

## Review round 2 (CodeRabbit follow-ups)

1. Agents `j`/`k`/`Enter` now cross grouped rows and work from the table scroll stop, using
   the same `yield-at-ends` + `nextFlatRowId` flattened-page fallback as Explore; grouped-agents
   e2e covers cross-group movement and the `g`-chord cancellation.
2. Explore `At` column widened to `8rem` (plus status/duration/recall/tools width audit).
3. Loading skeleton rows are decorative: `IxDataTable` `decorative-rows` renders them visually
   with `aria-hidden="true"`, no row tabindex/selection, grid `aria-busy`, and excludes them from
   `aria-rowcount` (applied to Explore, Agents, Overview, Directive and Coverage tables).
4. Overview fixed columns widened (`Duration 7.5rem`, `Evidence 7rem`, `At 8rem`) to fit
   ordinary values after the primitive's cell padding.
5. Overview skeleton rows hidden from AT as above.
6. `minimumTableWidth` gives every undeclared fixed-layout column a floor (`10rem`), so
   `RunRecallPanel`'s undeclared Composite score column is no longer evicted at 1280; new detail
   e2e checks recall candidates at 1280/1600 with no clipping (table scrolls internally, no page
   overflow).
7. `useGovernShortcuts` cancels a pending `g` chord when an event was already handled by the grid.
8. `expectListShape` now takes `cardLabel` and asserts the exact `.ix-card-label` text instead of
   the whole card body, so removing the `Agent` field label fails.

Fixture toggles `/__test/grouped-agents` and `/__test/recall-candidates` were added to
`e2e/live-stack-parity-fixtures.mjs`; both reset with `/__test/reset`. The grouped-trace helpers
stay in `e2e/live-stack-trace-fixtures.mjs` to keep `live-stack.mjs` under the CodeScene file LOC
threshold.

## Review round 3 (CodeRabbit follow-ups)

1. `IxDataTable` resolves the row index from the event target's enclosing `[data-key]`
   (`focusedRowIndex` in `app/lib/ix-table.ts`) before falling back to the selected row, so after
   Escape clears the selection, Space/Enter/j/k still act on the row holding DOM focus rather than
   row 0. Unit cases cover row/cell/table-stop targets and post-clear plans; the grouped-agents
   e2e focuses row 2, presses Escape then Space, and asserts that row is selected and previewed.
2. Grouped Directives cross groups again: `DirectiveTable` passes `yield-at-ends` and
   `DirectiveListView.move()` uses `nextFlatRowId` plus `focusSelectedRow` (same as Explore/Agents),
   keeping the `defaultPrevented` guard. New fixture toggle `/__test/grouped-directives` (cleared
   by reset) backs a 1600-wide e2e asserting j crosses Active→Inactive and k returns.

## Review round 4 (CodeRabbit follow-ups)

1. Evidence README's live-parity command now includes `IBEX_PARITY_SCREENSHOT_DIR` so
   `captureParity` actually writes the screenshots.
2. Group-edge page moves start from the focused row: `currentListRowId` in `app/lib/ix-table.ts`
   resolves the focused row when focus is inside `.ix-list-root`, falling back to the selected id;
   `DirectiveListView.move()`, `ExploreView.move()` and `AgentListView`'s move all use it. After
   Escape clears the selection, j/k from a focused row at a group edge move to the neighbouring
   group instead of the fallback first row. jsdom unit cases cover focused/no-focus/outside/scroll
   stop; the grouped-directives e2e now has two Active rows before Inactive and asserts both
   Escape-then-j and Escape-then-k crossings.

## Scanners

Run under `ibex-scan-lock` on the committed change set (base `origin/main` `d5589a2f`):

- CodeScene `analyze_change_set`: `quality_gates: passed`; the single finding is a `fixed`
  improvement (string-heavy function arguments in `AgentListView.vue` no longer above threshold).
- Codacy `codacy_cli_analyze` (eslint): 0 findings on all eleven changed source/test files.
- SonarQube `analyze_code_snippet`: 0 findings on the converted components, helpers, live parity
  helper and `ix-table.test.ts`. Pre-existing untouched-line patterns only: `ExploreView.vue`
  (lines 95/250/315/455, unchanged hunks) and `ix-table.ts:58` (`S6606`, unchanged); the changed
  hunks introduced none. `services/console/**` is excluded from the Sonar Cloud project.

## Screenshots

`overview-*`, `explore-*` and `agents-*` at 1600/390 in light/dark (12 PNGs), captured from the
live parity run.

## Remaining differences

See CONFORMANCE §24 and earlier sections: policy list tabs (`PolicyRulesTab` dead code, `PolicyDecisionsTab`,
`PolicySnapshotsTab`), drift/audit/access tables, chart-data tables (`OverviewChartData`, `GovernBandChart`,
`SessionMemoriesView` matrix stay tables), list-surface toolbar/facets/inspector layout and row/meter chrome,
explore selected-span inspector, demo responsive breakpoints, `Memory record`/`Usefulness` owner decision.
