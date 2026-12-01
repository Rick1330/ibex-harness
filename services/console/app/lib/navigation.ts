import type { Component } from "vue"
import {
  Activity,
  BadgeCheck,
  Bot,
  ChartColumn,
  Compass,
  Database,
  History,
  KeyRound,
  Layers,
  LayoutGrid,
  MessagesSquare,
  Palette,
  Plug,
  ScrollText,
  Server,
  Settings,
  ShieldCheck,
  TriangleAlert,
  Wallet,
  Wrench,
} from "@lucide/vue"
import {
  CORE_GROUPS,
  SURFACES,
  type SurfaceDefinition,
  type SurfaceKey,
  type SurfaceTier,
} from "~~/shared/operator/surfaces"

export type NavAvailability = "live" | "preview"
export type NavPhase = "A" | "B1" | "B2"

export type NavItem = {
  key: SurfaceKey
  label: string
  to: string
  icon: Component
  tier: SurfaceTier
  group: string
  availability: NavAvailability
  phase: NavPhase
  question: string
}

export type NavGroup = {
  label: string
  items: NavItem[]
}

export type AreaRailLink = {
  label: string
  to: string
  hint?: string
  preview?: boolean
}

export type AreaRail = {
  label: string
  note: string
  links: AreaRailLink[]
}

const icons: Record<SurfaceKey, Component> = {
  overview: LayoutGrid,
  agents: Bot,
  sessions: MessagesSquare,
  memories: Database,
  evidence: BadgeCheck,
  directives: ScrollText,
  policies: ShieldCheck,
  explore: Compass,
  platform: Server,
  settings: Settings,
  incidents: TriangleAlert,
  drift: Activity,
  audit: History,
  budgets: Wallet,
  analytics: ChartColumn,
  providers: Plug,
  "mcp-tools": Wrench,
  access: KeyRound,
}

/**
 * Presentation order inside a navigation group. Surface status and grouping
 * come from `SURFACES`; only the order is a navigation concern.
 */
const coreOrder: SurfaceKey[] = [
  "overview",
  "agents",
  "sessions",
  "memories",
  "evidence",
  "directives",
  "policies",
  "explore",
  "platform",
  "settings",
]

function toNavItem(key: SurfaceKey, surface: SurfaceDefinition): NavItem {
  return {
    key,
    label: surface.label,
    to: surface.path,
    icon: icons[key],
    tier: surface.tier,
    group: surface.group,
    availability: surface.availability,
    phase: surface.phase,
    question: surface.question,
  }
}

const navByKey = new Map<SurfaceKey, NavItem>(
  (Object.entries(SURFACES) as [SurfaceKey, SurfaceDefinition][]).map(([key, surface]) => [
    key,
    toNavItem(key, surface),
  ]),
)

function orderedCore(key: SurfaceKey): NavItem {
  const item = navByKey.get(key)
  if (!item) throw new Error(`Unknown core surface: ${key}`)
  return item
}

export const primaryNavigation: NavGroup[] = CORE_GROUPS.map((label) => ({
  label,
  items: coreOrder.filter((key) => navByKey.get(key)?.group === label).map(orderedCore),
}))

export const platformNavigation: NavItem[] = (
  Object.entries(SURFACES) as [SurfaceKey, SurfaceDefinition][]
)
  .filter(([, surface]) => surface.tier === "platform")
  .map(([key, surface]) => toNavItem(key, surface))

export const footerNavigation = [
  {
    label: "Documentation",
    href: "https://ibexharness.com/docs",
  },
  {
    label: "Status and evidence",
    href: "https://ibexharness.com/docs/architecture/status-and-evidence",
  },
] as const

export const areaRails: Record<string, AreaRail> = {
  "/explore": {
    label: "Explore area",
    note: "Saved views live in the URL and can be copied like any other console link.",
    links: [
      { label: "All runs", to: "/explore", hint: "No status filter" },
      { label: "Errors", to: "/explore?status=error", hint: "Reported errors" },
      { label: "Healthy", to: "/explore?status=ok", hint: "Reported ok" },
      { label: "Latest 25", to: "/explore?limit=25", hint: "Smaller page" },
    ],
  },
  "/sessions": {
    label: "Session lenses",
    note: "Preview only. No session read model is connected.",
    links: [
      { label: "Timeline", to: "/sessions#timeline", preview: true },
      { label: "Trajectory", to: "/sessions#trajectory", preview: true },
      { label: "Inspector", to: "/sessions#inspector", preview: true },
    ],
  },
}

