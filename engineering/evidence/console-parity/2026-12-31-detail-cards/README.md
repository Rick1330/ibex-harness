# Console-demo parity PR 13 — live core detail table card reflow

Recorded: 2026-12-31
Base: `origin/main` `9e1022cf6bdbc176c7fa312ffafdd6a3f356e837` (after PR 12)
Branch: `feat/console-parity-detail-cards`

## What changed

- Converted four live core detail record tables to the shared `IxDataTable` (desktop table + standard card list below
  the compact breakpoint, focusable scroll region owned by the primitive):
  `MemoryRetrievalsView.vue` (retrievals), `AgentBehaviorView.vue` (recent sessions), `AgentDirectiveDetail.vue`
  (versions) and `pages/explore/t/[traceId].vue` (runs in trace, keeping triage selection/open via the table's own
  `selected-key`/`open`/`escape` plus page-wide j/k/Enter shortcuts with a focus guard).
- Columns, widths/alignment, mono cells, links, status badges, proposed/not-exposed chips, empty states and accessible
  labels preserved; duplicate hand-rolled scroll wrappers/tabindex removed. `IxDataTable`'s grid table now also
  carries the `aria-label` that the card list already used.
- `live-parity-detail.spec.ts` adds a list-shape helper (desktop table + column header at 1600; card list + field
  label and no table at 390) for agent behavior, agent directive and explore trace, and updates the trace table
  locator to the accessible grid name. Existing axe/overflow/content assertions unchanged.
- Review fixes: extracted pure trace-triage helpers (`app/lib/explore-trace-triage.ts`: wrap-around
  `nextTriageRunId`, focus ownership, delegated click target accepting SVG/Element targets while skipping nested
  controls, unmodified key intent) with `tests/explore-triage.test.ts` (jsdom) covering wrap, focus, SVG clicks,
  uppercase/modified keys; `IxDataTable` gained a `wrap-navigation` prop for the trace grid, uppercase j/k, and a
  modifier-key guard on row shortcuts; `expectListShape` now asserts the expected shape from the current viewport
  before checking headers/fields (table at 1600, card-list DIV at 390).
- `CONFORMANCE.md` §22 records the pass and the remaining hand-rolled tables as follow-up. The memory Retrievals
  fixture is not exercised as a live row (BFF UUID validation vs proposed memory fixture id); the route still
  renders its honest not-exposed path.

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 105 files, 1198 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Detail parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> playwright test -c playwright.live.config.ts live-parity-detail.spec.ts` | 8 passed (4.9m) (`live-parity-detail-run.txt`) |

Builder verification also ran `live-parity.spec.ts` (22 passed), `live-d1.spec.ts` (12 passed) and
`console-boundaries.spec.ts --workers=1` (37 passed).

## Screenshots (24 PNGs)

`agent-*` and `explore-trace-*` at 1600/390 light/dark showing the converted tables and card reflow.

## Remaining differences

See CONFORMANCE §22 and earlier sections: remaining hand-rolled tables (explore run panels, policy preview
snapshot/rule/resolve tables, policy list tabs), list-surface toolbar/facets/inspector layout and table row/meter
chrome, explore selected-span inspector + other-runs list, demo responsive breakpoints 1240/1000/850/720/520,
`Memory record`/`Usefulness` owner decision.
