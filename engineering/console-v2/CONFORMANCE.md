# Console v2 — conformance record

Owner: Elshaday Mengesha (@Rick1330). Companion to `IMPLEMENTATION-PLAN.md` (decisions) and
`WAVE-BRIEF.md` (conventions). This file records **where the shipped console deliberately differs from
the boards**, and why. It exists so a later change can tell "not done" from "done otherwise on purpose".

Method: every route was rendered at 2560×1600 against a contract-valid operator stand-in and compared with
its board board-by-board — title, one-line description, panels in order, table columns in order, KPI
labels, tabs, empty and error copy — plus an axe sweep at 1440 dark, 1440 light and 390 dark.

## 1. Implemented as drawn

Shell (200px sidebar, 56px top bar, no footer, group order, PREVIEW pills, persisted groups), every
primitive in the design system, the query vocabulary, the facet model, the saved views, the 36px row
density, the type scale, the token palette in both themes, and the state set (skeleton, empty ×2, error,
401, 403, unavailable, partial, metadata-only).

Boards 43–46 (budgets, analytics, providers, MCP tools), 26/29/30 (agent detail, directive, configuration)
and 07 (sign-in) match structurally without qualification.

## 2. Board defects — corrected, not reproduced

| Board | Defect | What ships |
|---|---|---|
| 41 Incidents | Six-column header over four-cell rows | Six columns, six cells; state rides in the incident cell, timestamps under `Opened` |
| 25 Agents | An empty tenth column | Dropped |
| 43 Budgets | The pace line plots at y = −53 (off-canvas) and rows do not reconcile (86% of $1,600 is not $1,204) | Axis computed from the series; every percent derived from the dollars in its own row |
| 01 Concept | Places `Audit` under the Platform tier, contradicting board 37 (`Lifecycle › Evidence › Audit log`) | Audit stays under Evidence |
| Boards 07/08 | The card's `zoom: 1.45` and a 24-dot mask | 420px card; 26 dots (board 08's own gallery) |
| All boards | `Content: full, audited` printed as constant chrome | The chip renders the **effective** mode per surface (boards 13/33/40 show `metadata_only` as the org default) |
| 47 Access | One "Members and keys" table for two different record kinds | Tabs; a key has no role or reveal rule and inventing one would be a permission claim |

## 3. Constrained by the contract — labelled, never invented

The rule is one line: **a value the contract does not serve is `IxNotExposed` with the contract that would
carry it, not a plausible number.** Where the board's *metric* is unserved, the label moves with it and the
board's word is kept in the not-exposed row.

| Board | Board shows | Ships | Why |
|---|---|---|---|
| 11 Overview | `Runs, 24 h`, `Active agents` | `Runs`, `Active users` | The overview contract counts users, not agents |
| 20 Memories | `Retrieved, 24 h` | `Retrievals recorded` | The read carries a lifetime counter, not a window |
| 31 Directives | `Sessions on live`, `Unpinned sessions` | `Published pointers`, `No published version`, plus one not-exposed row naming the session join | No directive↔session join is served |
| 31 Directives | `Sessions, 7 d`, `p95 on live version` | Dashed not-exposed columns | `operator.directives.usage` and `.version-metrics` do not exist |
| 34 Evidence | Per-run evidence table | Summary, deliveries and receipts | The contract is window-scoped aggregates |
| 35 Deliveries | `Poisoned`, `Died` | `In flight`, `Dead-lettered` | The contract reports one `failed` count |
| 37 Audit | Per-entry hash, green "verified" banner | Per-row not-exposed marker; "Integrity is not verified on this page" | No hash contract, and no check runs on that page |
| 36 Erasure | A subject-facing receipt document | "Not covered by this receipt" rows | `operator.evidence.receipt.v1` is proposed, not served |
| 12 Explore, 13 Run | Recall explainability, span payloads | Provenance columns live; recall reason and payload as proposed | `operator.traces.read` serves the spans, not the explanations |
| 39 Coverage | `Pages fully live 6 of 13` | `Surfaces fully live …`, derived from the registry | A truth page may not hard-code the sample's count |

## 4. Constrained by the frozen suite

The e2e suite was written against the previous console and several specs assert its DOM. Those assertions
are the repository's contract; where the board disagrees, the spec wins and the difference is recorded here
rather than hidden by editing the test.

| Route | Spec pins | Consequence |
|---|---|---|
| `/sessions`, `/agents/:id/sessions` | `Extracted to` column, `Search sessions` searchbox, status tabs, `agent_id` form | Column and controls kept alongside the board's set |
| `/policies` | Four tabs (`snapshot/history/changes/raw`), `Policy rules in force` table, `Policy catalogue` heading | Extra table and tabs; the board's single table is the catalogue |
| `/access` | `role=tab`, `tab=`, `Search members`, `data-access-row`, drawer | Tabs and key columns kept |
| `/evidence` | `?tab=tombstones`, `?tab=redaction`, `Redactions` column | Query tabs kept; only `tab=delivery` redirects to its route |
| `/platform`, `/settings`, `/directives/:id` | `?tab=` / `?section=` round-trip | Tabs kept |
| `/audit` | `Redactions` column | Column kept |

Four assertions in `console-boundaries.spec.ts` were updated because the **requirement** changed, not to
make a failure pass: the fail-closed headings moved from the previous implementation's wording to board
05's (`Could not read sessions` / `memories` / `agents`). Each still asserts a fail-closed heading, and the
surrounding assertions (no fixture ids, no illustrative preview, axe clean) are unchanged.

## 5. Accepted framework warnings

`NUXT_E4016` is logged for `/sessions/:id/*` and `/memories/:id/*` when the parent record read fails: the
parent renders its verdict instead of `<NuxtPage />`, so Nuxt warns that a nested page cannot mount. This is
deliberate — a tab must not render for a record that was never read — and is documented in both parent
pages. The alternative, always mounting `NuxtPage`, would show a timeline for a session the API said does
not exist.

## 6. Not implemented, with the reason

| Item | Status | Reason |
|---|---|---|
| `+N` tab overflow (board 94, 390px) | Tab strips scroll instead | Every tab stays reachable; a counter that hides tabs behind a menu is a tab-semantics change needing its own a11y review |
| Cards for hand-rolled tables (`/`, `/agents`, `/explore`, detail tables) | Card renderer exists on `IxDataTable`; these tables are outside it | Per-table follow-up; the primitive is in place |
| Preview drawer on `/policies` | Not converted | Policies renders a split view, not a three-column body; `/agents` now uses `PreviewDock` (see §12) |
| Two `Filters` controls at ≥1280 | Both present | One opens the facet panel, one opens the facet popover; collapsing them is a one-line change in three filter bars |
| Live-suite coverage of preview surfaces | Covered through labelled fixtures | A preview surface issues no request; `/settings` and `/policies` are still rendered in the live-parity suite through their labelled fixtures, preview banner and preview-state overrides (see §14) |

## 7. Accepted divergences that are not pinned by a spec

These are label-level differences where the board's word could not be adopted without losing something
the page needs. Each is a candidate for a follow-up, not a defect:

| Route | Board | Ships | Why |
|---|---|---|---|
| `/memories/:id` | Opens with `Where this came from` | A `Memory record` panel first | Two of its rows — the full `Agent ID` and `Usefulness` — appear nowhere else on the page; removing it loses served data |
| `/policy`… `/policies` | Panel titled `Policies` | `Policy catalogue` | Two specs already match a heading named exactly `Policies`; a second one makes the locator ambiguous |
| `/access` | One `Members and keys` table | `Members` / `Keys` tabs | Two record kinds with different columns; §2 records the split as a deliberate correction |
| `/settings` | `Data and privacy`, `Notifications`, `Integrations` | `Privacy and redaction`, notifications rows inside `Evidence and relay`, `Environments` | The preview fixture defines the groups and a test pins each label to its group; adding a group is new data, not a rename |
| `/sessions` | No `Extracted to` column | Column present | Pinned by the frozen suite and by the extraction state the previous change added |

## 8. Sessions chart now reads live

The sessions-over-time chart reads `operator.timeseries.read.v1` live through the seam
(`services/console/app/lib/session-content.ts:284-292`); a failed read is `unavailable` with no data, and
the chart renders the refusal rather than a fixture. Earlier it drew a proposed `operator.timeseries.read`
fixture anchored to a fixed window (23–24 Nov), which could state `No loaded session falls inside this
proposed window` against live session rows; the live read replaced the fixture and the contradiction is
gone.

## 9. Verification state

The axe sweep is clean on 53 routes × 3 viewports. The four accessibility defects the audit found
(`aria-controls` drift, `fg-off` used as text, diff text on its own tint, unfocusable scroll regions) are
closed with regression tests, and the two structural ones — board 94 responsive, breadcrumb parent — are
implemented and measured. No open defect is known against these routes beyond the table above.

## 10. Console-demo parity (PR 1 — warm visual-system foundation)

Operator directive: the real Console must look and function like the site's interactive Console demo
(`site/app/pages/demo.vue`, `site/app/components/ConsoleDemo.vue`, `site/app/assets/{site,console}.css`)
— warm paper/carbon base, oxide only as annotation, editorial typography, sidebar/header, cards,
charts and tables — in both light and dark, responsive, while keeping the real Console's tested
live/preview honesty and behaviour.

**Token decision (values only; names, density constants and breakpoints unchanged).** The site demo
palette was converted from sRGB to OKLCH in `services/console/app/assets/css/main.css`:

- Light: warm paper canvas, near-white warm surface, warm nav/raised/overlay, warm ink and lines;
  status hues ok 169 / warn 70 / crit 25 / info 235 / memory 300.
- Dark: warm carbon canvas, nav, surface and raised, warm lines and fg ramp; status hues ok 169 /
  warn 85 / crit 25 / info 235 / memory 300.
- Accent is monochrome ink (`--ix-accent: var(--ix-fg-1)`, `--ix-accent-ink: var(--ix-canvas)`,
  `--ix-accent-tint: var(--ix-raised)`). Oxide (`--ix-oxide` / `--ix-oxide-tint`) is the only
  annotation/selection hue and `--ix-signal` maps to it; it is never used as a button fill or large
  fill. `--ix-info` remains a distinct semantic status hue in both themes.
