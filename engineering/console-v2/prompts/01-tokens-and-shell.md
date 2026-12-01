# 01 Tokens and shell
Context: the console is `services/console` (Nuxt 4, Tailwind 4, shadcn-vue, reka-ui, Tabler, TanStack Table). Read `AGENTS.md` (console) and the root `AGENTS.md` first, then `engineering/console-v2/DESIGN-SPEC.md`. The files in `engineering/console-v2/reference/` are visual references only; never copy their HTML/CSS. Use only `--ix-*` token utilities. Follow the Definition of Done in AGENTS.md. Do not touch `shared/operator/*`, `server/**`, auth code, e2e expectations or lint/type configs. If the contract lacks data for something in the design, render `IxNotExposed`; never invent data. Work in small steps and run `pnpm lint && pnpm typecheck && pnpm test` before reporting.

Task: apply the v2 foundation.
1. Update `app/assets/css/main.css`: replace token VALUES with those in `engineering/console-v2/tokens.css` (`.dark` and `:root`). Keep existing token NAMES and the `@theme inline` mapping; add the missing ones listed in DESIGN-SPEC §2 (memory, info, span, cat, viz). Keep Geist/Geist Mono.
2. Rebuild `AppSidebar.vue` (248px, groups Lifecycle/Context/Investigate/Operate, collapsed Platform tier, PREVIEW pills, 2px accent active marker, footer status) and `ConsoleHeader.vue` (52px: toggle, breadcrumbs, ⌘K trigger, content-mode chip, time range, live toggle, theme toggle, org/role chip) per DESIGN-SPEC §4 and the boards `Overview` and `DesignSystem`.
3. Update `layouts/default.vue` and `ConsolePageHeader.vue` to the page-body structure in §4.
4. Fix any unit/e2e tests that assert on changed class names or text, only where the change is intentional; list each such edit in your report.
Do not change page contents yet. Provide before/after screenshots (Playwright) of `/` in dark and light.
