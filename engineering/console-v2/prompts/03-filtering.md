# 03 Filtering system
Context: the console is `services/console` (Nuxt 4, Tailwind 4, shadcn-vue, reka-ui, Tabler, TanStack Table). Read `AGENTS.md` (console) and the root `AGENTS.md` first, then `engineering/console-v2/DESIGN-SPEC.md`. The files in `engineering/console-v2/reference/` are visual references only; never copy their HTML/CSS. Use only `--ix-*` token utilities. Follow the Definition of Done in AGENTS.md. Do not touch `shared/operator/*`, `server/**`, auth code, e2e expectations or lint/type configs. If the contract lacks data for something in the design, render `IxNotExposed`; never invent data. Work in small steps and run `pnpm lint && pnpm typecheck && pnpm test` before reporting.

Task: implement the filter system in DESIGN-SPEC §7, referencing boards `Filters`, `Search`, and the filter bars on `Sessions`, `Memories`, `Directives`, `Evidence`.
1. A pure module `app/lib/filters/` (parse query string → AST, AST → query string, AST ↔ URL params, client-side predicate builder, token autocomplete source). Support `field:value`, `-negate`, `(A OR B)`, `has:`, wildcards, free text, quoted values. **Unit-test it thoroughly** (round trips, malformed input, no throw on garbage).
2. Components: IxQueryBar (+tokens), IxFacetPanel, IxFilterPopover (key `F`), IxSavedViews (saved locally via VueUse `useLocalStorage`, clearly local-only), IxTimeRange (+ brush hook), group-by and sort controls.
3. A composable `useListFilters(schema)` that syncs state with the URL (`useRoute`/`useRouter`) and exposes filtered rows + facet counts. Schemas for sessions, memories, agents, directives, evidence in `shared`-independent files under `app/lib/filters/schemas` (do not edit `shared/operator`).
4. Honesty: if the API cannot filter server-side, filter loaded rows and show "Filtered locally · N loaded".
5. Update `CommandMenu.vue` (⌘K) per the Search board: jump to pages, recent, filter shortcuts.
Do not wire to every page yet; demo on Sessions only.