- The token-contrast gate was recomputed for the new palette and adds warm/oxide assertions (accent
  equals fg-1, signal equals oxide, oxide legible on surface/tint, no cool 255/240 base hues).
- `services/console/nuxt.config.ts` `theme-color` meta values follow the new canvas
  (`#f8f7f2` light, `#131615` dark).

**Shell/primitives scope (visual only; same props/ARIA semantics, with the brand-label copy and
`.ix-logo` markup changes noted here):** brand mark uses `/brand/ibex-mark-{light,dark}.png` in the
`.ix-logo` slot and the visible brand label changes to "IBEX Harness / Console" (the link's
accessible name follows it); warm sidebar, header,
layout and footer chrome; panel/card radius 9px and warm border; KPI row as a card grid; warm badge,
chip, status-pill, verdict, query-bar, filter-popover, preview-dock and table recipes; selected rows
and active nav carry an oxide annotation; charts use ink as their accent and oxide as the selection /
annotation mark. Live/preview honesty, data reads, fixtures and page logic are untouched.

**Remaining parity work (PR 2–PR 6):** full surface-by-surface visual pass (Overview, lists, detail
tabs, platform/preview surfaces), chart component restyling beyond token mapping, and refreshed visual
baselines. No page data, `shared/operator/surfaces.ts`, preview fixtures or mutation files changed in
PR 1.

## 11. Console-demo parity (PR 2 — Overview + Explore)

**Layout (surface-scoped; no token, density or breakpoint changes).** Overview now orders the two charts in
one `xl` row at the demo's `1.45fr / 1fr` ratio, pairs `Needs attention` with `What changed` in the snapshot
row, and keeps Capture + Sources beside Recent runs in the final row. All panels and their loading, empty,
refusal and skeleton states stay mounted. The Runs and errors subtitle now says `1h buckets · select a bucket
to inspect` instead of claiming a brush the Overview chart does not have.

**Chart data and inspection (live reads only; no fixture fallback).**

- `OverviewChartData.vue` is a closed `<details>` under the charts. Its two tables are built by the pure
  `overviewChartRows()` helper from the already-read `metrics=runs` and `metrics=latency` folds. The table
  heading and caption name the actual `series.bucket` (never a hard-coded `15m`); pre-retention buckets
  render a `gap` state with dashes rather than zero runs; an omitted latency reading has no row; a missing
  series renders an explicit not-read line.
- `RunSeriesChart.vue` takes an opt-in `selectable` prop (default off; markup unchanged when off). With it
  on, pointer hover/click and ArrowLeft/ArrowRight/Home/End select a returned bucket, highlight it and
  update an `aria-live` readout with its range, runs, errors and covered/gap/partial/still-open state. The
  focusable plot is a group with no focusable children, so nothing focusable is nested in `role="img"`.
  Overview enables it; Explore enables it alongside the existing `brushable` drag. A click without
  movement selects without brushing; a pointer drag (more than 4 px, including inside one bucket)
  emits the window.
- `OverviewLatencyChart.vue` inspects the served p50/p95 points with pointer and the same keys, skipping
  gaps the API omitted, highlighting the selected marker and announcing time, p50 and p95 in an
  `aria-live` readout. The existing summary and axis are kept; the plot is now a focusable native
  button wrapper with the SVG `aria-hidden` so the control is not exposed as a static image.

**Explore preview.** `ExplorePreviewPanel.vue` now renders the served `Duration` fact from the row's
`duration_ms` via `formatDuration()` (honest dash and not-exposed styling when null). Model, Directive and
Recalled remain `not exposed`, and the Timeline and Completion markers are unchanged. Default columns,
saved views and URL state are untouched.

**Test-only fixture.** `e2e/live-stack.mjs` serves contract-valid `operator.timeseries.read.v1` responses at
`/v1/operator/timeseries` for `metric=runs` (runs/errors series), `metric=latency` (p50/p95 series) and
`metric=sessions` (sessions series). It mirrors the producer policy: observed time captured independently of
`to`; the default 24 h window selects 15m buckets; spans over 90 days and unknown metric/bucket are rejected
with 400; a grid over 750 points widens the bucket instead of truncating; retention is measured from the
observation time (`covers_from` pushed forward, no points for an expired window); and points are
grid-aligned with clipped edges marked `complete: false`. The fixture trace row now carries its org's
`agent_id` so the Explore agent join is exercised. Live parity coverage asserts chart readouts,
keyboard/pointer selection, the Chart data tables (96–97 rows each for the 24 h / 15m default), that an
Explore chart click selects without writing a brush range, and Explore's served preview Duration plus
screenshots at 1600 and 390 in both themes. These tests use the live trace read; the pre-existing
development-only illustrative console-demo fallback (ADR-0089 §4, labelled illustrative) is unchanged and
is not used as a production fallback.

**Remaining parity work (PR 3–PR 6):** list surfaces (Agents, Sessions, Memories, Evidence, Directives,
Policies), detail tabs and the run inspector, platform and preview surfaces, broader chart restyling beyond
the inspection affordances, and refreshed visual baselines across the remaining boards.

## 12. Console-demo parity (PR 3 — Agents + Sessions)

**Agents list (surface-scoped; no token, breakpoint, dependency or data-read changes).** The list wires the
existing live status saved views (`AGENT_SAVED_VIEWS`) through `IxSavedViews`: All agents, Active, Paused and
Archived update the existing `status` request field and `view` presentation field, manual filter edits clear the
declared view, and `Clear` returns to the All agents view. No error-rate saved view was added because error rate
is proposed data. A new `AgentColumnsMenu.vue` toggles the four served optional columns (`Tokens`, `Dir.`,
`Provider`, `Model`) with switch semantics and Escape focus return; all four default on so the demo's live column
order and the pinned `openai · gpt-4.1` selector are preserved. The empty `aria-hidden` spacer column/cell from
the old table is removed (the board defect recorded in §2), and grouped headers use the live column count.

**Agents preview and keyboard selection.** Rows carry `data-selected` with the oxide highlight, click selection
and `j` / `k` / `Enter` shortcuts through `useGovernShortcuts`. `AgentPreviewPanel.vue` renders in `PreviewDock`
(a 470px column at `wide`, a drawer below) using only served fields: name, slug, status, provider, model, tags,
all-time sessions/memories/tokens, `last_active_at`, and the directive pointer (with the same three-way honesty
for a failed directives read). It links to the agent detail, sessions and memories tabs and fetches no extra
read. Failed agent reads keep the existing verdict and show no rows or preview; the no-rows state is unchanged.

**Sessions chart inspection.** `SessionOverTimeChart.vue` takes an opt-in `selectable` prop (default off; markup
unchanged when off). With it on, pointer hover/click and ArrowLeft/ArrowRight/Home/End select a returned bucket,
keeping selection by timestamp across refreshes, highlighting it in oxide and updating an aria-live readout
built by `sessionBucketReadout()` from `bucketRangeLabel` plus the session count and covered/gap/partial/still-open
wording. The chart stays a single sessions series and never invents ok/error splits. A click without more than
4px of movement selects without brushing; a drag still emits the existing brush window; pointercancel resets
the drag. `LiveSessionListView.vue` enables it and states the panel subtitle honestly:
`sessions buckets · drag to set the time range · select a bucket to inspect`.

**Sessions preview latency.** `SessionPreviewPanel.vue` now includes the served `row.latencyLabel` (through the
pure `sessionLatencyFact()` helper) as a `Latency` fact. The proposed conversation/memory markers and existing
fields are unchanged.

**Agent detail honesty guard.** `AgentBehaviorView.vue` now gates both proposed charts (and their annotation
legend) on `proposedActivityForRecord()`, matching `AgentActivityChart`'s existing guard. A live agent other
than the proposed fixture's agent sees the dashed not-exposed marker instead of another agent's latency or
activity fixture series.

**Verification.** `pnpm --filter @ibex/console test` passed (102 files, 1172 tests); typecheck passed; lint had
0 errors (30 existing warnings); `check:surfaces` passed (16 tests). The live parity spec passed (10 tests) with
bucket keyboard/pointer inspection, click-select vs drag-brush URL checks, Agents saved views/columns/selection/
preview and both-theme axe/screenshot captures at 1600 and 390; `live-d1.spec.ts` passed (12 tests). Evidence:
`engineering/evidence/console-parity/2026-12-31-agents-sessions/`. No backend, shared-contract, generated,
dependency, token, density, breakpoint, mutation, status or `live-stack.mjs` changes were made.

**Remaining parity work (PR 4–PR 6):** Memories, Evidence, Directives, Policies and remaining list/detail
surfaces, detail tabs and the run inspector, platform and preview surfaces, broader chart restyling beyond
the inspection affordances, and refreshed visual baselines across the remaining boards.

## 13. Console-demo parity (PR 4 — Memories, Directives + Evidence)

**Memories (surface-scoped; no default grouping/columns/density changes).**
`MemoryPreviewPanel.vue` now carries `data-memory-preview`, a served status-explanation line for all six
contract statuses (`active`, `superseded`, `merged_into` → `merged`, `archived`, `quarantined`,
`deleted`) derived only from `row.status`, and an `Extracted from` link to `/sessions/:sessionId` when
`row.sessionId` is present; a null session stays plain text with no fabricated session.
`MemoryOverviewView.vue` and `MemoryEvidenceView.vue` render a served `session_id` as the same
`/sessions/:id` link and keep `Not attached` plain text when null. `MemoryTable.vue` adds PR3-style
roving table rows: the selected row holds `tabindex=0`, focus selects without opening the preview drawer,
click/Space selects the preview, Enter opens the detail, nested links/buttons are left alone, and the
focus-visible outline uses the accent token. The card view uses the same key intent with the control
guard: Enter opens the detail and Space selects the preview. Pure helpers live in `memory-list.ts` (`memoryStatusExplanation`,
`memorySessionHref`, `memoryRowKeyIntent`, `memoryRowControlTarget`).

