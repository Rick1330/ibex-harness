# 10 Accessibility, responsive, light theme, final QA
Context: the console is `services/console` (Nuxt 4, Tailwind 4, shadcn-vue, reka-ui, Tabler, TanStack Table). Read `AGENTS.md` (console) and the root `AGENTS.md` first, then `engineering/console-v2/DESIGN-SPEC.md`. The files in `engineering/console-v2/reference/` are visual references only; never copy their HTML/CSS. Use only `--ix-*` token utilities. Follow the Definition of Done in AGENTS.md. Do not touch `shared/operator/*`, `server/**`, auth code, e2e expectations or lint/type configs. If the contract lacks data for something in the design, render `IxNotExposed`; never invent data. Work in small steps and run `pnpm lint && pnpm typecheck && pnpm test` before reporting.

Boards: A11y, Responsive, all *Light.
Task:
1. Light theme: visit every page in light and fix any token misuse (hard-coded colours, low contrast). Verify the contrast table in the A11y board using the actual computed colours.
2. Keyboard: tabs, tables (roving focus, `j/k`, Enter, Esc), ⌘K, `F`, `/`, focus rings, skip link, landmarks, aria-live for live tail.
3. Responsive at 1280, 834, 390 per the Responsive board.
4. Add Playwright screenshot tests for the 12 most important pages in dark and light, and an axe-core a11y check if `@axe-core/playwright` can be added with my approval (ask first).
5. Final report: coverage table (board → done / partial / not exposed), risks, follow-ups. Run lint, typecheck, test, check:surfaces, test:e2e.
