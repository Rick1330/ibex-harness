# IBEX Console v2: design record

This folder is the committed design record for the console redesign: the spec, the tokens, and
the decisions and deviations that were taken while implementing them. It lives under `engineering/` because
the repository's layout guard keeps durable documentation there; the console imports nothing from it.

## What's in here

| File | Purpose |
|---|---|
| `tokens.css` | The design's exact colour tokens (dark + light), ready to paste into `services/console/app/assets/css/main.css` |
| `DESIGN-SPEC.md` | Layout, type, component specs, page-by-page map (page → Nuxt route → file), honesty rules |
| `AGENTS-console-redesign.md` | Rules file OpenCode must follow for this job |
| `prompts/00…10-*.md` | The prompts you paste, in order, one per session |
| `WAVE-BRIEF.md` | The conventions every wave follows: file layers, honesty rules, primitives, gates |
| `IMPLEMENTATION-PLAN.md` | Decisions D1–D9 and the order of work |
| `CONFORMANCE.md` | Where the shipped console deliberately differs from a board, and why |

## Why this is easier than it sounds
The design is not in a different stack. The repo is already **Nuxt 4 + Tailwind 4 + shadcn-vue (reka-ui) + Lucide icons + a hand-rolled table + Geist**, and `main.css` already maps `--ix-*` tokens into Tailwind colors. OpenCode rebuilds each page as Vue components using the existing tokens and primitives; the retired boards were never code to copy.

## Do this, in this order

### 0. Prepare (10 minutes, by you)
1. In the repo: `git checkout -b redesign/console-v2`.
2. Copy this folder to `services/console/engineering/console-v2/` (or anywhere; just tell OpenCode the path).
3. Copy `AGENTS-console-redesign.md` to `services/console/AGENTS.md` (OpenCode reads `AGENTS.md` automatically; the repo root one still applies and takes precedence on security).
4. Make sure it runs: `cd services/console && pnpm i && pnpm test && pnpm typecheck`. Note any failures that exist **before** you start, so they aren't blamed on the redesign.
5. In OpenCode, use a strong model for prompts 00–03 and 05 (they are structural). Weaker/cheaper models are fine for 06–10.

### 1. Run the prompts one session each
Start a **fresh session per prompt** (long sessions drift). After each: run `pnpm lint && pnpm typecheck && pnpm test`, open the page in `pnpm dev`, compare against `DESIGN-SPEC.md` at 2560×1600 and 1440×900, then commit.

| # | Prompt | Result | Commit |
|---|---|---|---|
| 00 | `00-audit.md` | Written audit: current vs design, per page. **No code changes.** | `docs: console v2 audit` |
| 01 | `01-tokens-and-shell.md` | Tokens, fonts, sidebar, top bar, theme toggle | `feat(console): v2 tokens and shell` |
| 02 | `02-primitives.md` | Badge, chip, table row, panel, KPI, verdict, query bar, "not exposed" marker | `feat(console): v2 primitives` |
| 03 | `03-filtering.md` | Query bar, facet panel, saved views, URL state, time range | `feat(console): filter system` |
| 04 | `04-sessions.md` | Sessions list + session detail tabs (conversation, timeline, memories, evidence, raw) | one commit per tab |
| 05 | `05-memories-agents.md` | Memories (list + 4 sub-tabs), Agents (list + 5 tabs) | per page |
| 06 | `06-overview-explore.md` | Overview, Explore, run detail | per page |
| 07 | `07-governance.md` | Directives, Evidence, deliveries, erasure receipt, audit | per page |
| 08 | `08-platform-tier.md` | Policies, Settings, Incidents, Drift, Budgets, Analytics, Providers, MCP tools, Access, Coverage | per page |
| 09 | `09-login-and-auth-states.md` | Login + states + 401/403 handling. **Security review required.** | one commit |
| 10 | `10-a11y-responsive-light.md` | Light theme, keyboard map, responsive, final QA | one commit |

### 2. Rules that keep quality high
- **One page per commit.** Review the diff yourself; never let it do "all pages" in one go.
- **Never accept** changes to `shared/operator/*`, `server/`, auth code, `e2e/*`, or lint/typecheck configs unless the prompt asked for it. If OpenCode proposes it, stop and ask why.
- If a design element needs data the contract doesn't expose, the correct output is the **dashed "not exposed" marker** (see spec), not invented data.
- Screenshots are the acceptance test. Use Playwright (already in the repo) to screenshot each page and compare to `DESIGN-SPEC.md`.

### 3. Final check
`pnpm lint && pnpm typecheck && pnpm test && pnpm check:surfaces && pnpm test:e2e`, then open the PR.

## Note on screenshots

The half-size PNG screenshots were never committed: they were renders of the HTML boards, which
have been removed. The boards were never the source of truth; `DESIGN-SPEC.md`, `tokens.css` and
`CONFORMANCE.md` are the retained requirements. Regenerate images from the implemented console if
a model needs them. The boards remain recoverable at commit `5c9b827b` (`git archive 5c9b827b engineering/console-v2/reference | tar -x`). The original handoff folder is excluded from git locally.