**Directives (no contract or default column changes).** New `DirectiveColumnsMenu.vue` mirrors
`AgentColumnsMenu.vue` (native fieldset, switch buttons, Escape focus return, click-outside close) and
toggles the existing `DIRECTIVE_OPTIONAL_COLUMNS` (`Sessions, 7 d`, `p95 on live version`) through
`directiveColumnVisible` / `toggleDirectiveColumn`. Both default on, so the 7-column default and the
honest not-exposed chips are unchanged. `DirectiveVersionsRail.vue` adds an explicit `Open directive`
link built by `directiveHref()` with the existing `return` path convention; the list open path uses the
same helper. Unused `DirectiveStateBadge.vue` was left untouched.

**Evidence (narrow-width fix + accessible table scroll).** `EvidenceAttentionPanel.vue` replaces the
fixed `w-[22rem] shrink-0` headline with `w-full min-w-0 break-words phone:w-[22rem] phone:shrink-0`, so
the row wraps inside 390 while keeping the existing fixed width from the `phone` breakpoint up; copy
and structure are unchanged. `IxDataTable.vue`'s `.ix-table-scroll` wrapper is now a named native
`<section>` around a `role="grid"` table with `tabindex="0"`, closing the
`scrollable-region-focusable` axe finding that appeared once the live Evidence erasure-receipts table
rendered real data.

**Test-only fixtures and coverage.** `e2e/live-stack-parity-fixtures.mjs` (imported by
`e2e/live-stack.mjs`) provides additive contract-valid fixtures for the operator directives list/detail
and evidence summary/deletions endpoints, matched only on those paths;
the default memories page is unchanged, with a session-filtered test-only variant (`session_id=<org
session>`) carrying two rows so the preview session link and roving rows are exercised without altering
the pinned live-d1 response. Because the Agents page also reads the directives endpoint, its live-parity
preview now shows the served pointer (`v2`) instead of `read unavailable`. `e2e/live-parity.spec.ts`
adds Memories (status explanation, session link, roving selection, focus vs drawer, Enter), Directives
(list rows, Columns switches + Escape focus, Open directive route) and Evidence (live reads, 390
overflow, axe) checks with `memories-*`, `directives-*` and `evidence-*` captures at 1600/390 in both
themes. No `live-d1.spec.ts` or `console-boundaries.spec.ts` assertions were changed. The
console-boundaries suite has no operator API fixture, so the `/evidence` narrow-width assertion lives in
the live suite instead.

**Verification.** `pnpm --filter @ibex/console test` passed (102 files, 1177 tests); typecheck passed;
lint had 0 errors (30 existing warnings); `check:surfaces` passed (16 tests). The live parity spec passed
(15 tests, 2.4m) and `live-d1.spec.ts` passed (12 tests, 1.8m); status vocabulary and docs checks passed.
Evidence: `engineering/evidence/console-parity/2026-12-31-memories-directives-evidence/`. No backend,
shared-contract, generated, dependency, token, density, breakpoint, mutation, status or surface-registry
changes were made. Proposed completeness chart inspection and the evidence range selector were out of
scope and left unchanged.

**Remaining parity work (PR 5–PR 6):** Policies and the remaining list/detail surfaces, detail tabs and
the run inspector, platform and preview surfaces, broader chart restyling beyond the inspection
affordances, proposed completeness chart inspection and the evidence range selector, and refreshed
visual baselines across the remaining boards.

## 14. Console-demo parity (PR 5 — Platform, Settings, Policies, Login + Data coverage)

**Platform (live honesty preserved).** `PlatformDependencyPanel.vue` no longer passes a caller
`tabindex="0"` to `IxDataTable`; the table's own focusable scroll region remains after PR 4.
`PlatformView.vue` no longer passes the stray `:resolved` attribute to `PlatformQueuePanel.vue`.
Live parity now covers the live verdict, dependency rows (Redis degraded), re-read issuing another
`/v1/operator/platform/health` read, the ingestion/outbox and recovery tabs, both themes at 1600/390,
390 overflow and axe.

**Settings (preview, still labelled).** `SettingsSectionNav.vue` marks the active section with the oxide
selection annotation (`bg-oxide-tint` + inset `--ix-oxide` edge, `data-active`) without token changes.
`pages/settings.vue` preserves a string `?state=` preview override when the router query is updated for
a section/category change; `?section=` and the `[` / `]` keyboard behaviour are unchanged. No fixture
values or claims were changed. Live-parity coverage uses the preview surface only (no API request):
preview banner, category/section navigation, `?state=empty|skeleton|error` labelled overrides, `?state=`
preserved across category navigation, 1600/390 both themes, 390 overflow and axe.

**Policies (preview, still labelled).** `policyCatalogueRows(snapshotId?)` now derives the catalogue from
that snapshot's rule view (defaulting to the current snapshot); version, state (`audit only` for the
advisory capture rule) and effective date follow the selected revision, while effective agents come from
the rule-level fixture `matches` (unchanged across snapshots). The catalogue
table accepts `snapshotId`/`returnTo`, builds links through `policyRuleDetailHref` with snapshot and
return, adds `aria-selected` on the selected desktop row and renders a `<lg` card shape below the desktop
table (`aria-label="Policy catalogue"` kept). `PolicyRulesTable` links also carry snapshot and return,
and `PolicyListView` wires the existing rule-row `select` event to the rule detail while keeping nested
links' `@click.stop`. The split preview rail and contract-name labels are unchanged. Live parity covers a
superseded snapshot's catalogue version/state, snapshot/return link preservation through open and rule
row click, 390 cards/no overflow, both themes and axe.

**Login.** `lib/login-view.ts` adds a distinct `origin-rejected` failure classification and copy for a
403 `ORIGIN_REJECTED` from the BFF's login origin check, classified before the generic token-rejected
401/403 branch. Existing pinned copy and preview states are intact, and a 403 without `ORIGIN_REJECTED`
still maps to `invalid` (unit-pinned). Live parity covers preview states `empty`, `invalid`,
`rate-limited`, `unavailable`, `submitting` and `expired` at 1600/390, keeps the input empty and never
types a token, checks 390 overflow, axe both themes and captures `login-*`.

**Data coverage.** `CoverageTable.vue` no longer passes a caller `tabindex="0"` to `IxDataTable`. Live
parity checks the summary counts (`9` live / `53%`, `6` not served, `2` preview, `8 of 18` pages fully
live), all 17 contract rows, 390 card layout/overflow, both themes, axe and `coverage-*` captures. No URL
filters were added.

**Verification.** `pnpm --filter @ibex/console test` passed (103 files, 1184 tests); typecheck passed;
lint had 0 errors (30 existing warnings); `check:surfaces` passed (16 tests). The live parity spec passed
(21 tests, 4.1m) and `live-d1.spec.ts` passed (12 tests, 1.9m); status vocabulary and docs checks passed.
Evidence: `engineering/evidence/console-parity/2026-12-31-platform-settings-policies-login/`. No backend,
shared-contract, generated, dependency, token, density, breakpoint, mutation, status or surface-registry
changes were made; no existing pinned assertion was changed. Platform and Coverage no longer pass a
duplicate caller `tabindex` to `IxDataTable`; the `resolved` fallthrough on the queue panel is removed.

## 15. Console-demo parity (PR 6 — core detail-route accessibility, responsive reflow and coverage)

**Focusable scroll regions.** Detail routes that could overflow horizontally or vertically now expose a
named, keyboard-focusable region (`tabindex="0"`, `role="region"`, `aria-label="… scrollable"`), matching
the PR 4 `MemoryRetrievalsView` pattern: `SessionMemoriesView` (activity matrix), `SessionTimelineView`
(turns as lanes), `RunWaterfallPanel` (span timings), `ExploreRunAssemblyPanel` (stage timings and
retrieval candidates), `ExploreRunToolsPanel` (tool calls), `DirectiveVersionHistory`, `PolicySnapshotView`
(rules, runs and raw JSON), `PolicyRuleFiresTab`, `PolicyResolveView` (resolved and in-force tables) and
`pages/explore/t/[traceId].vue` (trace runs). Table semantics and existing labels are unchanged.

**Responsive reflow at 390.** The session, memory and agent detail tab rows and `IxTabs` now wrap instead
of pushing the page width; `SessionTranscript` turn headers and metadata wrap; the timeline lane matrix
scrolls inside its named region with wrapped per-turn headers; `IxPanel` header actions wrap
(`max-w-full shrink-0 flex-wrap`); `IxNotExposed` and `IxSourceLabel` shrink long source paths;
`IxQueryBar` uses `min-height` and wraps its token list; `PolicyCompareView` and `PolicyResolveView`
header action rows carry `min-w-0 max-w-full` so the preview chips fit at 390. Desktop 1600 layout is
unchanged. `MemoryLineageView` node tone labels now use `text-memory-ink` / `text-warn-ink` on their tint
instead of `text-fg-3`, clearing axe contrast in both themes.

**Live parity coverage (22 detail routes).** The new `services/console/e2e/live-parity-detail.spec.ts`
adds six tests covering the previously uncovered core detail routes using the existing fixture stand-in;
shared parity helpers move to `services/console/e2e/live-parity-helpers.ts` and `live-parity.spec.ts`
keeps its 21 tests (the file LOC stays under the CodeScene threshold). Routes covered:
session detail tabs (conversation, timeline, memories, evidence, raw); memory detail tabs (overview,
history, retrievals, lineage, evidence); agent detail tabs (sessions, memories, directive, configuration);
loaded directive detail with its five pinned tabs and `?tab=usage` URL; evidence deliveries and erasure
receipt; explore trace detail plus the four policy preview detail routes. Each route is checked at 1600
and 390 in both themes with axe, no horizontal overflow at 390, honest live/preview assertions and
`<route>-1600|390-<theme>` captures (88 new PNGs). The deliveries test asserts exact verdict headings to
avoid duplicate text matches.

