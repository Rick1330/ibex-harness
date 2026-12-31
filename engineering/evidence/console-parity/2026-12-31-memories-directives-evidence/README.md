# Console-demo parity PR 4 — Memories, Directives + Evidence

Date: 2026-12-31
Branch: `feat/console-parity-memories-directives-evidence` (fresh from `origin/main` `2bd4a0f2f`)

## Scope

- **Memories**
  - `MemoryPreviewPanel.vue`: `data-memory-preview`, a served status-explanation line for all six
    statuses (`active`, `superseded`, `merged_into` → `merged`, `archived`, `quarantined`, `deleted`)
    driven only by `row.status`, and an `Extracted from` link to `/sessions/:sessionId` when
    `row.sessionId` is present (plain text with no fabricated session when null).
  - `MemoryOverviewView.vue` / `MemoryEvidenceView.vue`: the served source `session_id` renders as a
    `/sessions/:id` link when present and plain `Not attached` text when null.
  - `MemoryTable.vue` + `LiveMemoryListView.vue`: roving table-row focus/selection (`tabindex` 0 on
    the selected row, `-1` on the rest, `data-selected`, focus selects without opening the drawer,
    click/Space selects the preview, Enter opens the detail, nested link/button guard, focus-visible
    outline). Card view uses the same key intent with the control guard: Enter opens the
    detail and Space selects the preview.
  - Helpers added in `memory-list.ts` (`memoryStatusExplanation`, `memorySessionHref`,
    `memoryRowKeyIntent`, `memoryRowControlTarget`) with unit coverage in `memory-view.test.ts`.
- **Directives**
  - New `DirectiveColumnsMenu.vue` (native fieldset + switch buttons, Escape returns focus, click
    outside closes) wired into `DirectiveListView.vue` panel actions and `DirectiveTable.vue` column
    rendering using the previously unused `DIRECTIVE_OPTIONAL_COLUMNS` / `directiveColumnVisible` /
    `toggleDirectiveColumn`. Both optional columns default on, preserving the 7-column default and
    the honest not-exposed chips.
  - `DirectiveVersionsRail.vue` now renders an explicit `Open directive` link using `directiveHref()`
    with the existing `return` path convention; the list open path uses the same helper.
  - `DirectiveStateBadge.vue` was left untouched (unused; not worth a scope expansion).
- **Evidence**
  - `EvidenceAttentionPanel.vue`: the fixed `w-[22rem] shrink-0` headline becomes `w-full min-w-0
    break-words ... phone:w-[22rem] phone:shrink-0`, removing the narrow-page overflow while keeping
    the old fixed width from the `phone` breakpoint up.
  - `IxDataTable.vue`: the `.ix-table-scroll` wrapper is a named native `<section>` around a
    `role="grid"` table with `tabindex="0"`, so the live Evidence erasure-receipts table is
    keyboard-scrollable and no longer fails `scrollable-region-focusable` under axe. This was
    surfaced by the new live Evidence fixture.
- **Test-only live-stack fixtures** (`e2e/live-stack-parity-fixtures.mjs`, imported by `e2e/live-stack.mjs`)
  - Additive contract-valid fixtures for `/v1/operator/directives` (list + detail with `range`) and
    `/v1/operator/evidence/summary` + `/v1/operator/evidence/deletions`, matched only on those paths,
    live in the extracted parity fixture module.
  - Default `/v1/operator/memories` response is unchanged; a session-filtered query
    (`session_id=<org session>`) returns a two-row page whose rows carry that served session id, so
    the session link and two-row roving selection are exercised without changing default or pinned
    live-d1 responses.
  - Because the Agents page also reads `/v1/operator/directives`, its preview now legitimately shows
    the served pointer (`v2`) instead of `read unavailable`; the live-parity Agents assertion was
    updated to assert the served pointer. No `live-d1.spec.ts` or `console-boundaries.spec.ts`
    assertions changed.
- **Live parity coverage** (`e2e/live-parity.spec.ts`)
  - Memories: status explanation, session link, two-row roving selection, `j`/`k`, focus vs
    Space-drawer at 1280, Enter detail route, 1600/390 light/dark screenshots and axe.
  - Directives: live list row, Columns menu switches including Escape focus return, `Open directive`
    route, 1600/390 light/dark screenshots and axe.
  - Evidence: live summary/deletions render, attention rows, 1600/390 light/dark screenshots, no
    horizontal overflow at 390 and axe.

No backend, shared-contract, generated, dependency, token, density, breakpoint, mutation, status or
surface-registry changes.

## Commands and results

```bash
pnpm --filter @ibex/console test
# Test Files 102 passed (102); Tests 1177 passed (1177)

pnpm --filter @ibex/console typecheck
# exit 0, no errors

pnpm --filter @ibex/console lint
# 0 errors, 30 existing vue/require-default-prop warnings

pnpm --filter @ibex/console check:surfaces
# Test Files 2 passed (2); Tests 16 passed (16)

IBEX_PARITY_SCREENSHOT_DIR="$PWD/engineering/evidence/console-parity/2026-12-31-memories-directives-evidence" \
  pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-parity.spec.ts
# 15 passed (2.4m)

pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-d1.spec.ts
# 12 passed (1.8m)

python3 infra/scripts/check-status-vocabulary.py
# check-status-vocabulary: the four surfaces state one vocabulary and one status per capability

bash infra/scripts/agent-docs-check.sh fast
# docs-check: mode=fast base=origin/main changed=50
# docs-check: OK
```

Raw live-parity output: `live-parity-run.txt`; live-d1 output: `live-d1-run.txt`; surface check:
`check-surfaces-run.txt`.

## Captures

Full live-parity run refreshed the regression baselines and added the PR 4 set in this directory:

- `memories-1600-{light,dark}.png`, `memories-390-{light,dark}.png`
- `directives-1600-{light,dark}.png`, `directives-390-{light,dark}.png`
- `evidence-1600-{light,dark}.png`, `evidence-390-{light,dark}.png`

(plus the existing PR 1–PR 3 captures produced by the same live-parity run).

## Remaining risks / not done

- `console-boundaries.spec.ts` still has no `/evidence` narrow-width assertion: that suite has no
  operator API fixture, so Evidence fails closed there and the narrow-width/no-overflow check lives
  in `live-parity.spec.ts` with the live fixture.
- Proposed completeness chart inspection and the evidence range selector were out of scope and left
  untouched, as were default memory grouping/columns/density, audit and platform-preview surfaces.
- Remaining parity work is PR 5–PR 6 (Policies and remaining list/detail surfaces, detail tabs/run
  inspector, platform/preview surfaces, broader chart restyling and refreshed baselines).
- The directive/evidence/session-memory parity fixtures were extracted to
  `e2e/live-stack-parity-fixtures.mjs` so CodeScene's single-file LOC metric stays under its threshold
  after adding them (CodeScene `analyze_change_set` reports no issues on the final change set; the
  physical `live-stack.mjs` file is 1274 lines including the pre-existing harness code).
