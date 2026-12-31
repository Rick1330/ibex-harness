# Console-demo parity PR 2 — Overview and Explore evidence

Date: 2026-12-31
Branch: `feat/console-parity-overview-explore` (based on `origin/main` `57d818a0f`, after PR 1)
Scope: Overview layout/chart interaction/chart-data disclosure, Explore preview Duration + chart inspection and
screenshots, live-stack test-only timeseries fixture. No backend/shared-contract, dependency, token, density,
breakpoint, page-data, status-claim or mutation changes.

## What the screenshots show

Captured by `services/console/e2e/live-parity.spec.ts` over the live loopback stack (`playwright.live.config.ts`
-> `e2e/live-stack.mjs`, which now serves test-only `runs`, `latency` and `sessions` timeseries fixtures matching the producer default-bucket, widening, retention and grid policy), with
`IBEX_PARITY_SCREENSHOT_DIR` pointing here. They use the live-stack stand-in API fixtures (not production data):

| File | Surface | Viewport | Theme |
|---|---|---|---|
| `overview-1600-light.png` / `overview-1600-dark.png` | Overview (`/`) | 1600×1000 | light / dark |
| `overview-390-light.png` / `overview-390-dark.png` | Overview (`/`) | 390×844 | light / dark |
| `explore-1600-light.png` / `explore-1600-dark.png` | Explore (`/explore`) | 1600×1000 | light / dark |
| `explore-390-light.png` / `explore-390-dark.png` | Explore (`/explore`) | 390×844 | light / dark |
| `agents-detail-1440-light.png` / `agents-detail-1440-dark.png` | Agent detail (`/agents/{id}`) | 1440×900 | light / dark |

The Explore list shows the live fixture run (`trace-live-1`, `Support Agent`) with the served `12 ms` Duration fact
in the preview; the Overview screenshots show the two-chart row, Chart data disclosure and snapshot row. The
agents detail shots are the existing PR 1 parity capture kept in the same run.

## Commands and results

Executed from the worktree root on 2026-12-31:

- `pnpm --filter @ibex/console test` -> 102 files, 1166 tests passed.
- `pnpm --filter @ibex/console typecheck` -> exit 0.
- `pnpm --filter @ibex/console lint` -> 0 errors, 30 pre-existing warnings.
- `pnpm --filter @ibex/console check:surfaces` -> 2 files, 16 tests passed.
- `IBEX_PARITY_SCREENSHOT_DIR="$PWD/engineering/evidence/console-parity/2026-12-31-overview-explore" pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-parity.spec.ts` -> **6 passed (1.2m)**; raw output in `live-parity-run.txt`.
- `pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-d1.spec.ts` -> **12 passed (1.8m)** (existing live D1/D2 reads remain green after the Overview layout and timeseries fixture changes).
- `python3 infra/scripts/check-status-vocabulary.py` -> four surfaces consistent.
- `bash infra/scripts/agent-docs-check.sh fast` -> markdownlint clean, claims/docs checks OK.

The new live-parity assertions cover: Overview keyboard and pointer bucket selection/readout, latency point
inspection, Chart data `details` tables (96–97 rows each, `15m` default buckets), Explore live run row + preview Duration,
Explore chart click selecting a bucket without writing a brush range to the URL, axe on each surface in both
themes, and mobile width reflow without horizontal page overflow.

## Notes

- The live-stack timeseries fixture is test-only and contract-valid for `runs`, `latency` and `sessions`; it is
  not a production fallback. The pre-existing development-only illustrative console-demo fallback (ADR-0089 §4)
  is unchanged.
- This worktree uses locally hardlinked `node_modules` for test runs (ignored by git); the earlier PR 1
  symlinked font-403 caveat did not reproduce here.
- Remaining parity work (PR 3–PR 6): list surfaces, detail tabs/run inspector, platform/preview surfaces,
  broader chart restyling and refreshed visual baselines; see `engineering/console-v2/CONFORMANCE.md`.