**Verification.** `pnpm --filter @ibex/console test` passed (103 files, 1184 tests); typecheck passed;
lint had 0 errors (30 existing warnings); `check:surfaces` passed (16 tests). `live-parity.spec.ts`
passed (21 tests, 4.2m), `live-parity-detail.spec.ts` passed (6 tests, 3.8m), `live-d1.spec.ts` passed
(12 tests, 2.0m) and `console-boundaries.spec.ts` passed (37 tests, 5.1m, `--workers=1`; an initial
2-worker run hit a Nuxt dev-compile chunk-load race on three tests, and the single-worker rerun passed
all 37). One `live-parity.spec.ts` run hit a single login-page axe colour-contrast failure; the isolated
rerun and the subsequent full rerun both passed (base helpers unchanged). Evidence:
`engineering/evidence/console-parity/2026-12-31-detail-surfaces/`. No backend, shared-contract,
generated, dependency, token, density, breakpoint, mutation, status or surface-registry changes were
made; no existing pinned assertion was changed.

**Remaining parity work (next):** an exhaustive surface-by-surface demo-vs-Console diff (per the
2026-12-31 operator directive) covering layout/spacing/typography/labels/controls/interactions and the
excluded demo-only site affordances; hand-rolled detail tables still outside `IxDataTable` card reflow
(`CONFORMANCE.md:85`); policy preview detail headers still on the Govern idiom; demo-only interaction
enhancements (turn-step strip, selectable timeline lanes, selected-span inspector, lineage diagram,
"other runs for this agent"). The `Memory record` panel / `Usefulness` drift (`CONFORMANCE.md:97`)
remains an owner decision.

## 16. Console-demo parity (PR 7 — shell and token visual pass)

Operator directive (2026-12-31 20:25): the real Console must look and function like the site
Console demo (`site/app/components/ConsoleDemo.vue`, `site/app/assets/console.css`) minus the
demo-only site affordances (Exit Console, Docs ↗ links, sample-data badge, site anchor hrefs).
This pass changes tokens, shell geometry/chrome and selection styling only; no status, surface
registry, data read, fixture, mutation, generated contract or breakpoint changed.

**Tokens — exact demo palette.** `services/console/app/assets/css/main.css` light `:root` now
matches `site/app/assets/console.css` `[data-theme="light"] .console`: canvas `oklch(0.985 0.003
155)`, nav `0.97 0.004 155`, pure-white surface `1 0 0`, raised `0.965 0.004 155`, overlay white,
line ramp `0.9 / 0.94 / 0.84` at hue 155, fg ramp `0.2 / 0.36 / 0.52 / 0.66` at hue 155, accent ink,
memory `0.52 0.17 300`, ok `0.48 0.10 169`, warn `0.53 0.14 70`, crit `0.55 0.2 25`, info `0.55 0.15
245`, viz-1 `0.62 0.15 245`, and the demo status tints. Dark `.dark` matches the `.console` default
and `site/app/assets/site.css` --paper/--panel: canvas `rgb(19 22 21)`, nav `rgb(16 18 17)`,
surface `rgb(26 29 28)`, raised `rgb(33 37 34)`, overlay `oklch(0.265 0.011 155)`, line-subtle
`rgb(44 48 46)`, line `rgb(55 60 57)`, line-strong `oklch(0.38 0.012 155)`, fg ramp at hue 155, ok
`0.78 0.105 169`, warn `0.83 0.14 85`, crit `0.7 0.18 25`, and info/info-tint aliasing
accent/accent-tint per console.css (memory stays `0.76 0.13 300`). `nuxt.config.ts` light
`theme-color` follows the rendered canvas (`#f8fbf9`; dark stays `#131615`). The token-contrast
gate parses `rgb()` alongside `oklch()` and recomputes every published ratio from the new tokens;
all contrast floors are unchanged.

**Selection/annotation is ink (demo `--ice`).** `--ix-oxide: var(--ix-accent)`,
`--ix-oxide-tint: var(--ix-raised)` and `--ix-signal: var(--ix-accent)` in both themes. Selected
rows/cards and the active sidebar item paint `--ix-raised` with a `3px` ink inset edge (was oxide
tint + 2px marker); chart markers keep `var(--ix-oxide)` and therefore draw in ink, matching the
demo's ink markers. The warm/oxide contract test is now the demo-palette/ink-signal contract.

**Typography and focus.** Base body is 14px/1.5; `:focus-visible` is `2px solid var(--ix-accent)`
with `outline-offset: -2px`; `.ix-page-title`/`.ix-title` are 22px, line-height 1.3,
letter-spacing `-0.035em`; base `h2` 16px/-0.02em, `h3` 15px/550, `p` bottom margin 18px.

**Shell geometry and chrome.** `--ix-sidebar-width` is 12.5rem (200px), `--ix-top-bar-height`
3.5rem (56px), `--ix-page-gutter`/`--ix-top-bar-gutter` 1.25rem (20px); the page frame pads
14px/20px. The page footer and `--ix-footer-height` token are removed, as is the sidebar footer
(Local · provisional and the Documentation / Status & evidence external links) because the demo
has no footer and those site links are excluded. Sidebar: nav surface, 12px 10px padding, 13px
links with 6px 10px padding, 5px radius, 10px gap, 30×34 logo mark, 16px/620/-0.035em brand text,
group labels padded 17px 10px 5px, active item raised + 3px ink inset. Header: min-height 56px,
padding 8px 20px, 13px type, slash-separated `Group / Page / Object / Tab` trail in fg-2 with
`aria-current="page"` on the terminal crumb; the theme trigger is 36×36, radius 7, 19px icon.

**Remaining intentional divergences.** Preview pills and the illustrative `PreviewBanner` stay
(honesty labels; removing them is an owner/contract decision). Header honesty controls stay
(Content mode, Time range, Live tail, org/session menu) and the command field opens the real
`CommandMenu` rather than a sample search; the theme control stays the three-way
system/light/dark menu. Sidebar content keeps the Console grouping (Audit log under
Lifecycle/Evidence, Data coverage under Operate, "Platform tier" collapsible group with persisted
state) rather than the demo's "Operations preview" toggle. Breadcrumbs keep the richer Console
trail (parent/object/tab). Breakpoints remain board 94's 640/834/1280/1440/1536 values and the
rail/overlay drawings pending the next responsive pass; the demo's 1240/1000/720/520 thresholds
are not adopted here.

**Verification.** `pnpm --filter @ibex/console test` passed (103 files, 1184 tests); typecheck
passed; lint had 0 errors (30 existing warnings); `check:surfaces` passed (16 tests).
`live-parity.spec.ts` passed (21 tests, 4.0m), `live-parity-detail.spec.ts` passed (6 tests, 4.0m),
`live-d1.spec.ts` passed (12 tests, 2.1m) and `console-boundaries.spec.ts` passed (37 tests, 5.1m,
`--workers=1`). Two earlier full `live-parity.spec.ts` runs hit a Chromium `Page crashed` on the
login test's seventh navigation (not a failed assertion); isolated and subsequent full runs
passed. Evidence: `engineering/evidence/console-parity/2026-12-31-shell-demo-palette/`.

## 17. Console-demo parity (PR 8 — detail/demo detail pass)

Operator directive (2026-12-31 20:25): the real Console must match the site demo console
(`site/app/components/*`, `site/app/assets/console.css`) minus the excluded site-only affordances. This pass is
surface-scoped; no status, surface registry, data read, fixture, mutation, generated contract, token or breakpoint
changed.

**Session conversation turn-step strip.** `SessionConversationView.vue` now renders the demo's `.turn-steps` grid
above the transcript, additively beside the existing Show/Search/Jump/Transcript markup and tabpanel role. Each
button carries `aria-label="Jump to exchange n"`, `aria-pressed` for the selected turn, `<b>T{n}</b>` and the
operation label; clicking clears the find filter, selects the turn and scrolls to it, as in the demo. The demo's
`operation` string is not in the transcript contract, so the label is derived by a new pure helper
`turnStepLabel()` (`session-detail.ts`) from the turn's first tool call name (split at ` · ` like the demo), falling
back to `Message` when the turn has no tool. The strip renders nothing when `turns` is empty. Active styling uses the
PR 7 raised surface with a 3px ink inset edge; the demo's own `.turn-steps` geometry (auto-fit 140px grid, 36px
buttons, 12px type) is kept.

**Memory detail tab label.** `MEMORY_TABS`' `overview` tab now reads **Summary** (matching the demo memory tabs
Summary, Retrievals, Lineage, Evidence); its `id`, route and hrefs are unchanged, and the `[memoryId].vue` title
fallback follows the label. Tests now pin the visible label.

**Policy preview detail headers and cards.** `PolicyRuleDetailView`, `PolicySnapshotView`, `PolicyCompareView` and
`PolicyResolveView` now use `ConsolePageHeader` with the existing h1 text, back-link text/href, breadcrumb roles,
actions, `PreviewBanner`, About copy and `?tab=` query behaviour intact; `ConsolePageHeader` gained optional
`phase`/`claim` passthroughs (so the policy About disclosures keep the exact existing phase and claim) and an
optional `titleMono` flag for the snapshot-id title. `PolicySnapshotView`'s bespoke lifecycle/changes/facts cards
became `IxPanel`s (the "What changed" heading is preserved), and the remaining raw `bg-surface-1` section cards/
table containers in these four views use the consistent `rounded-lg border border-line-subtle bg-surface` recipe.
All fixture labels, Govern effect/mode tags, GovernTabBar behaviour and pinned tab labels, keyboard shortcuts and URL
state are unchanged.

**Excluded sample copy.** `auditStatusLine()` in `audit-preview.ts` now reads "Events. The audit stream isn't
connected, so integrity can't be checked yet." (the removed word was `Sample`, a demo-only label); `govern-v2.test.ts`
pins the neutral wording.

**Verification.** `pnpm --filter @ibex/console test` passed (103 files, 1185 tests); typecheck passed; lint had 0
errors (30 existing warnings); `check:surfaces` passed (16 tests). `live-parity-detail.spec.ts` passed (6 tests,
3.9m), `live-parity.spec.ts` passed (22 tests, 3.7m), `live-d1.spec.ts` passed (12 tests, 1.9m) and
`console-boundaries.spec.ts` passed (37 tests, 4.6m, `--workers=1`). To keep the long live-parity run deterministic
locally, the login preview test was split into its desktop and 390 tests; `expectNoAxeViolations` in
`live-parity-helpers.ts` injects axe once per document and settles the 120 ms colour/background transitions
with a temporary transition/animation-off style for the axe pass (restored in `finally`); `waitForBrandMark`
verifies the brand asset through the request context and waits two animation frames on the computed
background URL instead of issuing a new renderer `Image` request on every route. The new turn-step strip is
axe-clean (4.5:1) in both themes at 1600 and 390. No assertion was weakened. Evidence:
`engineering/evidence/console-parity/2026-12-31-detail-demo-interactions/`. No existing pinned assertion was changed
beyond the visible Overview → Summary memory-tab label.

