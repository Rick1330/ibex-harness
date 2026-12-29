# The Cutaway · IBEX Harness design review

Phase 1 only. [Research and audit](research.md) · [Current screens](before/) ·
[Proposed screens](proposal/). After pnpm install, open [the board](index.html)
in a browser from this checkout. The board uses installed fonts and existing marks.
The links to Docs, GitHub, Releases and Benchmarks deliberately open real resources.
The other views use local fragments. Nothing in this folder is a Nuxt route.

## Decision

Position IBEX as the self-hosted memory and context layer for platform engineers
running agents across tenants. The engineer owns an OpenAI-compatible client,
needs to constrain what a model sees and must explain failures to an operator.

Five seconds after seeing Home, a visitor should be able to say “I can run this
between my agents and the model, scope memory by tenant, limit context and try
it locally or inspect the sample.” Ask them to point out the boundary and try it.

### Three directions

1. **The Cutaway — make the context package visible.** Calm engineering plates,
   large Geist with tight spacing, Mono leaders. Warm paper and oxide by day,
   carbon and fired clay at night. A left headline faces exploded, hatched layers.
   On deliberate selection, the packed strips move together. One glance shows
   something being excluded. **Choose this** because it teaches a decision that
   a generic chat screenshot cannot express. Keep the ibex silhouette as the maker’s mark.
2. **Field guide — trace a route across a tenant’s terrain.** An exploratory,
   editorial atlas. Medium Geist, Mono contour keys, chalk and pine in light,
   forest and mint in dark. A wide contour map below a short left title uses
   nested boundaries for scope. Selecting a stop traces the next segment.
   Memorable nod to the animal, but contours can imply geographic routing.
3. **Evidence book — let readers interrogate the claim first.** Severe,
   archival, Mono-led with large Geist annotations. White, ink and cobalt in
   light, midnight, ivory and sky in dark. A left margin assertion aligns with
   a right ledger of proof and gaps. Expand a row to reveal its source.
   Strong for auditors, too much vocabulary before a first request.

## Navigation and routes

Keep every current route, slug, heading ID, release anchor and all existing
_redirects rules, including GitHub ADR and archive destinations. No moved URLs,
no new redirects. Validate every local target in the static build.

- Brand goes home. Product opens an accessible list of the lifecycle, Console,
  benchmarks and status. Docs, Releases and Community stay visible. Include
  search with keyboard shortcut, GitHub, theme and Console demo. Blog is in
  Community and the footer. Keep Benchmarks direct where space permits.
  The review board shows only working destinations, with Product going straight
  to the lifecycle. Narrow header retains brand, theme and Menu. Expand in flow
  with first links to quickstart and tour, Escape to close and restore focus.
