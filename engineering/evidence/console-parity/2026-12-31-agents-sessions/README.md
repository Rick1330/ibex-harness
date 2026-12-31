# Console-demo parity PR 3 — Agents + Sessions

Date: 2026-12-31
Branch: `feat/console-parity-agents-sessions` (based on `origin/main` `ed78c10c5`)

## Scope

- **Agents list** (`AgentListView.vue`, `agent-view.ts`, new `AgentColumnsMenu.vue`, new
  `AgentPreviewPanel.vue`): live status saved views (`All agents`, `Active`, `Paused`, `Archived`)
  wired through `IxSavedViews`; served optional columns (`Tokens`, `Dir.`, `Provider`, `Model`)
  behind a switch menu with Escape focus return; empty `aria-hidden` spacer column/cell removed;
  row selection with `data-selected` oxide highlight; `j` / `k` / `Enter` via `useGovernShortcuts`;
  `PreviewDock` inspector showing served fields only (name, slug, status, provider, model, tags,
  all-time totals, `last_active_at`, directive pointer) and links to detail/sessions/memories.
  No extra read and no proposed telemetry in the preview.
- **Sessions list** (`SessionOverTimeChart.vue`, `LiveSessionListView.vue`,
  `SessionPreviewPanel.vue`): opt-in `selectable` bucket inspection with pointer/keyboard selection,
  timestamp-stable selection across refresh, focusable group wrapper, aria-live readout built by
  `sessionBucketReadout()` with range, session count and covered/gap/partial/still-open wording;
  click (≤4px) selects only while a drag still emits the brush; pointercancel resets; subtitle
  updated; served `Latency` fact added to the preview via `sessionLatencyFact()`.
- **Agent detail honesty guard** (`AgentBehaviorView.vue`): both proposed charts and their legend
  are gated on `proposedActivityForRecord()`, matching `AgentActivityChart`, so a live agent never
  sees another agent's proposed latency/activity fixture.

No backend, shared-contract, generated, dependency, token, density, breakpoint, mutation or status
changes. `e2e/live-stack.mjs` was not changed; its existing single-row fixtures and `metric=sessions`
timeseries cover the new assertions.

## Commands and results

```bash
pnpm --filter @ibex/console test
# Test Files 102 passed (102); Tests 1172 passed (1172)

pnpm --filter @ibex/console typecheck
# exit 0, no errors

pnpm --filter @ibex/console lint
# 0 errors, 30 existing vue/require-default-prop warnings

pnpm --filter @ibex/console check:surfaces
# Test Files 2 passed (2); Tests 16 passed (16) (see run log below for final command output)

IBEX_PARITY_SCREENSHOT_DIR="$PWD/engineering/evidence/console-parity/2026-12-31-agents-sessions" \
  pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-parity.spec.ts
# 10 passed (1.7m)

pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-d1.spec.ts
# 12 passed (2.0m)

python3 infra/scripts/check-status-vocabulary.py
bash infra/scripts/agent-docs-check.sh fast
```

## Captures

The full live-parity run captured the regression baselines in this directory (`*-1600-{light,dark}.png`,
`*-390-{light,dark}.png`, `agents-detail-1440-{light,dark}.png`) and the new PR 3 set:

- `agents-1600-light.png`, `agents-1600-dark.png`
- `agents-390-light.png`, `agents-390-dark.png`
- `sessions-1600-light.png`, `sessions-1600-dark.png`
- `sessions-390-light.png`, `sessions-390-dark.png`

Raw live-parity output is in `live-parity-run.txt`; the live-d1 run is in `live-d1-run.txt` and the
surface-check output in `check-surfaces-run.txt`.

## Notes / remaining risk

- In the live stand-in, the directives read is not served, so the Agents preview honestly shows
  `Directive: read unavailable` and the table cell shows the unavailable marker; unit coverage checks
  the served `v4` pointer path with a live directive summary.
- All four optional served Agents columns default on (the table's existing demo order) so current
  pinned selectors remain visible; the menu can hide each one.
- Remaining parity work is PR 4–PR 6 (Memories, Evidence, Directives, Policies, remaining detail and
  platform/preview surfaces, broader chart restyling, refreshed baselines).
