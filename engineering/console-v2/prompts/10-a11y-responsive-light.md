# 10 Accessibility, responsive, light theme, final QA
Context: the console is `services/console` (Nuxt 4, Tailwind 4, shadcn-vue, reka-ui, Lucide, hand-rolled tables). Read `AGENTS.md` (console) and the root `AGENTS.md` first, then `engineering/console-v2/DESIGN-SPEC.md`. The boards were removed; `DESIGN-SPEC.md`, `tokens.css` and `CONFORMANCE.md` are the retained requirements. Use only `--ix-*` token utilities. Follow the Definition of Done in AGENTS.md. Do not touch `shared/operator/*`, `server/**`, auth code, e2e expectations or lint/type configs. If the contract lacks data for something in the design, render `IxNotExposed`; never invent data. Work in small steps and run `pnpm lint && pnpm typecheck && pnpm test` before reporting.

Design references: `DESIGN-SPEC.md` §10 (A11y) and §11 (Responsive), plus the light tokens in `tokens.css`.
Task:
1. Light theme: visit every page in light and fix any token misuse (hard-coded colours, low contrast). Verify the contrast baselines in `services/console/tests/token-contrast.test.ts` against the actual computed colours.
2. Keyboard: tabs, tables (roving focus, `j/k`, Enter, Esc), ⌘K, `F`, `/`, focus rings, skip link, landmarks, aria-live for live tail.
3. Responsive at 1280, 834, 390 per `DESIGN-SPEC.md` §11.
4. Add Playwright screenshot tests for the 12 most important pages in dark and light, and an axe-core a11y check if `@axe-core/playwright` can be added with my approval (ask first).
5. Final report: coverage table (surface → done / partial / not exposed), risks, follow-ups. Run lint, typecheck, test, check:surfaces, test:e2e.
