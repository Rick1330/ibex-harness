# Research memo · 29 December 2026

## What a visitor sees

Baseline at 6343235cd, local static build in Chromium, fresh light and dark contexts.
The [before captures](before/) cover 1440 × 900 and 390 × 844. Findings concern what is visible.
There is no bounce-rate study or user test.

- **Home.** The lime frame, black inset and opposite-theme request inspector compete.
  The panel stays black even in light mode. The strongest noun in the headline is
  “control”, but the useful distinction, tenant scope, sits in much smaller type.
  The visual starts well above the copy. At 390 the inspector starts below both
  stacked buttons. Keep its keyboard tabs and real request. Remove the unsupported
  five-minute promise and stale MIT label. Show who can recall which memories first.
- **Benchmarks.** A large slogan, then another headline, then a chart. At 390 only
  the beginning of the first plot fits. The horizontal category row disguises the
  breadth of datasets. Keep the workload, provider exclusion, data links and units.
  Lead with the question the run answers and expose a native selector on mobile.
- **Releases.** Docs and Releases are easy to find in the desktop header. Small
  uppercase links disappear into the mobile menu. The release summary gives equal
  weight to totals and a month/day without a year. Raw commit titles give maintainers
  credit but bury upgrade decisions. Keep version anchors, comparisons and RSS.
- **Blog.** Large centered introduction repeats the subject of a very short index.
  At phone width an abstract numbered cover consumes the rest of the fold before the
  featured title. Lead with the title and the engineering question. Keep dated essays.
- **Status and evidence** at /docs/architecture/status-and-evidence. Useful sticky
  outline and readable measure. The implemented page badge above provisional content
  can imply all rows passed. On mobile two navigation rows precede the title. Separate
  document verification from capability state and offer a direct jump to the table.
- **Across pages.** The local font pair, headings and disciplined grid hold up. Small
  muted chart legends and pale rules need contrast checks. The black selected nav tab
  is clear. No page-level overflow in the sampled widths. Recheck focus and zoom,
  especially copy, tabs and menu. No dedicated product path, community hub, disclosure
  or legal navigation. Search, a GitHub icon and editorial posts cannot fill those jobs.
  Home requested about 2.11 MB of script transfers in the uncompressed local static
  harness (Resource Timing, cold desktop, through network idle). No external requests
  observed in this matrix. This is neither CDN weight nor a Lighthouse score.

## Peer field notes

All links accessed 2026-12-29. First proof means the hero or first adjacent proof
in loaded document order. Fold placement varies. A dash means absent in the
examined material. No conclusions about private services or compliance.

| Site | Hero and first proof | Navigation, product, community and footer | Borrow | Reject |
| --- | --- | --- | --- | --- |
| [Langfuse](https://langfuse.com/) | Open agent evals and tracing, product walkthrough | Product, resources with changelog and example project, solutions, docs and self-hosting. SDKs, OSS, Discord, company security and legal tail | Inspectable example | Cycling proof |
| [Helicone](https://www.helicone.ai/) | AI reliability, backing marks then request dashboard | Docs first, pricing, models, stats, tools, GitHub. Integration links, blog, community, changelog, terms, privacy and Discord below. Security link unclear | Request as evidence | Generic reliability pitch |
| [Braintrust](https://www.braintrust.dev/) | Observability agent, launch message and trace workflow | Observe, evaluate, discover. Docs and open research in resources, customers and pricing. Signup ends retrieved page. Community, changes and legal not visible there | Verbs tied to tasks | Signup before inspection |
| [Portkey](https://portkey.ai/) | Gateway transition announcement with architecture illustration | Documentation and login, webinar and contact, compact privacy, cookies, terms and DPA footer. No OSS or release journey visible | One architecture view | Sales-only exit |
| [Linear](https://linear.app/) | Planning through review, populated workbench | Product, resources, customers, pricing, Now, contact, direct docs. Features include security and changelog. Community and GitHub under Connect, legal separate | Working view in context | Dense desktop view on a phone |
| [Vercel](https://vercel.com/) | Agent infrastructure, deployment action and product paths | Product families, resources with docs, changes and community, enterprise, pricing. OSS program, trust, status, social, theme below | Group trust links | Large multi-level menu |
| [Supabase](https://supabase.com/) | Fast start and scale, Postgres and framework examples | Product modules, docs, project start, templates. Developers houses changelog and RSS, community has contribution links, company links legal and security.txt | Pair code with docs | Scale promise |
| [Resend](https://resend.com/) | Developer email, customer strip then SDK examples | Features, company, help, direct docs, pricing. Footer separates changes and security, help/legal, events and open source | Category and audience in one breath | Borrowed authority from logos |
| [Modal](https://modal.com/) | AI compute primitives, workload examples | Product by workload, docs and examples. Resources include changelog and Slack, then tools, company, privacy and terms. No prominent OSS or disclosure path seen | Workload-led entry | Repeated announcement |
| [Clerk](https://clerk.com/) | Identity for people and agents, copyable install prompt and adoption proof | Agent setup and framework SDKs. Docs, changelog and feedback under resources, company and legal with security and cookies. No prominent community forum seen | Immediate integration action | Unreviewed agent prompt |

### Three navigation decisions

Langfuse splits product, resources and solutions because it has multiple evaluation
workflows. IBEX needs one request story and an accessible sample instead of verticals.
Linear pairs a visible Docs link with Product and Resources but leaves Changelog below.
Keep Docs and promote Releases because self-hosters need upgrade evidence.
Modal divides compute by workload and puts Slack and changes in Resources.
Group IBEX by evaluator tasks instead, with Community visible and no sales funnel.

### Trust references

[Resend privacy](https://resend.com/legal/privacy-policy) and
[terms](https://resend.com/legal/terms-of-service) use dated, navigable sections.
[Security](https://resend.com/security) separates controls from policy. Borrow that
separation and omit certifications. [Vercel privacy](https://vercel.com/legal/privacy-policy)
defines scope, its [cookie policy](https://vercel.com/legal/cookie-policy) includes
local storage and choices, and [security](https://vercel.com/security) describes
product controls. Distinguish a static visit from operating a private deployment.

## Hypotheses to test in review

1. Naming tenant-scoped agent memory first improves unaided category recall.
2. Showing discarded candidates helps engineers explain the token limit.
3. A direct quickstart beats a time estimate for finding the first request.
4. A visible sample tour reduces the need to install before evaluating.
5. Adjacent local and provisional labels reduce mistaken hosted assumptions.
6. A version summary above the commit list improves upgrade decisions.
7. A task-first docs index reduces backtracking between guides and reference.
8. A workload selector makes benchmark limitations easier to find on phones.
9. A text-first blog index exposes the first article without scrolling.
10. Separating public questions from private disclosure reduces misdirected reports.

Test with a five-second recall prompt, then ask visitors to find a scoped request,
a deferred capability, an upgrade diff, the demo exit and the private reporting path.
