# Console v2 — implementation plan and decisions

Owner: Elshaday Mengesha (@Rick1330). Source of truth for visuals: `reference/*.html` + `tokens.css`.
This file records **the decisions the handoff left open** and the order of work. It is the plan of
record for branch `redesign/console-v2`.

## 0. What the artifact is, verified before planning

- 49 dark boards + 45 light twins + `93/94` specs = 96 HTML files. Light twins are **token-only**
  (DOM `(tag,class)` sequence identical; only the root token block differs), so light mode is a
  token swap, not a second design.
- The boards are **2560 × 1600 artboards** with fixed pixel columns (`flex: 0 0 470px` …). Those are
  composition widths, **not** responsive rules. Board 94 is the only responsive specification.
- Every `href` is `#` (2,130 of them). No route exists in the artifact; all paths are inferred from
  crumbs and tab labels.
- The artifact implements **no** focus ring, no `prefers-reduced-motion`, one `aria-label`. Board 93
  is a *target*, not an implemented state.
- Design-only boards, **not implemented as pages**: `01-Concept`, `02-DesignSystem`, `93-A11y`,
  `94-Responsive`. `03-Filters`, `04-ContentModes`, `05-States`, `06-Search` are behaviour specs whose
  rules are implemented across pages (`06-Search` becomes the ⌘K palette).
- The design already carries its own honesty markers (`Preview · fixtures`, `Proposed contract`,
  `.una` not-exposed rows), so fixture-backed surfaces are part of the design, not a deviation.

## 1. Decisions the handoff left open (and why)

| # | Question | Decision | Reason |
|---|---|---|---|
| D1 | Content the contract does not carry (conversation text, memory text, directive body, traces payload, timeseries series, cost, content mode, time range) | Build a **typed fixture layer modelling the intended backend** (`app/lib/v2-contracts/*` + `app/lib/v2-fixtures/*`), surfaced behind an explicit mode, with the design's own honesty chips (`Preview · fixtures`, `Proposed contract`) and `.una` rows where a specific field is absent | The operator's standing instruction: build the console *as if the backend exists*; the backends come later. The design anticipates exactly this with its chips. Live surfaces keep reading the real contract and still fail closed. |
| D2 | Do the fixtures "invent data"? | No: they are **labelled fixtures**, typed against a proposed contract, never rendered as live. `surfaceStatus` decides live vs fixture; a live surface with a failed read renders the error state, never a fixture | Keeps the honesty invariant and the existing `preview-policy` gate meaningful while allowing a full-fidelity design. |
| D3 | Icon set: spec says Tabler, repo uses Lucide in 102 files | **Keep Lucide**, map the 41-symbol inventory to Lucide equivalents | Tabler is installed but unused; switching rewrites 100+ files for no visual gain. Recorded as a deviation in the design-system doc. |
| D4 | Tables: spec says TanStack Table, repo hand-rolls | **Keep hand-rolled tables**, factor a house `IxDataTable` (column descriptors, sticky header, selection, keyboard) | TanStack is installed but unused; a migration would touch every table for behaviour we can express in one component. |
| D5 | Nav groups: spec adds `Design` and `Data coverage`, and `surfaces.ts` pins 18/10/8 counts | **Do not change `surfaces.ts`.** `/coverage` maps to the existing `platform` surface; the `Design` group (dev-only design-system link) is nav-only and carries no surface | `surface-status.test.ts` pins the inventory *and* six external docs; adding surfaces would cascade a doc-sync task into a UI redesign for no product value. |
| D6 | New nested routes (`/sessions/:id/timeline` …) vs the single-file detail pages | **Nested routes**, with `[id].vue` as a parent shell + `NuxtPage` children | The design makes the tabs first-class (crumb changes per tab). Verified by running e2e after the first conversion. |
| D7 | `/evidence/deliveries` and `/evidence/erasure/:id` | **Routes**, with the existing `?tab=` continuing to resolve (redirect to the route) | e2e asserts `?tab=redaction|tombstones`; both representations must work during the transition. |
| D8 | Dark-first | Default `preference` becomes `dark` when the user has not chosen; the toggle gains an explicit three-way (system/light/dark) | Spec §2 says dark-first unless chosen; today the default is `system`. |
| D9 | Bump surface availability (Preview → Live) | **No.** Nothing in this redesign promotes a surface | Prompt 08 forbids it; availability is a product claim, not a visual one. |

