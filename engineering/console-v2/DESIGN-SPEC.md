# IBEX Console v2: design spec

Source of truth for visuals: this file, `tokens.css` and `CONFORMANCE.md`.

## 1. Principles
1. Evidence first: every number shows where it comes from (mono `src` label) and whether it is Live, Partial or Unavailable.
2. Recognition over IDs: lists lead with a human title and snippet (first user message, memory content summary), IDs are secondary mono text.
3. Dense but calm: 36px rows, 13.5px body, graphite neutrals, one accent.
4. One hue, one meaning. Colour is never the only signal.
5. Read-only. No write actions anywhere.

## 2. Tokens
Use `tokens.css`. Names map to Tailwind via the existing `@theme inline` block (`bg-canvas`, `bg-nav`, `bg-surface`, `bg-raised`, `bg-overlay`, `text-fg-1/2/3/off`, `border-line-subtle/line/line-strong`, `accent`, `ok`, `warn`, `crit`, `info`, `memory`, tints as `*-tint`).
Add to `@theme inline` if missing: `--color-memory`, `--color-memory-tint`, `--color-info`, `--color-info-tint`, span colours (`--ix-span-internal|retrieval|tool|llm|policy`), category colours (`--ix-cat-*`), chart colours (`--ix-viz-1..5`).
Hues: base 255 graphite, accent 240 ice blue, memory 300 violet, tool/procedural 195 teal, ok 150, warn 85 (dark) / 70 (light, for contrast), crit 25.
Default theme: dark-first. Keep the existing `.dark` class toggle; default to dark unless the user chose otherwise (`ThemeToggle.vue`).

## 3. Type, size, shape
- Fonts: Geist (sans), Geist Mono (ids, timestamps, counts, `src` labels, keyboard hints). Already installed via fontsource.
- Body 14/20 (tables 13.5), small 12.5, mono 11.5–12.5, page title 20–22 semibold, panel title 14 semibold.
- Radii: controls 8, panels 10, chips/badges 6, logo 7. Borders 1px `line`; row separators `line-subtle`.
- Heights: row 36, table header 32, control 32, query bar 40, top bar 52, panel header 44, tab 38.
- Sidebar 248px; left active marker 2px accent; section groups collapsible; PREVIEW tag on preview items (dashed mono pill).
- Selected row: `raised` background + 2px `fg-1` left bar. Error/warn rows: 2px left bar in status colour.

## 4. Shell
- **Sidebar** groups: Lifecycle (Overview, Agents, Sessions, Memories, Evidence), Context (Directives, Policies·preview), Investigate (Explore), Operate (Platform, Data coverage, Settings·preview), Design (design system; dev-only, hide in production), collapsed "Platform tier · preview" (Incidents, Drift, Budgets, Analytics, Providers, MCP tools, Access). Footer: `LOCAL · READ-ONLY`, Documentation, Status & evidence.
- **Top bar** (52px): sidebar toggle, breadcrumbs, ⌘K search, Content-mode chip ("Content: full, audited" / "metadata only"), time range (with brush on charts), Live tail toggle, theme toggle, org/role chip (`owner · read-only`).
- **Page header**: title + one-line description, right-aligned actions. **Footer** strip with mono status.
- Page body is a flex column: header, optional verdict/KPI row, query bar, content. Rows end at content (no stretched empty panels).

## 5. Components (build once, reuse)
`IxBadge` (neutral/ok/warn/crit/info/memory, dashed variant), `IxChip`, `IxDot` (pulse), `IxPanel` (header 44 with title/sub/right slot), `IxKpiRow`, `IxVerdict` (3px left border + tint), `IxTable` rows are hand-rolled (`.tb` grid, sticky header), `IxKv`, `IxTabs` (underline), `IxQueryBar` + `IxQueryToken`, `IxFacetPanel`, `IxFilterPopover`, `IxSavedViews`, `IxTimeRange`, `IxNotExposed` (dashed row: label, reason, mono source), `IxSourceLabel`, `IxProposedChip` ("Proposed contract"), `IxPreviewChip` ("Preview · fixtures"), `IxMessageBubble`, `IxMemoryEvent` (extracted/inserted/updated/merged pill, violet), `IxSpark`, `IxHisto`, `IxWaterfall`. The repo already has `IxStatusBadge`, `IxVerdict`, `IxTierMark`, `KpiRow`, `PreviewBanner`, `MiniBarChart`: extend these rather than duplicating.

## 6. Honesty vocabulary
- Status: **Live** (green dot), **Partial** (amber), **Unavailable** (red/neutral). Driven by `surfaces.ts`.
- `IxNotExposed`: dashed 1px border row, "<field> not exposed", reason, and mono `src` (contract path).
- "Proposed contract" chip: conversation text, memory content, directive body (needs capture-policy contract). "Preview · fixtures": Platform-tier pages.
- Content modes: org default `metadata_only`; agent override `full_content`; reveal is audited; PII is redacted. Top bar chip always shows the current mode.

## 7. Filtering (every list page)
- **Query bar**: typed tokens `field:value`, `-field:value` negate, `(a OR b)`, `has:field`, wildcards `*`; free text matches title/snippet. Tokens render as chips; Backspace edits the last token; autocomplete suggests fields then values with counts.
- **Facet panel** (left of list): per-field value lists with counts and mini bars; click toggles; `F` opens the filter-builder popover.
- **Saved views** row of chips (+ "Save view").
- **Group by**, sort, density toggle; **time range** with chart brush.
- **State lives in the URL** (`?q=…&from=…&to=…&sort=…&group=…&view=…`); copying the URL reproduces the view. Serialise/parse in one pure module with unit tests.
- Per-object fields (sessions: agent, status, user, has:memory, has:error, tool…; memories: kind, agent, state, source session, …).
- Server filtering only if the contract supports it; otherwise filter client-side over the loaded page and show "Filtered locally · N loaded" honestly.