export const allNavigationItems: NavItem[] = [...primaryNavigation.flatMap((group) => group.items), ...platformNavigation]
export function findNavigationItem(path: string): NavItem | null {
  return (
    allNavigationItems
      .filter((item) => (item.to === "/" ? path === "/" : path === item.to || path.startsWith(`${item.to}/`)))
      .sort((left, right) => right.to.length - left.to.length)[0] ?? null
  )
}

export function navigationGroupFor(item: NavItem): string {
  return item.group
}

/**
 * Post-login return target. Only same-origin application paths are accepted;
 * absolute URLs, protocol-relative URLs, API routes, control characters, and
 * the auth pages themselves fall back to the overview so `?next=` cannot become
 * an open redirect or loop back into the login page.
 */
const LOGIN_EXCLUDED_PREFIXES = ["/login", "/logout", "/api/", "/_nuxt/", "/__nuxt"]

export function safeLoginNext(value: unknown): string {
  const candidate = Array.isArray(value) ? value[0] : value
  if (typeof candidate !== "string") return "/"
  if (!candidate.startsWith("/") || candidate.startsWith("//")) return "/"
  const hasControlCharacter = [...candidate].some((character) => {
    const code = character.codePointAt(0) ?? 0
    return code < 0x20 || code === 0x7f
  })
  if (candidate.includes("\\") || hasControlCharacter) return "/"

  const path = candidate.split(/[?#]/, 1)[0] ?? ""
  if (path.split("/").includes("..")) return "/"
  const excluded = LOGIN_EXCLUDED_PREFIXES.some(
    (prefix) => path === prefix.replace(/\/$/, "") || path.startsWith(prefix),
  )
  return excluded ? "/" : candidate
}

/**
 * The sign-in page, returning to `next` after authentication.
 *
 * `next` is sanitised by `safeLoginNext`, so a refusal state cannot turn this
 * link into an open redirect or a loop back into the auth pages. The overview
 * needs no `next`: it is the login page's own default destination.
 */
export function loginHref(next: unknown = "/"): string {
  const target = safeLoginNext(next)
  return target === "/" ? "/login" : `/login?next=${encodeURIComponent(target)}`
}

/* -------------------------------------------------------------------------- */
/* v2 shell navigation (design spec §4)                                        */
/* -------------------------------------------------------------------------- */

/**
 * The sidebar is a shell concern, not a surface registry concern.
 *
 * `SURFACES` stays untouched (plan D5): the v2 groups are assembled here from the
 * registry plus three nav-only entries. `/coverage` reads the existing `platform`
 * surface; the design system page is development-only and carries no surface at
 * all; the audit log is a platform-tier surface that the design files under
 * Lifecycle › Evidence (plan §4), so it appears there while its tier is unchanged.
 */
export type ShellNavItem = {
  /** Stable key for tests and for the persisted group state. */
  key: string
  label: string
  to: string
  icon: Component
  availability: NavAvailability
  tier: SurfaceTier
}

export type ShellNavGroup = {
  key: string
  label: string
  items: ShellNavItem[]
  defaultOpen: boolean
}

const navOnlyIcons = {
  coverage: Layers,
  "design-system": Palette,
} as const

const navOnly: Record<"coverage" | "design-system", ShellNavItem> = {
  coverage: {
    key: "coverage",
    label: "Data coverage",
    to: "/coverage",
    icon: navOnlyIcons.coverage,
    // Same live `platform` surface as `/platform`; not a new claim.
    availability: "live",
    tier: "core",
  },
  "design-system": {
    key: "design-system",
    label: "Design system",
    to: "/design-system",
    icon: navOnlyIcons["design-system"],
    availability: "live",
    tier: "core",
  },
}

function shellItem(key: SurfaceKey): ShellNavItem {
  const item = navByKey.get(key)
  if (!item) throw new Error(`Unknown core surface: ${key}`)
  return { key, label: item.label, to: item.to, icon: item.icon, availability: item.availability, tier: item.tier }
}

const SHELL_GROUP_KEYS: Array<{ key: string; label: string; items: ShellNavItem[]; defaultOpen: boolean }> = [
  {
    key: "lifecycle",
    label: "Lifecycle",
    items: [
      shellItem("overview"),
      shellItem("agents"),
      shellItem("sessions"),
      shellItem("memories"),
      shellItem("evidence"),
      shellItem("audit"),
    ],
    defaultOpen: true,
  },
  {
    key: "context",
    label: "Context",
    items: [shellItem("directives"), shellItem("policies")],
    defaultOpen: true,
  },
  {
    key: "investigate",
    label: "Investigate",
    items: [shellItem("explore")],
    defaultOpen: true,
  },
  {
    key: "operate",
    label: "Operate",
    items: [shellItem("platform"), navOnly.coverage, shellItem("settings")],
    defaultOpen: true,
  },
]

/** Development-only: the component gallery is not a product surface. */
export const designNavigation: ShellNavGroup[] = import.meta.dev
  ? [{ key: "design", label: "Design", items: [navOnly["design-system"]], defaultOpen: true }]
  : []

export const shellNavigation: ShellNavGroup[] = [...SHELL_GROUP_KEYS, ...designNavigation]

/** Collapsed by default: the Platform tier is not part of the memory console. */
export const platformTierNavigation: ShellNavGroup = {
  key: "platform",
  label: "Platform tier",
  // Audit belongs to Lifecycle › Evidence (plan §4), so it is not repeated here.
  items: platformNavigation.filter((item) => item.key !== "audit").map((item) => ({
    key: item.key,
    label: item.label,
    to: item.to,
    icon: item.icon,
    availability: item.availability,
    tier: item.tier,
  })),
  defaultOpen: false,
}

export const allShellNavigationItems: ShellNavItem[] = [
  ...shellNavigation.flatMap((group) => group.items),
  ...platformTierNavigation.items,
]

/**
 * Child routes that are pages of their own, keyed by the surface they belong to.
 *
 * A section is the deepest static page in a path, and it is added *under* the
 * surface rather than replacing it: `/evidence/deliveries` reads
 * `Lifecycle › Evidence › Deliveries` (board 35). A deeper segment under a
 * section is that page's record: `/evidence/erasure/:receiptId` reads
 * `Lifecycle › Evidence › Erasure › <id>` (board 36).
 */
const SECTION_LABELS: Record<string, Record<string, string>> = {
  "/explore": { t: "Trace runs", r: "Run detail" },
  "/evidence": { deliveries: "Deliveries", audit: "Audit log", erasure: "Erasure" },
  "/policies": { rules: "Rules", snapshots: "Snapshots", compare: "Compare snapshots", resolve: "Resolve a run" },
  "/audit": { events: "Events", integrity: "Integrity", objects: "Objects" },
  "/drift": { baselines: "Baselines", monitors: "Monitors", signals: "Signals" },
}

/**
 * Tabs under a record, keyed by the surface whose detail route owns them. A tab
 * is scoped to its surface: `history` labels a memory tab and says nothing about
 * an agent's second segment.
 */
const DETAIL_TABS: Record<string, Record<string, string>> = {
  "/sessions": {
    timeline: "Timeline",
    conversation: "Conversation",
    memories: "Memories",
    evidence: "Evidence",
    raw: "Raw",
  },
  "/memories": {
    history: "History",
    retrievals: "Retrievals",
    lineage: "Lineage",
    evidence: "Evidence",
  },
  "/agents": {
    behavior: "Behavior",
    sessions: "Sessions",
    memories: "Memories",
    directive: "Directive",
    configuration: "Configuration",
  },
}

export type Breadcrumb = {
  group: string
  /**
   * The surface a page-level child route lives under, or null when the crumb is
   * the surface itself.
   *
   * `/evidence/deliveries` is `Lifecycle › Evidence › Deliveries`: the surface
   * (`Evidence`) is kept and the child page (`Deliveries`) is added after it.
   * Replacing the surface with the child lost the level that says where the page
   * belongs, which is the whole job of the middle crumb.
   */
  parent: string | null
  /**
   * The page crumb: the surface label, or the label of the page-level child route
   * beneath it.
   */
  label: string
  /**
   * Object for a detail route: the record's display label when a page published
   * one, otherwise the identifier from the address bar.
   */
  object: string | null
  /** True while `object` is the address-bar identifier, drawn in mono. */
  objectIsId: boolean
  /** Tab beneath a detail route, when the route has one. */
  tab: string | null
}

/**
 * A segment outside the label maps still gets a readable crumb.
 *
 * A renamed or newly added tab must degrade to `Unknown tab`, never to a blank
 * crumb and never to the raw `unknown-tab` slug.
 */
export function humaniseSegment(segment: string): string {
  const words = segment.replace(/[-_]+/g, " ").trim()
  if (!words) return segment
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}`
}

/** A malformed percent-escape in the address bar must not throw during render. */
function decodeSegment(segment: string): string {
  try {
    return decodeURIComponent(segment)
  } catch {
    return segment
  }
}

/**
 * Drop trailing slashes in one pass.
 *
 * The breadcrumb is built from the address bar, so this runs on arbitrary
 * input. The regular expression it replaces (`\/+$`) backtracked once per slash
 * for a path with no trailing slash, which is quadratic in a path made of
 * slashes — a bounded scan of the tail is linear and cannot be steered.
 */
function withoutTrailingSlashes(path: string): string {
  let end = path.length
  while (end > 0 && path[end - 1] === "/") end -= 1
  return path.slice(0, end)
}

/**
 * `Group › [Surface ›] Page [› Object] [› Tab]` (design spec §4).
 *
 * The page crumb is the deepest static route: the surface itself, or the
 * page-level child route beneath it — and when it is a child, the surface it sits
 * under stays in `parent` instead of being replaced. The object is the record
 * segment, and the tab is the segment under a record. Only the path and the label
 * maps are read: nothing here fetches, so a crumb never costs a request. An
 * unknown shape keeps the surface crumb rather than inventing a group.
 */
export function breadcrumbFor(path: string): Breadcrumb {
  const clean = withoutTrailingSlashes(path) || "/"

  const ownItem = allShellNavigationItems
    .filter((item) => (item.to === "/" ? clean === "/" : clean === item.to || clean.startsWith(`${item.to}/`)))
    .sort((left, right) => right.to.length - left.to.length)[0]

  const item = ownItem ?? findNavigationItem(clean)
  if (!item) {
    return { group: "Workspace", parent: null, label: "Console", object: null, objectIsId: true, tab: null }
  }

  const group =
    shellNavigation.find((candidate) => candidate.items.some((entry) => entry.key === item.key))?.label ??
    platformTierNavigation.label

  const rest = item.to === "/" ? [] : clean.slice(item.to.length).split("/").filter(Boolean)
  const surface = { group, parent: null, label: item.label, object: null, objectIsId: true, tab: null } as const

  const tabs = DETAIL_TABS[item.to]
  if (tabs) {
    const [record, tabSegment] = rest
    if (record === undefined) return { ...surface }
    return {
      group,
      parent: null,
      label: item.label,
      object: decodeSegment(record),
      objectIsId: true,
      tab: tabSegment === undefined ? null : (tabs[tabSegment] ?? humaniseSegment(decodeSegment(tabSegment))),
    }
  }

  const section = rest[0]
  if (section === undefined) return { ...surface }

  const sectionLabel = SECTION_LABELS[item.to]?.[section]
  if (sectionLabel === undefined) {
    // Not a page of this surface, so it can only be the record it owns.
    return { group, parent: null, label: item.label, object: decodeSegment(section), objectIsId: true, tab: null }
  }

  const record = rest.at(-1)
  return {
    group,
    parent: item.label,
    label: sectionLabel,
    object: rest.length > 1 && record !== undefined ? decodeSegment(record) : null,
    objectIsId: true,
    tab: null,
  }
}
