# Console-demo parity PR 14 — explore-run and policy-preview detail tables on IxDataTable

Recorded: 2027-01-01
Base: `origin/main` `6d915e1a7ec6e2b96df2c0863b4729fce1ae821c` (after PR 13)
Branch: `feat/console-parity-remaining-tables`

## What changed

- Converted the remaining explore-run and policy-preview detail record tables to the shared `IxDataTable`
  (desktop table at >=1280, standard card list below the compact breakpoint, focusable scroll region owned by the
  primitive):
  - `ExploreRunToolsPanel.vue` — Tool calls table (`Tool calls table`); crit/neutral status and error colouring,
    `No tool calls recorded` / `GovernPendingData` states, manual scroll wrapper removed.
  - `ExploreRunAssemblyPanel.vue` — Assembly stage timings (`Assembly stage timings table`) with the stage
    meanings as titles and the `Stages summed` / reported-total line moved from `<tfoot>` into the list's final row
    so it renders in both shapes; Retrieval candidates (`Retrieval candidates`) with the existing colour mapping,
    `GovernCopyId`, titles and score formatting. Manual scroll wrappers removed.
  - `RunRecallPanel.vue` — Recall explainability table (`Retrieval candidates`), preserving column widths,
    right-aligned Tokens, memory link, composite score bar (scoped bar CSS kept), `IxBadge` outcome and `Why`;
    cards lead with the memory link (`title-key="memory"`). `IxNotExposed` empty path unchanged.
  - `PolicySnapshotView.vue` — Rules in this snapshot (`Rules in this snapshot`, `GovernEffectTag`,
    `GovernModeTag`, `GovernEmptyValue` for missing fire counts, sr-only Open header + chevron link) and Runs in
    this snapshot (`Runs in this snapshot`, relative time with full stamp title, run id, two-line agent, rule link,
    `GovernDecisionPill`, warn-coloured partial provenance). Existing empty state preserved.
  - `PolicyRuleFiresTab.vue` — Runs that fired this rule (`Runs that fired this rule`), decision pill,
    certified/sampled evidence icons or `GovernEmptyValue`, partial/complete provenance, `Open run` link; existing
    `GovernEmptyState` for an empty filter result preserved.
  - `PolicyResolveView.vue` — Resolved rules (`Resolved rules`) and Rules in force at the chosen time
    (`Rules in force at the chosen time`) with right-aligned `#` and `Rev`, rule link + id, effect/mode tags and
    the status pill, keeping the `statusLabel` / `Not evaluated` distinction.
- `live-parity-detail.spec.ts` extends the policy preview routes with Fires, Runs-in-snapshot, Rules-in-snapshot,
  Resolved-rules and Rules-in-force and asserts the shape at 1600 (table grid, column header, no card list) and at
  390 (card list, field label, no table) through `expectListShape`; a new case loads the development demo run,
  opens the Assembly tab and asserts the same table/card reflow plus the `Stages summed` row.
- `console-boundaries.spec.ts` updates the Fires table locator from `table` to the `IxDataTable` grid role.
- `CONFORMANCE.md` §23 records the pass and the remaining hand-rolled tables outside this target.
- Review follow-up (`checkParityRoute` desktop overflow): the shared parity helper now calls `expectNoHorizontalOverflow` on the 1600 pass as well as 390, so every detail route in the spec is checked for desktop horizontal overflow before the theme/axe loop.
- Review follow-up (ExploreRunToolsPanel stamp clipping): the parity fixture's org A gains a dedicated
  recorded-tool-call run (`11111111-1111-4111-8111-111111111112`, two tool rows) in `e2e/live-stack.mjs`, and
  `live-parity-detail.spec.ts` loads its Tools tab at 390 and 360: asserts the card-list shape, that the
  `Started`/`Ended` values render inside their card and the viewport (`scrollWidth <= clientWidth`,
  `rect` within card/viewport bounds), no horizontal overflow, and axe-clean in both themes at both widths
  (`explore-tools-{390,360}-{light,dark}.png`).
- Review fixes: extracted the assembly row builder to `app/lib/explore-assembly.ts` (`assemblyStages`,
  `assemblyStageShare`, `buildAssemblyStageRows`) with `tests/explore-assembly.test.ts` covering missing assembly
  data, a stage sum that differs from an independent `total_ms`, a missing reported total, share formatting and the
  summary row's final position; `ExploreRunToolsPanel` drops `whitespace-nowrap` on the Started/Ended stamps so the
  ~28-character stamp wraps in the compact card instead of clipping; `IxDataTable` adds
  `.ix-data-table thead th.ix-align-right` so `align: "right"` right-aligns the header as well as the cells, and the
  detail parity spec asserts right alignment on the converted tables' numeric headers (Fired 7d, #, Rev, Recorded,
  Share of reported total).

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 106 files, 1203 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Detail parity | `playwright test -c playwright.live.config.ts live-parity-detail.spec.ts` | 10 passed (5.4m) (`live-parity-detail-run.txt`) |
| Boundaries | `playwright test -c playwright.config.ts --workers=1 console-boundaries.spec.ts` | 37 passed (4.7m) (`console-boundaries-run.txt`) |

Earlier runs: the first detail-parity run timed out waiting for `[data-console-hydrated="true"]` on the first
(session detail) test during cold dev-server start (`live-parity-detail-run.txt` / `...-retry.txt` /
`...-shots-run.txt` from the pre-review revision); the retry passed all 9, and the post-review screenshot run passed
all 9 again with the new header-alignment assertions and the pure assembly helper.

Builder verification also ran `live-parity.spec.ts` (22 passed) and `live-d1.spec.ts` (12 passed).

## Screenshots (26 PNGs)

Converted policy/explore tables at 1600 and 390, light and dark: `policy-rule-fires-*`, `policy-snapshot-rules-*`,
`policy-snapshot-runs-*`, `policy-resolve-*`, `policy-resolve-at-*` (1600), `explore-run-assembly-*`, and
`explore-tools-{390,360}-{light,dark}` for the recorded-tool-call card reflow.

## Scanners

Run under `ibex-scan-lock` on the committed change set (base `origin/main`):

- CodeScene `analyze_change_set`: 0 findings, `quality_gates: passed`.
- Codacy `codacy_cli_analyze` (eslint): 0 findings on all eight changed source files.
- SonarQube `analyze_code_snippet`: 0 findings on the six converted panels except two rules reported at
  pre-existing, untouched lines (line numbers shifted only): `PolicySnapshotView.vue:445` (`Web:S6819`,
  `Web:S6845` on the keyboard-scrollable `<pre tabindex="0" role="region" aria-label="Raw snapshot JSON">`, unchanged
  markup) and `PolicyRuleFiresTab.vue:93` (`Web:S6819` on the unchanged `role="group"` filter chip container). Both
  are documented pre-existing intentional accessibility wrappers; `services/console/**` is excluded from the Sonar
  Cloud project, and this PR did not introduce them.

## Remaining differences

See CONFORMANCE §23 and earlier sections: remaining hand-rolled tables (policy list tabs, Explore run list,
drift/audit/integrity tables, remaining list/chart-data tables), list-surface toolbar/facets/inspector layout and
table row/meter chrome, explore selected-span inspector + other-runs list, demo responsive breakpoints
1240/1000/850/720/520, `Memory record`/`Usefulness` owner decision.