## 8. Page map (page → route → existing file)
Paths relative to `services/console/app`. "NEW" = create.

| Page | Route | File |
|---|---|---|
| Overview | `/` | `pages/index.vue` |
| Explore | `/explore` | `pages/explore/index.vue` |
| Run detail | `/explore/r/…` | `pages/explore/r/*` |
| Sessions | `/sessions` | `pages/sessions/index.vue` |
| Session: conversation (default tab) | `/sessions/:id` | `pages/sessions/[sessionId].vue` → convert to `pages/sessions/[sessionId]/index.vue` (NEW layout via parent `[sessionId].vue` + `NuxtPage`) |
| Session: timeline / memories / evidence / raw | `/sessions/:id/timeline`, `/memories`, `/evidence`, `/raw` | NEW child pages |
| Memories | `/memories` | `pages/memories/index.vue` |
| Memory: overview / retrievals / lineage / evidence | `/memories/:id` + `/retrievals`, `/lineage`, `/evidence` | `[memoryId].vue` + NEW children |
| Agents | `/agents` | `pages/agents/index.vue` |
| Agent: behavior / sessions / memories / directive / configuration | `/agents/:id` + `/sessions`, `/memories`, `/directive`, `/configuration` | `[agentId].vue` + NEW children |
| Directives / detail | `/directives`, `/directives/:id` | existing |
| Policies | `/policies` | existing |
| Evidence / deliveries / erasure receipt | `/evidence`, `/evidence/deliveries`, `/evidence/erasure/:id` | `evidence.vue` + NEW (check repo for existing routes first) |
| Audit log | `/audit` | `pages/audit/*` |
| Platform / Data coverage / Settings | `/platform`, `/coverage`, `/settings` | existing (coverage: NEW if missing) |
| Incidents, Drift, Budgets, Analytics, Providers, MCP tools, Access | same names | existing, preview |
| Sign in | `/login` | `pages/login.vue` |
| Sign-in states, Session lifecycle, Auth in console | states of `/login`; 401/403 handling; session menu | `login.vue`, auth middleware/composables, header menu |
| Filters and search, Content modes, States, Search (⌘K) | cross-cutting | `CommandMenu.vue`, filter modules, state components |
| Design system, Concept, A11y, Responsive | design-only | dev-only `/design-system` page optional |

The light twins were the same pages in `:root` tokens; light mode is a token swap, not a second design.

## 9. Auth (login states)
Match the project's real handling, do not invent flows: PAT → same-origin login route → API-issued access/refresh/CSRF cookies via BFF; rotate on 401 with one retry; refresh replay revokes the family; logout with CSRF clears cookies even if the API is down; cross-origin login rejected (`ORIGIN_REJECTED`); `next` accepts only same-origin single-slash paths; API origin must be HTTPS. **There is no SSO, MFA, sign-up or password reset: do not add UI for them.** Only restyle and add the listed states (invalid token, expired, rejected origin, API unreachable, signed out, etc.). Do not touch the server login logic.

## 10. A11y

Contrast baselines are recomputed from the tokens by `services/console/tests/token-contrast.test.ts` (light warn L=.53 to pass). Focus ring 2px accent offset 2px on every interactive element, never removed. Tabs: `role=tablist/tab/tabpanel`, arrow keys. Tables: real `<table>` semantics (or `role=grid` with roving tabindex for row navigation `j/k`, `Enter` opens, `Esc` closes preview). Keyboard map: `⌘K` search, `F` filters, `/` focus query, `g s/m/a` go to sessions/memories/agents (existing `useGovernShortcuts.ts`). Respect `prefers-reduced-motion`. Live regions for live-tail counts.

The following were carried only by the retired accessibility board (`93-A11y.html`, recoverable at commit `5c9b827b`) and bind the same way:

- Every shortcut has a visible alternative. `?` lists them; `Esc` closes a popover or clears the selection; `x` selects a row for compare; `[` and `]` move to the previous or next item; `1`–`9` jump to a turn in a conversation; `m`, `t` and `r` toggle the memory, tool and recall rows. `/` focuses the query everywhere, and finds inside a conversation.
- Landmarks are `banner`, `navigation`, `main` and `contentinfo`, with one `h1` per page.
- Tables are real tables with column headers, and row selection is exposed with `aria-selected`.
- Filter chips are buttons whose accessible name includes the field and the value.
- A conversation is a list of turns, each with a heading; events are list items, not decoration.
- Charts carry a text summary and a table fallback, and a brushed range is announced.
- Live regions are polite for counts and the live tail, and assertive only for errors.
- Focus is restored after a popover closes.
- Targets are at least 32px, and row height is 36 to 54px.
- Reduced motion removes the sparkline and tail animation, and zoom to 200% reflows without horizontal scrolling on content.

## 11. Responsive

≥1536 full design; 1280 sidebar collapses to icons and preview becomes a drawer; 834 tables become title-first cards, filters in a sheet; 390 single column, read-only triage, conversation as transcript with bottom-sheet inspector.

The following were carried only by the retired responsive board (`94-Responsive.html`, recoverable at commit `5c9b827b`) and bind the same way:

- At 1280, facets move into the Filters popover.
- At 834, the sidebar becomes an overlay.
- The title and snippet stay first at every width: recognition is what makes a list usable.
- Charts keep their time axis; at narrower widths brushing becomes press-and-drag with a visible handle.
- Wide tables such as Explore scroll inside their panel and keep the first column pinned.
- Nothing at a narrow width adds a write action: a phone is for reading and triage.
