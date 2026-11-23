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

const TAB_LABELS: Record<string, string> = {
  timeline: "Timeline",
  memories: "Memories",
  evidence: "Evidence",
  raw: "Raw",
  retrievals: "Retrievals",
  lineage: "Lineage",
  conversation: "Conversation",
  behavior: "Behavior",
  sessions: "Sessions",
  directive: "Directive",
  configuration: "Configuration",
  deliveries: "Deliveries",
  events: "Events",
  integrity: "Integrity",
  objects: "Objects",
  baselines: "Baselines",
  monitors: "Monitors",
  signals: "Signals",
}

const TAB_SEGMENTS = new Set(Object.keys(TAB_LABELS))

export type Breadcrumb = {
  group: string
  label: string
  /** Object identifier for a detail route, mono in the breadcrumb. */
  object: string | null
  /** Tab beneath a detail route, when the route has one. */
  tab: string | null
}

/**
 * `Group › Page [› Object] [› Tab]` (design spec §4).
 *
 * Detail routes are recognised by the segments after the list path: the first is
 * the object, a known second segment is the tab. Unknown shapes keep the list
 * crumb, which is better than inventing a group.
 */
export function breadcrumbFor(path: string): Breadcrumb {
  const clean = path.replace(/\/+$/, "") || "/"

  if (clean.startsWith("/explore/t/")) {
    return { group: "Investigate", label: "Trace runs", object: clean.slice("/explore/t/".length), tab: null }
  }
  if (clean.startsWith("/explore/r/")) {
    return { group: "Investigate", label: "Run detail", object: clean.slice("/explore/r/".length), tab: null }
  }

  const ownItem = allShellNavigationItems
    .filter((item) => (item.to === "/" ? clean === "/" : clean === item.to || clean.startsWith(`${item.to}/`)))
    .sort((left, right) => right.to.length - left.to.length)[0]

  const item = ownItem ?? findNavigationItem(clean)
  if (!item) return { group: "Workspace", label: "Console", object: null, tab: null }

  const group =
    shellNavigation.find((candidate) => candidate.items.some((entry) => entry.key === item.key))?.label ??
    platformTierNavigation.label

  const rest = item.to === "/" ? [] : clean.slice(item.to.length).split("/").filter(Boolean)
  const object = rest[0] ? decodeURIComponent(rest[0]) : null
  const tabSegment = rest.length > 1 ? rest[rest.length - 1] : undefined
  const tab = tabSegment && TAB_SEGMENTS.has(tabSegment) ? (TAB_LABELS[tabSegment] ?? null) : null

  return { group, label: item.label, object, tab }
}
