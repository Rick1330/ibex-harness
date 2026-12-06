# Console v2 redesign: working rules (read before every task)

Scope: `services/console` only. The root `AGENTS.md` and `CLAUDE.md` still apply; where they conflict with this file, the root file wins.

## The job
Rebuild the console UI to match the v2 design in `engineering/console-v2/` (`DESIGN-SPEC.md` + `tokens.css` + `CONFORMANCE.md`). This is a **visual and interaction redesign**. The console stays **read-only, evidence-first, and contract-driven**.

## Stack (do not change)
Nuxt 4 + Nitro, Vue 3 `<script setup lang="ts">`, Tailwind 4 (`@theme inline` in `app/assets/css/main.css`), shadcn-vue / reka-ui primitives in `app/components/ui`, Lucide icons, hand-rolled tables, VueUse, Vitest, Playwright. Do not add dependencies without asking. Prefer existing `ui/*` primitives; extend them, don't fork them.

## Implemented code is the reference
- The design boards were removed. Read `DESIGN-SPEC.md`, `tokens.css` and `CONFORMANCE.md` for layout, spacing, copy and states, then write Vue components with Tailwind utilities that use the `--ix-*` tokens.
- No hard-coded colours, no raw hex or oklch in components. Only token utilities (`bg-surface`, `text-fg-2`, `border-line`, …).
- Sample data in the design is fake. Real data comes from `shared/operator/{surfaces,contracts}.ts` and `useOperatorData`.

## Non-negotiables
1. **Do not modify** `shared/operator/*`, `server/**`, auth/session code, `e2e/**` expectations, `eslint`/`tsconfig`/`vitest` config, unless the task says so explicitly.
2. **No invented data.** If the contract does not expose a field the design shows, render the dashed "not exposed" marker (`<IxNotExposed source="…"/>`). Never fabricate values, never fake "live".
3. **Honesty chips stay:** `Live | Partial | Unavailable` per surface status; "Proposed contract" on conversation/memory/directive text; "Preview · fixtures" on Platform-tier pages. Respect `check:surfaces` and `preview-policy` tests.
4. **Content gating:** message/memory/directive text is shown only per the capture policy (metadata_only default; full_content per agent; audited reveal; PII redaction). Never log or persist content client-side.
5. **Colour is never the only signal** (always icon/text too). One hue, one meaning: blue=accent/LLM, violet=memory, teal=tool, green/amber/red=status.
6. **No write actions.** Nothing in this redesign adds a mutation.
7. Keyboard and screen-reader support are part of "done" (focus ring, `aria-label`s, tabs semantics, table semantics). See spec §A11y.
8. Light and dark must both work (`.dark` class strategy already in the repo).

## Definition of done (per page)
- Matches `DESIGN-SPEC.md` at 2560×1600 and is sane at 1440×900 and 1280.
- All states present: loading (skeleton), empty, error, partial, unavailable, forbidden.
- Filters from the filtering spec wired to URL query state.
- `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm check:surfaces` pass; add/adjust unit tests for any new query/serialisation logic.
- A Playwright screenshot test or a manual screenshot attached to the PR description.
- Report: files changed, what's real vs "not exposed", anything you were unsure about.

## If uncertain
Ask one precise question or propose two options with a recommendation. Do not guess silently.