**Intentional/remaining differences.** The Preview pills, `PreviewBanner` and policy preview fixtures stay (honesty
labels and owner/contract decisions). The policy preview detail routes still use the Govern preview primitives
inside the warm page chrome; converting their tabs is follow-up work. The turn-step operation label names the first
tool call where the transcript contract has one, rather than inventing the demo's operation string. Demo-only
enhancements still open: selectable timeline lanes, selected-span inspector, lineage diagram, "other runs for this
agent"; hand-rolled detail tables outside `IxDataTable` card reflow and the `Memory record` / `Usefulness` drift
(`CONFORMANCE.md:97`) remain as recorded above.

## 18. Console-demo parity (PR 9 — memory Lineage map and lifecycle chain)

Operator directive (2026-12-31 20:25): the real Console must match the site demo console
(`site/app/components/MemoryLineage.vue`) minus the excluded site-only affordances. This pass is scoped to the
memory Lineage tab; no route, contract, data read, fixture, surface status, token or breakpoint changed.

**Memory lineage map.** `MemoryLineageView.vue` replaces the horizontal five-card chain with the demo's three-column
map inside an `IxPanel` titled **Memory lineage** (`Origin, changes and use`): a dotted-canvas `.lineage-map` grid of
**Origin** (source-session link to `/sessions/:id` when the served record carries `session_id`; otherwise the honest
"No source session recorded" plus a proposed-contract chip when the proposed events name an origin session, and the
primary `Superseded by` / `Supersedes` link cards), the **Record** centre card (`status · confidence`, short id, category,
tombstoned marker) and **Uses** (served retrieval counter linking to `/memories/:id/retrievals` when the count is
positive, otherwise "No retrievals recorded"). Connector lines follow the demo's CSS; the map collapses to one column
below 1100px, so it has no horizontal scroll region and holds at 390. New pure helpers in `app/lib/memory-detail.ts`
(`memoryLineageRelations`, `memoryLineageOrigin`, `memoryLineageUse`, `memoryLifecycleSteps`) map served fields; the
older `memoryLineageNodes` remains exported for its existing contract test. Supersession links select the first edge
whose `relationship_type` is `supersedes` in each direction and keep an explicit `superseded_by` pointer, so
`contradicts`/other edge types are never labelled as supersession; the lifecycle header no longer carries an
unconditional proposed chip (the conditional proposed-session marker stays beside the value it describes).

**Lifecycle events chain.** A second `IxPanel` titled **Lifecycle events** renders the demo's vertical `ol.chain`: the
source/extraction step (created stamp, source label + confidence, source session link or honest placeholder with the
proposed-session chip, and a `MemoryNotExposedChip` for source turn and extractor), a step per primary supersession
relation linking to the same target as the map, a proposed-supersedes step when the proposed contract names one, and the
current-record step (`<memory id> · <status>`, category title, created/updated stamps). The existing **Merged from**,
**Supersedes / superseded by** and **Related** panels stay below unchanged and carry the full edge detail.

**Intentional remaining differences.** The map and chain show the primary supersession link per direction; the
**Related** panel is the complete edge list (relationship type, confidence, state). The demo's source-message body,
fixed "Preference confirmed" event, sample-turn timeline and retrieval-session cards in the Uses column are demo-only
data the served contract does not carry, so they are replaced by the served counter, the source session and the
not-exposed markers rather than invented. Lineage statuses, preview chips and surface registry are unchanged.

**Verification.** `pnpm --filter @ibex/console test` passed (103 files, 1190 tests); typecheck passed; lint had 0
errors (30 existing warnings); `check:surfaces` passed (16 tests). `live-parity.spec.ts` passed (22 tests),
`live-parity-detail.spec.ts` passed (6 tests), `live-d1.spec.ts` passed (12 tests) and `console-boundaries.spec.ts`
passed (37 tests, `--workers=1`). The lineage route asserts the **Memory lineage** map, its honest origin/uses copy and
the **Lifecycle events** chain at 1600 and 390 in both themes with axe and horizontal-overflow checks. Evidence:
`engineering/evidence/console-parity/2026-12-31-lineage-map/`. No assertion was weakened.

## 19. Console-demo parity (PR 10 — platform preview surfaces and run detail coverage)

Operator directive (2026-12-31 20:25): the eight platform-tier preview routes and the run detail route had no
live-parity coverage (no axe, overflow or screenshots at 1600/390 in both themes). This pass adds that coverage and
fixes the defects it surfaced. No surface availability, tier or status changed; the eight routes remain `preview`.

**Coverage.** `services/console/e2e/live-parity-detail.spec.ts` now drives `/audit`, `/incidents`, `/drift`,
`/budgets`, `/analytics`, `/providers`, `/mcp-tools`, `/access` and `/explore/r/11111111-1111-4111-8111-111111111111`
through the shared `checkParityRoute` loop: 1600px and 390px, light and dark themes, axe (wcag2a/aa, 21aa, 22aa),
no horizontal overflow at 390, and parity captures named `preview-<surface>-{1600,390}-{light,dark}` plus
`explore-run-{1600,390}-{light,dark}` (36 PNGs when `IBEX_PARITY_SCREENSHOT_DIR` is set). Each preview route asserts
its level-1 heading (the surface label: **Audit log**, **Incidents**, **Drift**, **Budgets**, **Analytics**,
**Providers**, **MCP tools**, **Access**), the persistent `Illustrative preview` banner with the honest copy
("*<label>* is a design preview. No live operator data is rendered and no contract is claimed. Platform tier: this
surface is not part of the memory/context console."), and no `data-tone="unavailable"` verdict. The run route asserts
its live `Run <id>` heading, the served `trace-live-1` trace, no `Illustrative preview` banner and no unavailable
verdict. The spec seeds one context and opens a fresh page per route; a single long-lived renderer accumulated the
Nuxt dev module graph across nine reloads and crashed (`ERR_INSUFFICIENT_RESOURCES`/target closed), which was test
infrastructure, not a product assertion. The same fresh-page-per-route isolation was applied to the existing routes
in this spec; every assertion is unchanged.

**Intentional difference from the demo.** These eight platform surfaces stay dedicated preview views with their own
board layouts, persistent `PreviewBanner` and illustrative labels rather than the demo's generic `FixtureList`. That
remains an intentional difference from the site demo console; no status, tier or surface registry entry changed.

**Fix surfaced by the coverage.** `IxQueryBar`'s trailing `.ix-query-actions` was `flex: none` with no wrap, so the
Analytics query bar's range/group selects and actions pushed `main` to 546px at a 390px viewport (client 375).
`.ix-query-actions` now allows shrinking and wrapping (`flex: 0 1 auto; min-width: 0; max-width: 100%; flex-wrap:
wrap`), keeping the controls inside the bar. No axe violations or missing headings/landmarks surfaced on the nine
routes; no exclusions or assertion relaxations were added.

**Verification.** `pnpm --filter @ibex/console test` passed (103 files, 1190 tests); typecheck passed; lint had 0
errors (30 existing warnings); `check:surfaces` passed (16 tests). `live-parity-detail.spec.ts` passed (7 tests),
`live-parity.spec.ts` passed (22 tests), `live-d1.spec.ts` passed (12 tests) and `console-boundaries.spec.ts` passed
(37 tests, `--workers=1`). Evidence: `engineering/evidence/console-parity/2026-12-31-preview-surfaces/`.

## 20. Console-demo parity (PR 11 — selectable Timeline turn lanes)

Operator directive (2026-12-31 20:25): the session Timeline tab's "Turns as lanes" matrix rendered turn columns as
static headers, while the site demo's `TurnTimeline.vue` makes each turn selectable. This pass brings the live matrix
to the same interaction without a route, contract, data or fixture change. No surface availability, tier or status
changed; the proposed/missing markers stay.

**Change.** `services/console/app/components/console/session/detail/SessionTimelineView.vue` now keeps a selected
turn-column state defaulting to the first column. Each turn header is a real `<button type="button">` with
`aria-pressed` (and `data-selected="true"` on the selected one) whose accessible name carries the visible `Turn N`
label plus the turn time; clicking selects that column. The lane matrix reflects the selection with
`data-selected="true"` on the selected column's cells, using the existing demo/token selection treatment (`bg-raised`,
`ring-line-strong`, and the ink-accent inset edge `--ix-oxide`, the same pattern as the Transcript turn-steps and the
catalogue tables). Missing cells keep their "not exposed" marker and, when selected, step up from `text-fg-3` to
`text-fg-2` on `bg-raised` so contrast stays ≥ 4.5:1 in both themes. The panel now carries the demo copy
`Select a turn to inspect its context and response.` as an intro line under the panel title; existing headings, roles,
the focusable scroll region (`Turns as lanes, scrollable`), grid geometry and responsiveness are unchanged, and the
buttons are keyboard-focusable with a visible accent focus ring. The 390px viewport still holds with no horizontal
overflow.

**Coverage.** `services/console/e2e/live-parity-detail.spec.ts` now calls `verifySelectableTurnLanes` on the session
timeline route in the shared parity loop: it asserts the intro copy, the scrollable region, the selectable turn
buttons by role and accessible name (`Turn 1` / `Turn N`), `aria-pressed="true"` on the default first column with
exactly one pressed button, `data-selected="true"` cells belonging to the selected turn's `data-turn`, and — when the
fixture has more than one turn — that clicking another column moves `aria-pressed` and `data-selected` to it before
restoring the default for the 390 pass. All existing assertions and the axe (wcag2a/aa, 21aa, 22aa) and overflow
checks are unchanged; no exclusions or relaxed assertions were added.

