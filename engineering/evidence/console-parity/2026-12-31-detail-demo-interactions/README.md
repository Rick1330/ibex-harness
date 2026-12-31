# Console-demo parity PR 8 — detail/demo detail pass

Recorded: 2026-12-31
Base: `origin/main` `df0ff6e30d5579ec94e01475543ede10916997bd` (after PR 7)
Branch: `feat/console-parity-detail-demo`

## What changed

- **Session conversation turn-step strip** (`SessionConversationView.vue`, `session-detail.ts`): additive demo
  `.turn-steps` grid above the transcript — `<b>T{n}</b>` + operation label (first tool call split at ` · `, else
  `Message`), `aria-label="Jump to exchange n"`, `aria-pressed` selected state, click selects/clears find/scrolls;
  renders nothing when `turns` is empty. Demo geometry (auto-fit 140px, 36px buttons, 12px type) with raised +
  3px ink inset active state.
- **Memory detail tab:** `overview` visible label renamed **Overview → Summary** (demo label; id/routes/hrefs
  unchanged), with a unit assertion pinning it.
- **Policy preview detail headers/cards:** `PolicyRuleDetailView`, `PolicySnapshotView`, `PolicyCompareView`,
  `PolicyResolveView` use `ConsolePageHeader` (preserving h1/back-link/breadcrumb/actions/preview About copy and
  `?tab=` state) and `IxPanel` / consistent warm card recipes; `ConsolePageHeader` gained optional
  `phase`/`claim`/`titleMono` passthroughs. GovernTabBar, pinned tabs, shortcuts and URL state unchanged.
- **Excluded sample copy:** `auditStatusLine()` now reads "Events. The audit stream isn't connected…" (removed
  `Sample`); unit assertion updated.
- **Test hardening:** login preview parity split into desktop and 390 tests; `expectNoAxeViolations` injects axe
  once per document (avoids renderer resource exhaustion in the long single-worker run); no assertion weakened.

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 103 files, 1185 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Live parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> playwright test -c playwright.live.config.ts live-parity.spec.ts` | 22 passed (3.7m) (`live-parity-run.txt`) |
| Detail parity | `... live-parity-detail.spec.ts` | 6 passed (3.9m) (`live-parity-detail-run.txt`) |
| Live D1 | `... live-d1.spec.ts` | 12 passed (1.9m) (`live-d1-run.txt`) |
| Boundaries | `playwright test -c playwright.config.ts --workers=1 console-boundaries.spec.ts` | 37 passed (4.6m) (`console-boundaries-run.txt`) |

## Screenshots

Changed-route captures (24 PNGs): `session-conversation-*`, `memory-overview-*`, `policy-rule-*`,
`policy-snapshot-*`, `policy-compare-*`, `policy-resolve-*` at 1600/390 light/dark. All 88 detail plus 50 live
parity captures were generated during the runs; the focused changed-route set is committed here.

## Remaining differences

documented in `CONFORMANCE.md` §17: preview honesty labels/fixtures stay; demo-only enhancements still open
(selectable timeline lanes, selected-span inspector, lineage diagram, "other runs for this agent"); hand-rolled
detail tables outside `IxDataTable` card reflow; `Memory record`/`Usefulness` drift; operations-preview routes and
`/explore/r/[runId]` parity coverage; settings/preferences and responsive breakpoint pass.
