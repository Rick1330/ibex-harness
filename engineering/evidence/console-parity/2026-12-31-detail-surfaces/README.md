# Console-demo parity PR 6 — detail-route accessibility, responsive reflow and coverage

Recorded: 2026-12-31
Base: `origin/main` `bfad0b14bf46d4d053716d0a2f8a7aa1d87f06be`
Branch: `feat/console-parity-detail-surfaces` (changes in this PR)

## What changed

- **Focusable scroll regions:** `SessionMemoriesView`, `SessionTimelineView`, `RunWaterfallPanel`,
  `ExploreRunAssemblyPanel` (stage timings and retrieval candidates), `ExploreRunToolsPanel`,
  `DirectiveVersionHistory`, `PolicySnapshotView` (rules, runs, raw JSON), `PolicyRuleFiresTab`,
  `PolicyResolveView` (resolved and in-force tables) and `pages/explore/t/[traceId].vue` now expose a
  named `tabindex="0"` `role="region"` scroll container (`aria-label="… scrollable"`).
- **390 reflow:** `SessionTabs`, `MemoryTabs`, `AgentTabs` and `IxTabs` wrap; `SessionTranscript` turn
  headers/metadata wrap; the timeline lane matrix scrolls in its named region with wrapped headers;
  `IxPanel` actions wrap; `IxNotExposed` and `IxSourceLabel` shrink long paths; `IxQueryBar` wraps;
  `PolicyCompareView` and `PolicyResolveView` header actions carry `min-w-0 max-w-full`;
  `MemoryLineageView` tone labels use `text-memory-ink` / `text-warn-ink` on tint (axe contrast).
- **Live parity:** the new `services/console/e2e/live-parity-detail.spec.ts` adds six tests covering 22
  previously uncovered core detail routes at 1600/390, both themes, with axe, overflow checks and
  screenshot captures; shared helpers live in `services/console/e2e/live-parity-helpers.ts` and
  `live-parity.spec.ts` keeps its 21 tests. Live routes assert real fixture content and no error
  verdicts; policy preview routes assert the persistent illustrative banner and no live-data claim.

## Commands and results

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 103 files, 1184 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 2 files, 16 tests passed (`check-surfaces-run.txt`) |
| Live parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-parity.spec.ts` | 21 passed (4.2m) (`live-parity-run.txt`) |
| Detail parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-parity-detail.spec.ts` | 6 passed (3.8m) (`live-parity-detail-run.txt`) |
| Live D1 | `pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-d1.spec.ts` | 12 passed (2.0m) (`live-d1-run.txt`) |
| Boundaries | `pnpm --filter @ibex/console exec playwright test -c playwright.config.ts --workers=1 console-boundaries.spec.ts` | 37 passed (5.1m) (`console-boundaries-run.txt`) |

An initial `console-boundaries.spec.ts` run with two workers hit a Nuxt dev-compile dynamic-import
race on three tests (`sidebar shows the core lifecycle`, `preview surfaces carry a persistent banner`,
`command menu searches the core lifecycle`); a single-worker rerun of those three passed, and the full
single-worker run passed 37/37. One `live-parity.spec.ts` run hit a single login-page axe
colour-contrast failure; the isolated rerun and the subsequent full rerun both passed. No test or
assertion was changed.

## Screenshots

88 PNG captures at `1600` and `390`, light and dark, for the 22 new routes:

- `session-{conversation,timeline,memories,evidence,raw}-*`
- `memory-{overview,history,retrievals,lineage,evidence}-*`
- `agent-{sessions,memories,directive,configuration}-*`
- `directive-detail-*`
- `evidence-{deliveries,erasure}-*`
- `explore-trace-*`
- `policy-{rule,snapshot,compare,resolve}-*`

## Scope limits

- No backend, shared contract, generated client, dependency, token, density, breakpoint, mutation,
  status or surface-registry change.
- Demo interaction enhancements (turn-step strip, selectable timeline lanes, selected-span inspector,
  lineage diagram, "other runs for this agent"), detail-table `IxDataTable` card reflow and policy
  preview detail header migration remain follow-up parity work.
- The `Memory record` panel / `Usefulness` drift recorded in `CONFORMANCE.md` §7 remains an owner
  decision and is not changed here.