**Intentional differences from the demo.** The Console lane matrix remains a stage-row grid built from the proposed
conversation contract rather than the demo's per-turn card buttons, and still names the three lane values no proposed
contract carries (`LANE_MISSING_FIELDS`) under the matrix instead of estimating them. Selection highlights the lane
column in place; it does not swap a separate context/response inspector panel, since the served/proposed contracts
have no per-turn inspector payload beyond what the lanes already show. The "Turn requests" table stays a separate
table with its own run links.

**Verification.** `pnpm --filter @ibex/console test` passed (103 files, 1190 tests); typecheck passed; lint had 0
errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests). `live-parity-detail.spec.ts` passed (7
tests), `live-parity.spec.ts` passed (22 tests), `live-d1.spec.ts` passed (12 tests) and
`console-boundaries.spec.ts` passed (37 tests, `--workers=1`). No renderer crash/retry was needed in these runs.

Evidence: `engineering/evidence/console-parity/2026-12-31-timeline-lanes/`.

Evidence: `engineering/evidence/console-parity/2026-12-31-timeline-lanes/`.

## 21. Console-demo parity (PR 12 — browser-local Compact display preference)

Operator directive (2026-12-31 20:25): the site demo console has a working **Compact display** checkbox
(`site/app/components/ConsoleDemo.vue`), persisted by `BrowserPreferences.vue` under localStorage key
`ibex-density` (`compact`/`comfortable`), while the real Console's Settings Display panel rendered
`Density: Compact` as a static chip. This pass adds the browser-local preference without a server write and without
changing any route, contract, data read, fixture, surface status/tier or breakpoint.

**Preference.** `services/console/app/lib/display-density.ts` holds the pure helpers (`DISPLAY_DENSITY_STORAGE_KEY =
"ibex-density"`, `parseDisplayDensity`, `displayDensityForCompact`, default `comfortable`).
`services/console/app/composables/useCompactDisplay.ts` exposes the shared reactive `compact` state with
`setCompact`, `toggleCompact`, `setDensity` and `hydrateCompactDisplay`: it writes the same localStorage key as the
demo and toggles the `compact` class on `document.documentElement`. It is SSR-safe — no `window` or `localStorage`
is touched at import or on the server, and the state starts `comfortable` until `layouts/default.vue` calls
`hydrateCompactDisplay()` on mount (before flipping the hydration marker), so the preference applies on every page
and survives reload.

**Settings Display.** `SettingsDisplay.vue` renders the `Density` row as a real labelled checkbox **Compact display**
(`<input type="checkbox">`, checked iff compact) instead of static chips; the remaining rows stay read-only chips.
`SettingsView.vue` wires it from `useCompactDisplay`. The Settings view/component comments now state that this is a
browser-local presentation preference, not a data write, so the write-boundary read-only copy remains true for data
routes. `settingsDisplayRows` keeps returning the `Density` row for its existing contract test.

**Density effect.** `services/console/app/assets/css/main.css` scopes compact overrides under `html.compact`:
`--ix-table-row-height: 2rem`, `--ix-table-header-height: 1.75rem`, `--ix-panel-header-height: 2.5rem`,
`--ix-tab-height: 2.125rem`. Colours are unchanged, so contrast/axe results and the 390 layout are unaffected.

**Intentional differences from the demo.** The site-only `BrowserPreferences` consent panel (privacy/storage
affordance for the public demo) is not reproduced in the Console: this preference writes directly to localStorage
with a blocked-storage fallback, and no consent flow is added. All data routes remain read-only; the Settings data
rows remain labelled illustrative previews. No surface status, tier or route changed.

**Coverage.** A focused test in `services/console/e2e/live-parity-detail.spec.ts` loads `/settings?section=display` at
1600, asserts the checkbox starts unchecked with no `compact` class and the comfortable token, checks it and asserts
`html.compact`, the compact token, localStorage `compact`, both themes axe-clean, persistence across
`page.reload()`, no horizontal overflow and axe-clean at 390 in both themes, then unchecks and asserts the class is
removed, the comfortable token is restored and storage reads `comfortable` (no state left for later tests). A unit
test (`services/console/tests/display-density.test.ts`) covers the pure parsing/default helpers; no assertion in any
existing spec was weakened.

**Verification.** `pnpm --filter @ibex/console test` passed (104 files, 1193 tests); typecheck passed; lint had 0
errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests). `live-parity.spec.ts` passed (22 tests),
`live-parity-detail.spec.ts` passed (8 tests) after one retry — the first run's only failure was a `socket hang up`
fetching `/brand/ibex-mark-light.png` in the pre-existing platform-preview test, not an assertion and not tied to
this change; `live-d1.spec.ts` passed (12 tests) and `console-boundaries.spec.ts` passed (37 tests, `--workers=1`).

Evidence: `engineering/evidence/console-parity/2026-12-31-compact-display/`.

## 22. Console-demo parity (PR 13 — live core detail tables on `IxDataTable`)

Operator directive (2027-01-01): close the remaining parity gap recorded in §6 item 2 — hand-rolled detail tables
outside `IxDataTable` did not reflow to cards at the compact/mobile width. This pass converts the four live core
detail record tables to `IxDataTable`, whose existing table/card renderer and focusable scroll region are the standard
(PR 5 did this for `PolicyCatalogueTable`). No route, contract, data read, fixture, surface status/tier or breakpoint
changed.

**Changes.**

- `services/console/app/components/console/memory/detail/MemoryRetrievalsView.vue` — the seven-column Retrievals
  table is now an `IxDataTable` (`density="tall"` for the two-line session cell): same columns, widths, right alignment,
  monospace cells, `MemoryNotExposedChip` markers, accessible label and `No retrievals match these filters` empty
  state. The hand-rolled scroll wrapper and its scoped table CSS are removed; `IxDataTable` owns the scroll region.
- `services/console/app/components/console/agent/detail/AgentBehaviorView.vue` — Recent sessions is an
  `IxDataTable`: same five columns, session link, mono external id, status label, right-aligned turns and latency.
- `services/console/app/components/console/agent/detail/AgentDirectiveDetail.vue` — Versions is an `IxDataTable`:
  same six columns, `IxBadge` state, mono version/published/sessions, `SessionNotExposedChip` change note and p95.
- `services/console/app/pages/explore/t/[traceId].vue` — Runs in this trace is an `IxDataTable` with the same eight
  columns, `IxTierMark`, run link, status/error code, completeness/publication pair, freshness, duration, started and
  chevron. Row selection/open moves from `useTriageTable` to `IxDataTable`'s `selectable` grid (`selected-key`,
  `open`, `escape`); page-wide `j`/`k`/`Enter` remain via `useGovernShortcuts` with a guard that defers to the grid
  while it has focus, and a list click still opens the run as the previous triage row did. The previous `data-edge`
  marker is carried as `row-tone` (`crit`/`warn`).
- `services/console/app/components/ix/IxDataTable.vue` — the `<table role="grid">` now also carries
  `:aria-label="label"` alongside its sr-only caption, so the table and card shapes expose the same accessible grid
  name.
- `services/console/e2e/live-parity-detail.spec.ts` — `expectListShape` asserts, at 1600, that the accessible grid is
  the `IxDataTable` table with its column header and no card list, and at 390 that the grid is the card list with
  rows/field labels and no table. It runs for `/agents/:id` (recent sessions, added to the agent detail routes),
  `/agents/:id/directive` (versions) and `/explore/t/:traceId` (runs in trace, whose old `getByRole("table")` locator
  became the grid name). All existing axe/overflow/content assertions remain. The memory Retrievals route's live
  fixture id is UUID-shaped while the proposed retrieval fixture names `mem_d2f79fa2`, so that route renders the
  labelled not-exposed path rather than rows; its conversion shares the same primitive and is covered by typecheck
  and the existing not-found/unavailable assertions.

**Intentional differences.** Table cells adopt `IxDataTable`'s standard density, padding and sticky header; cards
lead with the first column (`Session that used it`, `Session`, `Version`, `Certification`) and render the remaining
columns as `label: value` pairs. No column, value, chip, link or not-exposed marker was dropped or invented.

**Remaining hand-rolled detail tables (follow-up).** Explore run panels (`ExploreRunToolsPanel`,
`ExploreRunAssemblyPanel`) and the policy preview snapshot/rule/resolve tables (`PolicySnapshotView`,
`PolicyRuleDetailView`/`PolicyRuleFiresTab`, `PolicyResolveView`) are still plain tables; so are the policy list tabs
and the Explore run list (`PolicyRulesTab`, `PolicyDecisionsTab`, `PolicySnapshotsTab`, `ExploreRunTable`) and the
drift/audit/integrity tables. They are outside the live core detail routes this pass targeted.

**Verification.** `pnpm --filter @ibex/console test` passed (105 files, 1198 tests); typecheck passed; lint had 0
errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests). `live-parity-detail.spec.ts` passed
(8 tests), `live-parity.spec.ts` passed (22 tests), `live-d1.spec.ts` passed (12 tests) and
`console-boundaries.spec.ts` passed (37 tests, `--workers=1`). No renderer crash/retry was needed in these runs.

Evidence: `engineering/evidence/console-parity/2026-12-31-detail-cards/`.

## 23. Console-demo parity (PR 14 — explore-run and policy-preview detail tables on `IxDataTable`)

Operator directive (2027-01-01): continue the §22 pass over the remaining hand-rolled detail tables — the
explore-run evidence panels and the policy preview snapshot/rule/resolve tables — so every record list uses the same
`IxDataTable` desktop table and 390 card reflow with one focusable scroll region. No route, contract, fixture, surface
status/tier or breakpoint changed.

**Changes.**

- `services/console/app/components/console/explore/run/ExploreRunToolsPanel.vue` — the six-column Tool calls table is
  now an `IxDataTable` (`label="Tool calls table"`): same Tool, Status, Error, Started, Ended and right-aligned
  Duration columns, mono cells, crit/neutral status and error colouring, and unchanged `No tool calls recorded` /
  `GovernPendingData` states. The manual `tabindex`/`role="region"` scroll wrapper is removed; `IxDataTable` owns the
  scroll region.
