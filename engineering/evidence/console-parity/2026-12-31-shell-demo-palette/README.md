# Console-demo parity PR 7 — shell and token visual pass

Recorded: 2026-12-31
Base: `origin/main` `71cbd1ad9e7af265a79080fe07fb1b13f7d6db0d` (after PR 6)
Branch: `feat/console-parity-shell`

## What changed

- **Demo palette:** light tokens match `site/app/assets/console.css` `[data-theme="light"] .console`
  (cool-neutral hue 155, pure-white surface); dark tokens match the `.console` default and
  `site/app/assets/site.css` `--paper`/`--panel` (`rgb(19 22 21)`, `rgb(16 18 17)`, `rgb(26 29 28)`,
  `rgb(33 37 34)`, `rgb(44 48 46)`, `rgb(55 60 57)`). Selection/annotation is ink per the demo
  `--ice`: `--ix-oxide: var(--ix-accent)`, `--ix-oxide-tint: var(--ix-raised)`,
  `--ix-signal: var(--ix-accent)`; selected rows/active nav use the raised surface + 3px ink inset.
- **Typography/focus:** body 14px/1.5; focus-visible outline offset `-2px`; page title 22px/1.3,
  `-0.035em`; h2 16px/-0.02em; h3 15px/550; p bottom margin 18px.
- **Shell geometry/chrome:** sidebar 200px, top bar 56px, page gutter 20px, frame padding 14px/20px;
  page footer and sidebar footer removed (no demo footer; the sidebar links were excluded site
  links); sidebar link 13px, padding 6px 10px, radius 5px, gap 10px, logo 30×34 and 16px/620 brand
  text, group label padding 17px 10px 5px; header min-height 56px, padding 8px 20px, 13px type,
  slash-separated breadcrumb trail; theme trigger 36×36/radius 7/19px icon.
- **Tests:** `tests/token-contrast.test.ts` recomputes the contrast table for the demo palette
  (now parses `rgb()` too; floors unchanged) and pins the new geometry; `live-parity.spec.ts` and
  `live-parity-helpers.ts` assert the demo canvas hex values, ink signal and 200/56 geometry.

## Verification

| Check | Command | Result |
|---|---|---|
| Unit | `pnpm --filter @ibex/console test` | 103 files, 1184 tests passed (`test-run.txt`) |
| Typecheck | `pnpm --filter @ibex/console typecheck` | exit 0 (`typecheck-run.txt`) |
| Lint | `pnpm --filter @ibex/console lint` | 0 errors, 30 pre-existing warnings (`lint-run.txt`) |
| Surface checks | `pnpm --filter @ibex/console check:surfaces` | 16 tests passed (`check-surfaces-run.txt`) |
| Live parity | `IBEX_PARITY_SCREENSHOT_DIR=<tmp> playwright test -c playwright.live.config.ts live-parity.spec.ts` | 21 passed (4.0m) (`live-parity-run.txt`) |
| Detail parity | `... live-parity-detail.spec.ts` | 6 passed (4.0m) (`live-parity-detail-run.txt`) |
| Live D1 | `... live-d1.spec.ts` | 12 passed (2.1m) (`live-d1-run.txt`) |
| Boundaries | `playwright test -c playwright.config.ts --workers=1 console-boundaries.spec.ts` | 37 passed (5.1m) (`console-boundaries-run.txt`) |

Two earlier full `live-parity.spec.ts` runs hit a Chromium `Page crashed` on the login test's
seventh same-origin navigation (no assertion failed); the login test passed in isolation and the
subsequent full run passed 21/21.

## Screenshots

50 captures (`overview`, `explore`, `agents`, `sessions`, `memories`, `directives`, `evidence`,
`platform`, `settings`, `policies`, `login`, `coverage` at 1600/390 light/dark plus agent detail)
regenerated on the demo palette.

## Remaining differences

Documented in `CONFORMANCE.md` §16: preview honesty pills/banners and honest header controls stay;
navigation grouping, richer breadcrumbs, three-way theme menu, and board 94 breakpoints
(640/834/1280/1440/1536) remain for the next responsive pass; list/detail layout, operations-preview
surfaces and settings/preferences parity are follow-up PRs.