## 2. Architecture

```text
services/console/
  AGENTS.md                        # v2 rules, local copy (gitignored by the layout guard;
                                   # committed source: engineering/console-v2/AGENTS-console-redesign.md)
  engineering/console-v2/                  # handoff kit (reference only, never imported)
  app/
    assets/css/main.css            # token VALUES from tokens.css + missing tokens
    components/
      ix/                          # new house primitives (D3/D4)
      console/                     # existing area views, restyled
      govern/primitives/           # existing, extended not forked
      ui/                          # shadcn-vue, untouched
    lib/
      v2-contracts/                # proposed contracts (zod), what the backend will serve
      v2-fixtures/                 # fixture instances conforming to the proposed contracts
      surface-data.ts              # the one seam: live contract | fixture | not-exposed
      query/                       # typed query language, parse/serialize, URL state
  server/, shared/operator/        # untouched (D5)
```

**The seam.** `useSurfaceData(surface, readLive, fixture)` returns `{ status, data, source }`:
`live` when the real read resolves, `fixture` when the surface is preview/planned, `unavailable`
otherwise. Components never import fixtures directly; only the seam does. That keeps
`preview-policy` honest and makes the backend swap a one-file change per surface.

**Query language.** One pure module (`app/lib/query/*`) parses/serialises `field:value`, `-field`,
`(a OR b)`, `has:`, wildcards, numbers with comparison, quoted phrases, plus `range`, `sort`,
`group`, `view`. Every list page's URL state is derived from it. Unit-tested, no DOM.

## 3. Work order (waves)

| Wave | Scope | Parallelism |
|---|---|---|
| **F** | Branch + docs; tokens; theme; shell (sidebar 248, top bar 52, footer); primitives (`IxBadge/Chip/Panel/KpiRow/Table/QueryBar/FacetPanel/Tabs/Kv/NotExposed/Spark/Histo/Waterfall/Steps`); query module; surface seam | 1 agent (critical path, everything depends on it) |
| **1** | Sessions list + session detail (5 tabs) + memories list + memory detail (5 tabs) | 3 agents (sessions, memories, shared list plumbing) |
| **2** | Agents list + 5 tabs; Overview; Explore + run detail; directives | 3 agents |
| **3** | Evidence (+ deliveries, erasure), audit, platform, coverage, settings | 3 agents |
| **4** | Platform tier: policies, incidents, drift, budgets, analytics, providers, MCP tools, access | 3 agents |
| **5** | Login + auth states + session menu; ⌘K palette; a11y pass; responsive; light theme | 2 agents, then verification |
| **V** | Screenshot compare at 2560×1600 / 1440×900 / 1280; axe; `lint/typecheck/test/check:surfaces/e2e`; fix regressions | 1 verifier + fixes |

Each wave: `pnpm lint && pnpm typecheck && pnpm test && pnpm check:surfaces`, then screenshots before
the next wave starts. One commit per page group.

## 4. Deviations recorded against the handoff

- Lucide instead of Tabler (D3); hand-rolled `IxDataTable` instead of TanStack (D4).
- `surfaces.ts` untouched, so `/coverage` is a page on the `platform` surface (D5), and the
  "Adding a surface" checklist's step 6 (coverage row) is satisfied by the existing registry.
- Board 41 has a real defect (6-column header, 4-cell rows run together) — implemented correctly,
  not reproduced. Board 25's empty 10th column is dropped.
- Board 01's `Audit` under Platform tier contradicts Board 37 (`Lifecycle › Evidence › Audit log`):
  **Audit stays under Evidence**, as its own board and the current nav have it.
- `Content: full, audited` in the boards' chrome contradicts boards 13/33/40 (`metadata_only` org
  default): the chip renders the **effective** mode per surface, not a constant.
- Contrast: board 93's table was recomputed independently and is correct; it becomes the test
  fixture for the token contrast assertions.