- `services/console/app/components/console/explore/run/ExploreRunAssemblyPanel.vue` — both record tables converted:
  Assembly stage timings (`Stage`, right-aligned `Recorded`, right-aligned `Share of reported total`, stage meaning
  titles and the `Stages summed` / reported total line) and Retrieval candidates (`Memory id`, `Retrieved at`,
  `Final rank`, `Movement`, `Category`, `Tokens`, `Exclusion`, `Score` with the existing colour mapping, titles and
  `GovernCopyId` cells). The stage-timings `<tfoot>` summary row is the list's final row so it renders in both table
  and card shapes; no value or column was dropped. The manual scroll wrappers are removed.
- `services/console/app/components/console/explore/run/RunRecallPanel.vue` — the eight-column Recall explainability
  table is an `IxDataTable` with the same column widths, right-aligned Tokens, memory link, composite score bar
  (scoped bar CSS kept), `IxBadge` outcome and `Why`; cards lead with the memory link (`title-key="memory"`). The
  `IxNotExposed` empty state and footer are unchanged.
- `services/console/app/components/console/policy/snapshot/PolicySnapshotView.vue` — Rules in this snapshot (six
  columns, `GovernEffectTag`, `GovernModeTag`, `GovernEmptyValue` for missing fire counts, sr-only `Open` header and
  chevron link) and Runs in this snapshot (six columns, relative time with full stamp title, run id, two-line agent,
  rule link, `GovernDecisionPill`, warn-coloured partial provenance) are `IxDataTable`s. The `v-if` empty state for
  runs is preserved.
- `services/console/app/components/console/policy/detail/tabs/PolicyRuleFiresTab.vue` — Runs that fired this rule
  (seven columns, run link plus summary, two-line agent, decision pill, certified/sampled evidence icons or
  `GovernEmptyValue`, partial/complete provenance and the `Open run` link) is an `IxDataTable`; the existing
  `GovernEmptyState` for an empty filter result is preserved.
- `services/console/app/components/console/policy/resolve/PolicyResolveView.vue` — both Resolved rules and Rules in
  force at the chosen time (six columns: right-aligned `#` and `Rev`, rule link plus id, effect/mode tags and the
  status pill) are `IxDataTable`s, with the same `statusLabel` / `Not evaluated` distinction and headings.

**Intentional differences.** Cells adopt `IxDataTable`'s standard sticky header, density and padding; manual
`role="region"`/`tabindex` wrappers are deleted because the primitive's scroll region carries the same
`"<label>, scrollable"` name. Cards lead with the record identity column (`Rule`, `Run`, `Memory`, `Stage`, `Tool`).
The stage-timings footer moves from `<tfoot>` to the list's last row, and responsive-hidden columns from the old
tables are ordinary columns in both shapes (the table shape only exists at ≥1280, where those columns were already
shown; cards now carry them as labelled fields). No column, link, badge, chip, empty state or tone was removed.

**Tests.** `checkParityRoute` also asserts no horizontal overflow at the desktop 1600 width (not only 390).
`services/console/e2e/live-parity-detail.spec.ts` extends the policy preview routes with the Fires, Runs-in-
snapshot, Rules-in-snapshot, Resolved-rules and Rules-in-force tabs/instances and asserts the `IxDataTable` shape at
1600 (table grid, column header, no card list) and at 390 (card list, field label, no table) through the existing
`expectListShape`. A new case loads the development demo run whose fixture carries assembly stages, opens the Assembly
tab and asserts the same table/card reflow plus the `Stages summed` row. The parity fixture's org A gains a dedicated
recorded-tool-call run (`…1112`) whose Tools tab renders two rows, and a second case loads it at 390 and 360, asserts
the card-list shape, the `Started`/`Ended` stamp values stay inside their card and the viewport (no clipping, no
horizontal overflow) and is axe-clean in both themes at both widths. `services/console/e2e/console-boundaries.spec.ts`
updates the Fires table locator from `table` to the `IxDataTable` `grid` role. No assertion was weakened and no axe
exclusion was added.

**Remaining hand-rolled tables (outside this target).** The policy list tabs and tables (`PolicyCatalogueTable`,
`PolicyRulesTable`, `PolicyRulesTab`, `PolicyDecisionsTab`, `PolicySnapshotsTab`), the Explore run list
(`ExploreRunTable`), the drift/audit/integrity tables (`DriftSignalView`, `DriftMetricsTable`, `DriftBaselinesView`,
`DriftBaselineView`, `DriftMonitorsView`, `AuditIntegrityView`), plus the remaining list and chart-data tables
(`MemoryTable`, `SessionTable`, `AgentListView`, `SessionMemoriesView`, `AccessView`, `GovernDiffView`,
`OverviewRunsPanel`, `OverviewChartData`, `GovernBandChart`) are still plain tables.

**Verification.** `pnpm --filter @ibex/console test` passed (106 files, 1203 tests); typecheck passed; lint had 0
errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests). `live-parity-detail.spec.ts` passed
(10 tests, 5.4m) — an earlier run timed out waiting for hydration on the first (session detail) test during cold
dev-server start, not an assertion failure and not tied to this change; the retry passed all tests. `console-boundaries.spec.ts` passed (37 tests, `--workers=1`) with the updated Fires grid locator;
builder runs of `live-parity.spec.ts` (22 tests) and `live-d1.spec.ts` (12 tests) also passed.

Review fixes (CodeRabbit): the assembly row builder moved to `app/lib/explore-assembly.ts` with unit tests for
missing data, a stage sum differing from an independent `total_ms`, a missing reported total and the summary row's
final position; `ExploreRunToolsPanel` lets the Started/Ended stamps wrap in compact cards instead of clipping at
390; `IxDataTable` right-aligns `align: "right"` headers explicitly (`thead th.ix-align-right`), asserted on the
converted tables' numeric headers in `live-parity-detail.spec.ts`.

Evidence: `engineering/evidence/console-parity/2027-01-01-policy-explore-tables/`.

## 24. Console-demo parity (PR 15 — live core list tables on `IxDataTable`)

Operator directive (2027-01-01): close the remaining §6 list parity gap for the three live core
list surfaces that still rendered hand-rolled tables with no compact card reflow — `/agents`,
`/explore` and `/` (overview Recent runs). Each now uses `IxDataTable`, so the desktop table
renders at ≥1280 and the standard card list below, with one focusable scroll region owned by the
primitive. No route, contract, data read, fixture, surface status/tier or breakpoint changed.

**Changes.**

- `services/console/app/components/console/agent/list/AgentListView.vue` — the Agents inventory is
  now `IxDataTable` (label `Agent inventory`, `density="tall"`, `title-key="agent"`): every column
  and width, the sr-only Status column, spark cells, mono counters, directive three-way honesty,
  provider/model/last, the Columns menu (filtered `columns` prop), `AgentAvatar`, links, group
  headers (one labelled table per group when grouped, matching `DirectiveTable`), skeleton rows
  and the empty/error verdicts are preserved. Row selection/activation uses the grid's
  `selectable`/`selected-key`/`open`/`escape`; page-level `j`/`k`/`Enter` defer to the grid while
  it holds focus. The hand-rolled table, wrapper, bespoke roving tabindex and all `agent-table`
  scoped CSS (including the sticky header) are removed.
- `services/console/app/components/console/explore/ExploreRunTable.vue` — Runs in this organization
  is `IxDataTable` (label `Runs in this organization`, `title-key="trace"`): same columns, widths,
  right-aligned Recall/Tools headers, mono trace/duration/At cells, duration bar, status dot,
  evidence badge, not-exposed dashes with their titles, group headers, skeleton rows and loading
  state are preserved. Selection/open/escape use the grid; the Explore page owns the preview-open
  and navigation intent and its `j`/`k`/`Enter` defer to the grid while focused. The manual scroll
  wrapper, sticky/pinned status/trace column CSS, bespoke roving tabindex and table CSS are
  removed (the pinned status/trace columns are the intentional difference below).
- `services/console/app/components/console/overview/OverviewRunsPanel.vue` — Recent runs is
  `IxDataTable` (label `Recent runs`, `title-key="trace"`): same six columns/widths, run links,
  agent label/title, status dot and label, duration, evidence badge, timestamp title, skeleton
  rows and `No runs were returned` empty text are preserved. The error/refusal branch and panel
  header/actions are unchanged. The manual `ix-scroll` wrapper and `recent-table` CSS are removed.
- `services/console/app/lib/ix-table.ts` — `isRowControlTarget` now requires the matched control to
  be nested *inside* the row. The grid's own focusable `<table tabindex="0">` is an ancestor of
  every row and matched the generic `[tabindex]:not([data-key])` clause, so the table shape
  swallowed every row key (Enter/j/k/Escape) that originated on a row or cell. Regression case
  added to `services/console/tests/ix-table.test.ts`.
- `services/console/e2e/live-parity-helpers.ts` — `expectedListShape`/`expectListShape` moved here
  from `live-parity-detail.spec.ts` (same assertions) and are imported by both detail and
  live-parity specs.
- `services/console/e2e/live-parity.spec.ts` — list-shape assertions added inside the existing
  overview, explore and agents tests at 1600 (grid TABLE, expected column header, no
  `.ix-card-list`) and 390 (grid DIV `.ix-card-list`, field label, no `table.ix-data-table`), with
  the routes' existing both-theme axe and overflow checks unchanged. Locators for the converted
  rows moved from `[data-agent-row]`/`[data-run-row]` to the grid row's `data-key` (and the agents
  columns menu/grid-role checks remain). `live-d1.spec.ts` and
  `real-clean-browser-journey.spec.ts` use the same `data-key`/grid locators.
- No assertion was weakened and no axe exclusion was added.

**Intentional differences.** Cells adopt `IxDataTable`'s standard sticky header, padding, density
and horizontal scroll region (with the named `"<label>, scrollable"` section). The accessible list
names are `Agent inventory`, `Runs in this organization` and `Recent runs` (the old long captions'
explanatory prose is not duplicated as a label). Cards lead with the identity column (`Agent`,
`Trace`) and render every other column as a `label: value` field. Explore's status and trace
columns are no longer pinned on horizontal scroll (the primitive's standard scroll region
supersedes that bespoke CSS); Explore cards show all optional columns as labelled fields because
the table shape only exists at ≥1280 where they were already shown. Agent grouping renders one
labelled grid per group instead of one table with `<tr>` group headers, because a group header
inside an ARIA grid would break column semantics.