- Footer columns are Product (lifecycle, Console, demo, benchmarks), Build
  (Docs, quickstart, releases, XML), Project (community, blog, source, license,
  notices), Trust (status, security, privacy, terms, cookies). Use one socials
  object in app.config.ts for header community menu, footer and community page.
  [GitHub](https://github.com/Rick1330/ibex-harness),
  [Discord](https://discord.gg/8QvTW4aQGk), [LinkedIn](https://www.linkedin.com/company/147065332/)
  and [X](https://x.com/ibexharness) are outbound anchors only.
- Keep /docs and all descendants. Architecture uses the existing request lifecycle,
  status uses /docs/architecture/status-and-evidence, and start uses
  /docs/getting-started/quickstart. One source for each. No duplicate status
  microsite, standalone About or Contact, speculative comparison or pricing.
- Keep /benchmarks. Start with “What does the proxy add?” Show provider exclusion,
  run provenance and the mean gate beside the plot, then raw data and methodology.
  Keep the five JSON sources and existing boundary logic. Retain the ranking
  caveat. End at evaluation docs. Keep /blog and its article slugs. Lead with
  “Engineering notes”, dated headlines and the next related guide.

### Home sequence

1. “Agent memory, scoped to each tenant.” Explain the proxy, show the exploded
   package and offer Run locally and Console demo. GitHub stays in the header.
2. Adjacent ledger contrasts local auth and provisional assembly. Link every
   row to evidence. Show the newest generated release next, with its date.
3. Follow the same request from authentication through retrieval to streaming.
   Show where the best-effort evidence attempt occurs and what can fail.
4. Show the existing curl example and required test credentials, then client
   alternatives. Retain working copy feedback. Explain the MCP path separately.
5. Use a captioned real Console capture to introduce inspection, then open the
   sample tour. Keep real reads and illustrative screens visually distinct.
6. Answer a workload question from benchmark data with the limits beside the
   result. End with local setup, source and community help.

### New destinations and copy

| Route | Opening and outline | Source and next step |
| --- | --- | --- |
| /product | “What reaches the model?” Identity and policy → proxy → memory retrieval → bounded context → stream → conditional evidence. Explain denied access and directive-only fallback. | README, request lifecycle, auth, context and evidence guides. End at quickstart. |
| /product/console | “Inspect the path from session to evidence.” Show actual local read views, explain visibility limits, distinguish preview areas. | Console guide, surface registry and real captures. Open tour. |
| /demo | “Illustrative demo · sample data”. Select a sample session or browse the snapshot. | Owner boards filtered against the registry. Exit to Console guide or ledger. |
| /community | “Build with IBEX.” Project purpose, contribution steps, public discussion, release updates and private disclosure warning. | CONTRIBUTING, LICENSE, NOTICE and supplied links. End at GitHub or Discord. |
| /security | “Report a security concern privately.” Supported reporting channel, what to redact, scope and verification limits. | Engineering security guidance. Confirm intake before publication. |
| /.well-known/security.txt | Machine-readable contact, expiry and canonical URL. | Hold until a monitored contact and renewal owner exist. Check generated static file. |
| /privacy | “What happens when you visit.” Separate site requests, host processing, preferences, external links and self-hosted data. | Draft pending owner and legal verification. Link to cookie notice. |
| /terms | “Using this site and the source.” Separate site terms, source license, notices and external resources. | Draft pending legal approval. Link to license and notices. |
| /cookies | “What your browser stores.” Inventory theme storage, hosting behavior and clearing preferences. | Draft pending deployed-origin inspection. Link to privacy. |

### Releases

Keep /releases and its existing release-0-1-11 style anchors, hash expansion,
comparison URLs, commits, issue links and /releases.xml. Lead with the dated
version. Show a reviewed user impact sentence derived from CHANGELOG when
available, then upgrade or breaking changes if documented, features, fixes and
expandable commit detail. Give older versions a compact index. Surface in header,
Home, upgrade docs and footer. A release date says nothing about acceptance.

## Visual specification

Geist Variable for reading and Geist Mono for headers, code, dates and figure
labels, local only. Six roles in px, display 48–92 at 1.01 and −0.071em, section
30/36, lead 22/32, body 18/28, UI 16/24 and metadata 14/21. Keep prose near
66ch. Scale legends with the figure or move them below at narrow widths.

| Token | Day | Night |
| --- | --- | --- |
| Paper | #f8f7f2 | #131615 |
| Raised | #fffefa | #212522 |
| Ink | #181b19 | #f7f6ee |
| Secondary | #525957 | #b7bdb8 |
| Rule | #cccec6 | #424842 |
| Signal | #b73410 | #ff8b63 |

Calculated ink, secondary and signal on paper are 16.18, 6.69 and 5.57 to one
by day and 16.80, 9.52 and 7.91 by night. Use rules for decoration, labels for
state and high-contrast outlines for controls. Reserve signal for selected context,
links, focus and annotations. The Console retains its own ice and warning semantics.

Use a 1280 maximum, 12 columns above 1100, 8 through tablet, 4 below 640.
Collapse paired panels at 960. Start with 20px phone gutters. Space by
4/8/12/16/24/32/48/64/96. Hairlines, flat surfaces, 6px controls, 8px panels.
Use existing Lucide icons, consistent strokes and labels. Reuse SVG paths and
hatching in static OG plates with route title and mark. Reserve image dimensions.
Use real overview, sessions, memories and session-detail dark captures from
engineering/assets/console with captions and a neutral mat. Never invert them.
No autoplay. Use 140ms focus/hover feedback and a 220ms selected-layer transition.
Reduced motion replaces movement with an immediate state change.

## Docs and content

Keep Docus 5.15 and Nuxt 4. Restyle slots, headings, tables, callouts, code,
search dialog and outline with shared tokens. Existing Markdown, MDC, diagrams,
copy controls, status frontmatter, heading links and static index already work.
A replacement would duplicate search and content integration without improving
the core journey. Organize the index around Run locally, Integrate, Operate and
Verify. Keep the existing chapter tree, highlight the current page and expose
a compact mobile chapter drawer with separate on-page outline. Display verified
date and source beside the page state. Keep a distinct row-level status table.
Preserve search, llms.txt, sitemap, robots, releases XML and zero-runtime OG.
Add approved addresses to sitemap and generate one OG plate per route.

- Root LICENSE and NOTICE now document Apache-2.0 with earlier MIT material.
  Resolve stale MIT in Cover, Quickstart, footer and ledger fact together after
  confirmation. Preserve third-party notices. No new license interpretation.
- Docs index says evidence is recorded. Qualify as an attempt after response
  for governed sessions when configured. Describe the relay as default-off.
  Distinguish the narrow restore rehearsal from outstanding full recovery.
- Delete the five-minute CTA. Do not infer deployed HA, deadline assurance,
  deletion certification or tenant acceptance from local tests. Use the five
  ledger states verbatim. Recheck dated pages against the engineering ledger
  before updating verifiedDate. Keep numerical rules and allowlist untouched.
- Review SEO and OG descriptions alongside visible copy. Derive releases from
  generated JSON and benchmark charts from benchmark cells. No invented runs.

## Console audit and implementation decision

The directory has 96 boards. In addition to process sheets 01–06 and 93–96,
48–51 repeat filters, modes, states and search in light. The true screen and
state studies are paired by adding 45 to the dark number.

| Dark / light | Inventory |
| --- | --- |
| 07–10 / 52–55 | Login, login states, lifecycle and auth studies |
| 11–13 / 56–58 | Overview, Explore and run detail |
| 14–19 / 59–64 | Sessions, conversation, timeline, memories, evidence and raw |
| 20–24 / 65–69 | Memories, detail, retrieval, lineage and evidence |
| 25–30 / 70–75 | Agents, detail, sessions, memories, directive and configuration |
| 31–37 / 76–82 | Directives, version detail, policies, evidence, deliveries, erasure and audit |
| 38–47 / 83–92 | Platform, coverage, settings, incidents, drift, budgets, analytics, providers, MCP and access |

Overview, Sessions, Memories, Agents and Evidence in both themes share Lifecycle
(Overview, Agents, Sessions, Memories, Evidence), Context (Directives, Policies),
Investigate (Explore), Operate (Platform, Data coverage, Settings), Design
(Design system) and Platform tier. The letter I, PREVIEW chips, board footer,
Google Fonts, oversized fixed panels, simulated live controls and 2560 × 1600
overflow-hidden canvas are unsuitable for the public tour. Helio Commerce,
metrics and conversations are board examples only. Preserve the sample label
even on direct entry. Restore the theme-specific ibex mark. Remove design
navigation and internal labels. Omit unavailable screens instead of implying access.

**Tour after approval.** Overview establishes scope, Agents identifies the caller,
Sessions locates the conversation, Memories shows the index, Directives shows
version history, Evidence distinguishes capture from delivery, Explore shows
metadata and Platform explains dependency health. Match each against
services/console/shared/operator/surfaces.ts before conversion. Exclude login,
raw payloads, policy and settings previews, mutations, audit and speculative
details. The prototype uses 11/56 and 14/59, with selected board rows and the
original bucket proportions. Search filters only those samples.

Use /demo#overview through /demo#platform with a static entry shell and a
client-only lazy Vue island. Use one shared sidebar, small per-screen imports,
local fixtures and one site color-mode preference. No HTML board bundle, iframe,
networked tenant data or credential forms. Sidebar and contextual links push
history, update focus and support back/forward. Unknown fragments return to
Overview. Keep Exit, Docs and Status accessible. Enter via header, hero, real
preview, Console product page and operator guide.

Reflow instead of scaling the canvas. At 1440 and 1280 keep full navigation,
at 1024 reduce rail and optional columns, at 768 use a compact switcher and
two-column metrics, at 390 stack labelled rows and preserve touch targets.
This costs component work but keeps text selectable and readable. No new dependency.

## Trust and verification

Proposed draft after deployed-origin confirmation — “This site uses no tracking
cookies or third-party analytics. Your theme preference stays in your browser.
Following an external link takes you to another site.” Verify hosting request
logs, retention, injected scripts, storage and cookies separately. Never promise
zero collection. Recommend no consent banner while no optional tracking is
present, subject to legal review. Reassess before any analytics. Keep drafts
private until [LEGAL ENTITY], [JURISDICTION], [REGISTERED ADDRESS],
[PRIVACY EMAIL] and [SECURITY CONTACT] are confirmed.

Target WCAG 2.1 AA, 4.5 to one text and 3 to one large text, visible focus,
44px targets, skip link, semantic landmarks, text alternatives, keyboard-only
navigation, reduced motion and 200% zoom. Require mobile simulated LCP ≤2 s
and CLS ≤0.05 on built routes. Record median of three cold Lighthouse runs
on mobile and desktop before and after. Target ≤300 KiB compressed initial
Home JS, ≤1 MiB total Home transfer and ≤80 KiB incremental demo JS plus
≤24 KiB demo CSS. Measure real transfer, split by route, defer nonessential
widgets and test zero third-party requests. These are design budgets.
The static review board cannot establish Nuxt performance.

Extend e2e for all nav, menu focus and Escape, theme, CTA, social and 404
paths, redirects, each route, ledger copy and demo labels, logo, deep links,
history, no reload, absent design controls and overflow. Preserve site checks
and unchanged CI contexts. Repeat screenshot critique before Ready.

## Owner decisions

1. Approve The Cutaway, the single Product narrative and direct Releases link?
2. Keep the eight read-oriented stops and omit login, previews and raw data?
3. Approve aligning the stale license fact with LICENSE and NOTICE, without
   changing capability states or claim checks?
4. Keep the site free of analytics and optional cookies? Confirm host logging,
   retention, privacy contact, legal name, registered address and jurisdiction.
5. Which private security channel is monitored, who renews security.txt and
   what expiry should it carry? Hold publication until confirmed.

## Designer assessment

These are editorial scores for the direction, not certification. Accessibility
and speed score the proposed controls and budgets. Re-score the built site with
keyboard, assistive technology and Lighthouse evidence before marking ready.

| Dimension | Current | Proposal |
| --- | ---: | ---: |
| Five-second clarity | 3 | 5 |
| Positioning and narrative | 3 | 5 |
| Architecture and navigation | 3 | 4 |
| Typography and hierarchy | 3 | 5 |
| Color and themes | 3 | 5 |
| Layout and whitespace | 3 | 5 |
| Diagram and imagery | 3 | 5 |
| Motion and interaction | 3 | 4 |
| Responsive quality | 3 | 4 |
| Accessibility plan | 3 | 4 |
| Performance plan | 2 | 4 |
| Copy and factual honesty | 2 | 5 |
| Design system | 3 | 5 |
| Distinctiveness | 3 | 5 |
| Console tour | 1 | 4 |
| Mean | 2.73 | 4.60 |

### Screenshot-only second pass

The first mobile board lost its header to fragment scrolling, the bottom figure
label ran off the right edge, the caption wrapped awkwardly, the secondary CTA
was too long and the Overview drill-down fell below the desktop fold. Changed
fragment targets, anchored both right labels by their ends, shortened caption
and action, and moved the drill-down into the event panel. Rechecked both themes.
For implementation, test the smallest SVG label with low-vision users, add
an accessible chart data table and verify the full menu with the community
and search entries. The review sample has only two connected Console screens.
