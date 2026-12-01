# 00 Audit (no code changes)
Context: the console is `services/console` (Nuxt 4, Tailwind 4, shadcn-vue, reka-ui, Tabler, TanStack Table). Read `AGENTS.md` (console) and the root `AGENTS.md` first, then `engineering/console-v2/DESIGN-SPEC.md`. The files in `engineering/console-v2/reference/` are visual references only; never copy their HTML/CSS. Use only `--ix-*` token utilities. Follow the Definition of Done in AGENTS.md. Do not touch `shared/operator/*`, `server/**`, auth code, e2e expectations or lint/type configs. If the contract lacks data for something in the design, render `IxNotExposed`; never invent data. Work in small steps and run `pnpm lint && pnpm typecheck && pnpm test` before reporting.

Task: audit the current console against the v2 design. **Do not edit any file except creating `engineering/console-v2/AUDIT.md`.**
1. List every page under `app/pages` and every component under `app/components/console` and `app/components/ui`.
2. For each design board in `reference/` (96 files; dark boards 01–48, light 49–96), map it to the existing route/file per DESIGN-SPEC §8. Mark: exists / needs restyle / needs new route / reference only.
3. For each page, read `shared/operator/surfaces.ts` and `contracts.ts` and list which design elements have real contract data, which are partial, and which are not exposed (these become `IxNotExposed`). Verify field names; do not guess.
4. List existing primitives we can reuse vs must create (DESIGN-SPEC §5).
5. Compare the repo's current tokens in `main.css` to `tokens.css` and list every token whose meaning changes.
6. Propose the implementation order and flag risks (e.g. routes that need to become nested, tests that assert on text/classes).
Output only AUDIT.md, as tables. End with open questions for me.