**Remaining hand-rolled tables (follow-up, unchanged in this pass).** Policy list tabs and tables
(`PolicyRulesTab`, `PolicyDecisionsTab`, `PolicySnapshotsTab`), the drift/audit/access tables
(`DriftSignalView`, `DriftMetricsTable`, `DriftBaselinesView`, `DriftBaselineView`,
`DriftMonitorsView`, `AuditIntegrityView`, `AccessView`), and the remaining chart-data tables
(`OverviewChartData`, `GovernBandChart`) are still plain tables and outside this target.

**Verification.** `pnpm --filter @ibex/console test` passed (106 files, 1204 tests); typecheck
passed; lint had 0 errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests).
`live-parity.spec.ts` passed (22 tests, 3.6m — one earlier run failed the agents list Enter
assertion on the `isRowControlTarget` table-ancestor defect fixed above; the rerun passed all 22),
`live-parity-detail.spec.ts` passed (10 tests, 5.3m), `console-boundaries.spec.ts` passed (37
tests, 4.6m, `--workers=1`) and `auth-affordance.spec.ts` passed (4 tests, 42s). No renderer
crash/retry was needed beyond that assertion fix.

**Review fixes.** `IxDataTable` now handles Space on a focused row (selects it, so the Agents preview opens) while leaving Space on nested controls native, and its row/card click and double-click handlers ignore interactive descendants so an agent link navigates without also selecting/opening the row. Keyboard planning moved into `app/lib/ix-table.ts` (`gridKeyIntent`, `nextGridIndex`, `planGridKey`): an opt-in `yield-at-ends` prop lets the Explore per-group grids release a clamped `j`/`k` without `preventDefault()`, so the Explore page's flattened-row handler (and `useGovernShortcuts`) handles the move across group boundaries and on the table scroll stop; other tables keep clamp/wrap semantics. Grouped Explore navigation is covered by a test-only two-row fixture toggle (`/__test/grouped-traces`, cleared on reset) and a new live-parity case. Tables with declared column widths now use `table-layout: fixed` (`cssColumnWidth` ignores `auto`/`1fr` hints) so long cells truncate within their column; the three live lists restore their old minimum widths (`78rem` Agents, `74rem` Explore, `46rem` Recent runs) so fixed columns never collapse the flexible identity column, while tables declaring no widths keep content-based auto layout. The live-parity list tests assert each converted list's total row count (table `tbody tr` / card `.ix-card`), the agents test checks the preview opens on Space and that a long value does not widen the table, and the unit suite covers the keyboard plans, control-descendant classification and column-width helper.

**Verification after review fixes.** `pnpm --filter @ibex/console test` passed (106 files, 1214 tests); typecheck passed; lint had 0 errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests). `live-parity.spec.ts` passed (23 tests, 3.7m), `live-parity-detail.spec.ts` passed (10 tests, 5.7m), `console-boundaries.spec.ts` passed (37 tests, 4.8m, `--workers=1`) and `auth-affordance.spec.ts` passed (4 tests, 31.4s). No renderer crash or retry was needed in the final runs.

**Follow-up review fixes (CodeRabbit round 2).**

- **Grouped Agents keyboard parity.** `AgentListView` now opts into the shared `yield-at-ends` behaviour and uses the same page-level handler as Explore: `nextFlatRowId` (in `app/lib/ix-table.ts`, now shared by both views) moves over the flattened shown rows and `focusSelectedRow` moves DOM focus when the reader was inside `.ix-list-root`. Grouped `j`/`k` cross provider groups and work from the grid's table scroll stop; Enter from the scroll stop opens the flattened selection. A test-only `/__test/grouped-agents` fixture (three agents across anthropic/openai) plus a new live-parity case covers cross-group `j`/`k`/Enter and the `g`-chord cancellation on a grid-handled key.
- **Shortcut chord reset.** `useGovernShortcuts` calls `cancelChord()` before returning on `event.defaultPrevented`, so `g`, a grid-handled `j` and then `a` no longer leaves the chord armed and open `/audit`.
- **Decorative skeleton rows.** `IxDataTable` gains `decorative-rows`: loading skeleton rows stay visually rendered but carry `aria-hidden="true"`, drop the row tabindex/selection attributes and no longer contribute to card `aria-rowcount` (the grid is `aria-busy` while loading). All five callers that feed placeholder rows (`ExploreRunTable`, `OverviewRunsPanel`, `AgentListView`, `DirectiveTable`, `CoverageTable`) opt in.
- **Column widths.** `ExploreRunTable` widens the status, duration, recall, tools and `At` columns (mono `HH:mm UTC` now fits with the shared cell padding); `OverviewRunsPanel` widens `Duration` (for `Not recorded`), `Evidence` and `At`; `AgentListView` widens the sr-only status column and `Last` (for relative labels such as `Age not measured`), with `min-width` raised to `83rem` so the flexible Agent column keeps its share.
- **Fixed-layout minimum width.** `minimumTableWidth` in `app/lib/ix-table.ts` adds a floor for every undeclared column and emits a CSS `min-width` (combined with any caller `min-width` via `max()`). Undeclared columns are no longer evicted to 0 when declared widths meet or exceed the track; the run recall table (`Composite score`, the undeclared column) scrolls inside its panel at 1280 and keeps its column at 1600. `RunRecallPanel` also widens `Tokens` and `Outcome`; a test-only `/__test/recall-candidates` fixture and a live-parity detail case assert no clipped cell and a non-zero `Composite score` column at 1280 and 1600.
- **Card field-label assertion.** `expectListShape`'s option is now `cardLabel`: it asserts an exact `.ix-card-label` element instead of matching the whole card's text, so removing the `Agent` label from a card fails even when the value says `Support Agent`. Callers keep the same field names.
- **Verification after follow-up fixes.** `pnpm --filter @ibex/console test` passed (106 files, 1219 tests); typecheck passed; lint had 0 errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests). `live-parity.spec.ts` passed (24 tests, 3.8m), `live-parity-detail.spec.ts` passed (11 tests, 5.4m), `console-boundaries.spec.ts` passed (37 tests, 4.5m, `--workers=1`) and `auth-affordance.spec.ts` passed (4 tests, 30.5s). No test assertion was weakened and no axe exclusion was added.

**Follow-up review fixes (CodeRabbit round 3).**

- **Focused row after Escape.** `IxDataTable` now resolves the current row from the key event target's enclosing `[data-key]` via `focusedRowIndex` (`app/lib/ix-table.ts`), falling back to the selection's `activeIndex` only when focus is outside a row (for example the table scroll stop). Escape still clears the visible selection, but subsequent Space/Enter/j/k act on the row that still has DOM focus instead of the fallback first row. Unit tests cover the helper and the Space/Enter/j/k plans after a clear; the grouped Agents live-parity case focuses a row, presses Escape then Space, and asserts that row's preview opens.
- **Directives cross-group navigation.** `DirectiveTable` opts into `yield-at-ends`, and `DirectiveListView.move()` shares `nextFlatRowId` over the flattened shown rows plus `focusSelectedRow`, so grouped Directives crosses state/injection/agent groups on j/k and moves DOM focus to the destination row despite the `defaultPrevented` shortcut guard. Sessions and Memories use their own tables that do not `preventDefault()` j/k, so they are unaffected. A test-only `/__test/grouped-directives` fixture (two directives across states, cleared on reset) backs a new live-parity case at 1600.
- **Verification after round 3.** `pnpm --filter @ibex/console test` passed (106 files, 1221 tests); typecheck passed; lint had 0 errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests). `live-parity.spec.ts` passed (25 tests, 4.0m), `live-parity-detail.spec.ts` passed (11 tests, 5.5m), `console-boundaries.spec.ts` passed (37 tests, 4.6m, `--workers=1`) and `auth-affordance.spec.ts` passed (4 tests, 29.2s). No renderer retry was needed; no assertion was weakened and no axe exclusion was added.

**Follow-up review fixes (CodeRabbit round 4).**

- **Page-level move starts from the focused row.** `currentListRowId` in `app/lib/ix-table.ts` resolves the row id from `document.activeElement`'s enclosing `[data-key]` when focus is inside `.ix-list-root`, falling back to the selected id when focus is outside the list or on the table scroll stop. `DirectiveListView.move()` (and `ExploreView.move()` / `AgentListView.move()` for the same grouped yield-at-ends + Escape path) now start `nextFlatRowId` from that id, so after Escape clears the selection, `j`/`k` move from the focused row rather than the first-row fallback. Unit tests cover focused-row precedence, no focused row, focus outside the list and the scroll stop. The `/__test/grouped-directives` fixture now has two Active rows (`66666666-6666-4666-8666-666666666666`, `…668`) before Inactive `…667`; the grouped Directives live-parity case covers cross-group `j`/`k`, then focus A2 → Escape → `j` to I1 and focus I1 → Escape → `k` to A2 (with the detail route serving the second active id).
- **Screenshot directory documented.** The live-list-tables evidence command now includes `IBEX_PARITY_SCREENSHOT_DIR=/tmp/console-parity-live-lists`; without it `captureParity` returns early and saves no PNGs.
- **Verification after round 4.** `pnpm --filter @ibex/console test` passed (106 files, 1225 tests); typecheck passed; lint had 0 errors (30 existing warnings); `check:surfaces` passed (2 files, 16 tests). `live-parity.spec.ts` passed (25 tests, 3.9m), `live-parity-detail.spec.ts` passed (11 tests, 5.5m), `console-boundaries.spec.ts` passed (37 tests, 4.5m, `--workers=1`) and `auth-affordance.spec.ts` passed (4 tests, 29.6s). No renderer retry was needed; no assertion was weakened and no axe exclusion was added.

Evidence: `engineering/evidence/console-parity/2027-01-01-live-list-tables/`.
