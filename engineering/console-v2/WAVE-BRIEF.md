# Console v2 — wave brief (conventions every wave follows)

Waves 1–2 established the architecture. This file is the short version: read it before touching a
page so the console stays one product rather than fifteen designs. `IMPLEMENTATION-PLAN.md` holds
the decisions (D1–D9); `DESIGN-SPEC.md` holds the visuals, and the implemented components are the target.

## The five layers, and what belongs in each

```text
app/lib/<area>-view.ts       URL state: parse(query) / serialize(state) / defaults. Pure, unit-tested.
app/lib/<area>-read.ts       The live read: calls useOperatorData → one contract, no fixtures.
app/lib/<area>-content.ts    The proposed read: zod contract + fixture through the seam.
app/lib/<area>-detail.ts     Presentation helpers: rows, columns, labels, derived values. Pure.
app/components/console/<area>/{list,detail}/   Components. Tokens only. No data fetching.
app/pages/<area>/…           Thin: read the route, call the composable, render the view.
```

If a helper is pure and testable, it goes in `app/lib` and gets a test. If it renders, it is a
component. Pages hold no logic beyond route ↔ state.

## Honesty rules (non-negotiable)

1. **Live reads fail closed.** A live surface that errors renders the error state — never a fixture.
2. **Fixtures are labelled.** Anything not served by a contract renders with `IxProposedChip`
   (`Proposed contract`) or `IxPreviewChip` (`Preview · fixtures`). Never render a proposed value as
   if it were served.
3. **Missing fields are `IxNotExposed`**, with the field label, the reason, and the mono `src` of the
   contract that would carry it. Do not invent a value, a placeholder dash, or a plausible zero.
4. **No surface availability is promoted.** Preview stays preview; `surfaces.ts` is frozen.
5. **A zero is a claim.** Only render `0` when a contract actually returned zero.

## Data access

- Live: `useOperatorData` (existing) → `/api/operator/*` → Nitro BFF. One read per surface, shared
  through a composable when a shell and its tabs need it (`useSessionDetail`, `useMemoryDetail`).
- Proposed: `useSurfaceData({ surfaceKey, readLive, fixture })` from `app/lib/surface-data.ts`.
  Components never import `app/lib/v2-fixtures/*`; only the area `-content.ts` module does. The
  `preview-policy` test enforces this for `pages/index.vue`, `pages/platform.vue` and `pages/explore/**`.
- Contracts live in `app/lib/v2-contracts/*` (zod). Fixtures conform to them and are parsed in a test.

## UI conventions

- Primitives: `app/components/ix/*` (`IxPanel`, `IxKpiRow`, `IxDataTable`, `IxBadge`, `IxChip`,
  `IxTabs`, `IxKv`, `IxQueryBar`, `IxFacetPanel`, `IxSavedViews`, `IxNotExposed`, `IxSourceLabel`,
  `IxSpark`, `IxHisto`, `IxWaterfall`, `IxSteps`, `IxTimeRange`, `IxPreviewChip`, `IxProposedChip`).
  Use them; do not rebuild one inline.
- Tokens only — no raw hex, no raw oklch, no Tailwind palette colours (`bg-slate-800` is a defect).
- Lucide icons (`@lucide/vue`), never Tabler.
- Tables are hand-rolled on `IxDataTable`; TanStack is not used.
- Colour is never the only signal: pair a tone with a word or a shape.
- Every control is keyboard-operable and labelled; focus ring is 2px accent at 2px offset.

## States every list and detail must ship

skeleton (row-shaped, not a spinner) · empty (each surface ships its own copy; the retired boards' wording is recoverable at commit `5c9b827b`) · error (contract name + request id + `Retry`) · `unavailable` · 401/403 verdicts · metadata-only
degradation with the `Why · …` marker. Detail pages add partial/degraded where capture is incomplete.

## Frozen surfaces

`shared/operator/**`, `server/**`, auth/session code, `e2e/**`, and lint/tsconfig/vitest/playwright
configs. If a frozen file blocks you, stop and report — do not edit it.

## Gates, per wave

```bash
pnpm --filter @ibex/console lint
pnpm --filter @ibex/console typecheck
pnpm --filter @ibex/console test
pnpm --filter @ibex/console check:surfaces
pnpm --filter @ibex/console test:e2e        # frozen specs; report the delta, do not edit them
```
