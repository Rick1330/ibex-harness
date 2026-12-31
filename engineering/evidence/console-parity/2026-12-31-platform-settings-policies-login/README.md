# Console-demo parity PR 5 — Platform, Settings, Policies, Login + Data coverage

Date: 2026-12-31
Branch: `feat/console-parity-platform-settings-policies` (fresh from `origin/main` `07a252a27`, includes parity PR 1–PR 4)

## Scope

- **Platform (live)**
  - `PlatformDependencyPanel.vue` no longer passes `tabindex="0"` to `IxDataTable`; the table owns its
    focusable scroll region after PR 4.
  - `PlatformView.vue` no longer passes the stray `:resolved` attribute to `PlatformQueuePanel.vue`.
  - Live parity coverage: live verdict and dependency rows (`Database`, `Redis` degraded), re-read issues a
    fresh `/v1/operator/platform/health` read, `Ingestion and outbox` and `Recovery and deployment` tabs, both
    themes at 1600 and 390 with axe, no horizontal overflow at 390, and `platform-{1600,390}-{light,dark}`.
- **Settings (preview, still labelled)**
  - `SettingsSectionNav.vue`: the active section carries an oxide annotation (`bg-oxide-tint` +
    inset `--ix-oxide` edge, `data-active="true"`) with no token changes.
  - `pages/settings.vue`: changing section/category through the router query now preserves a string
    `?state=` preview override instead of dropping it. The `?section=` codec and `[` / `]` keyboard
    behaviour are unchanged.
  - Live parity coverage through the preview fixture only (no API request): preview banner, category and
    section navigation, `?state=empty|skeleton|error` labelled overrides, `?state=` preserved across
    category navigation, 1600 and 390 both themes, axe, 390 overflow, and `settings-{1600,390}-{light,dark}`.
- **Policies (preview, still labelled)**
  - `lib/policy-view.ts`: `policyCatalogueRows(snapshotId = POLICY_CURRENT_SNAPSHOT)` now reads the rule view
    for the selected snapshot. Version, state and effective date derive from that snapshot's rule
    revision; effective agents come from the rule-level fixture `matches` (unchanged across snapshots);
    default callers/tests stay on the current snapshot.
  - `PolicyCatalogueTable.vue`: accepts `snapshotId`/`returnTo`, builds links with
    `policyRuleDetailHref(..., { snapshot, return })`, adds `aria-selected` to the selected desktop row, and
    renders a `<lg` card shape while keeping the desktop table with `aria-label="Policy catalogue"`.
  - `PolicyRulesTable.vue`: rule links include the selected snapshot and return target via
    `policyRuleDetailHref`.
  - `PolicyListView.vue`: passes `snapshotId`/`returnTo` to the catalogue and rules tables, builds
    snapshot-aware catalogue rows, and wires the existing rule-row `select` event to open the rule detail
    (nested links keep `@click.stop`). The split preview rail and contract-name labels are unchanged.
  - Live parity coverage: superseded-snapshot catalogue version/state (`v4`, `audit only`), catalogue link
    carrying snapshot + return, opened rule detail preserving snapshot/return, rule-row click navigating to
    the selected-snapshot rule, 390 catalogue cards/no overflow, both themes, axe, and
    `policies-{1600,390}-{light,dark}`.
- **Login**
  - `lib/login-view.ts`: adds a distinct `origin-rejected` classification and
    `LOGIN_COPY.originRejected` copy for a 403 `ORIGIN_REJECTED` from the BFF origin check, classified before
    the generic token-rejected 401/403 branch. Existing pinned copy, preview states and the 403-without-code
    invalid-token behaviour are unchanged.
  - Unit test in `tests/login-view.test.ts` covers the distinct classification.
  - Live parity coverage for preview states `empty`, `invalid`, `rate-limited`, `unavailable`, `submitting`
    and `expired` (meta label/note, feedback/notice, empty input, no typing), 390 no overflow for each state,
    axe in both themes, and `login-{1600,390}-{light,dark}` (captured on `?state=invalid`).
- **Data coverage**
  - `CoverageTable.vue` no longer passes `tabindex="0"` to `IxDataTable`.
  - Live parity coverage: summary counts (`9` live / `53%`, `6` not served, `2` preview, `8 of 18` pages
    fully live), 17 contract rows, 390 cards/no overflow, both themes, axe, and
    `coverage-{1600,390}-{light,dark}`. No URL filters were added (the page intentionally has no URL state).
- **Tests**
  - `e2e/live-parity.spec.ts` extends from 15 to 21 tests (Platform, Settings, Policies desktop + mobile,
    Login, Coverage). No existing test assertion was weakened or changed.
  - Unit tests: `tests/policy-view.test.ts` adds current-default and superseded-snapshot catalogue tests;
    `tests/login-view.test.ts` adds the `ORIGIN_REJECTED` classification test.

No backend, shared-contract, generated, dependency, token, density, breakpoint, mutation, status or
surface-registry changes. No root `README.md` or site design pages changed.

## Commands and results

```bash
pnpm --filter @ibex/console test
# Test Files 103 passed (103); Tests 1184 passed (1184)

pnpm --filter @ibex/console typecheck
# exit 0, no errors

pnpm --filter @ibex/console lint
# 0 errors, 30 existing vue/require-default-prop warnings

pnpm --filter @ibex/console check:surfaces
# Test Files 2 passed (2); Tests 16 passed (16)

IBEX_PARITY_SCREENSHOT_DIR="$PWD/engineering/evidence/console-parity/2026-12-31-platform-settings-policies-login" \
  pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-parity.spec.ts
# 21 passed (4.1m)

pnpm --filter @ibex/console exec playwright test -c playwright.live.config.ts live-d1.spec.ts
# 12 passed (1.9m)

python3 infra/scripts/check-status-vocabulary.py
# check-status-vocabulary: the four surfaces state one vocabulary and one status per capability

bash infra/scripts/agent-docs-check.sh fast
# docs-check: mode=fast base=origin/main changed=73
# docs-check: OK
```

Environment notes: Node `v24.24.0`, pnpm `9.15.9`; Playwright live config starts `e2e/live-stack.mjs`
(loopback HTTPS stand-in API + Nuxt dev server for the console). The Settings parity test uses
`test.setTimeout(90_000)` because it walks section/category/state routes and both themes at two viewports;
its full-suite runtime was 39.7s.

Raw logs: `test-run.txt`, `typecheck-run.txt`, `lint-run.txt`, `check-surfaces-run.txt`,
`live-parity-run.txt`, `live-d1-run.txt`, `status-vocabulary-run.txt`, `agent-docs-check-run.txt`.

## Captures

New PR 5 captures (`{light,dark}` pairs at each width):

- `platform-1600-{light,dark}.png`, `platform-390-{light,dark}.png`
- `settings-1600-{light,dark}.png`, `settings-390-{light,dark}.png`
- `policies-1600-{light,dark}.png`, `policies-390-{light,dark}.png`
- `login-1600-{light,dark}.png`, `login-390-{light,dark}.png` (captured on `?state=invalid`)
- `coverage-1600-{light,dark}.png`, `coverage-390-{light,dark}.png`

The full live-parity run also refreshed the existing PR 1–PR 4 surface captures in this directory
(`overview-*`, `agents-*`, `agents-detail-*`, `explore-*`, `sessions-*`, `memories-*`, `directives-*`,
`evidence-*`).

## Remaining work / risks

- PR 6 remains: remaining platform-preview/design surfaces and broader visual/system polish and baselines.
- Covered by existing pinned suite without changes: `console-boundaries.spec.ts` and `live-d1.spec.ts`
  assertions remain intact (all passed).
