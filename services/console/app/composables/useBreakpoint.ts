import { computed, onMounted, readonly, ref } from "vue"

/**
 * Board 94 — the responsive thresholds, once.
 *
 * The four numbers are written in `app/assets/css/main.css` as Tailwind
 * `--breakpoint-*` keys (`phone` 640, `tablet` 834, `compact` 1280, `wide` 1536)
 * and mirrored here for the few decisions that cannot be made in CSS, because
 * they change *which element exists* rather than how it looks:
 *
 * - a list renders cards below `compact`, and the table is not also in the DOM;
 * - a facet panel is inline at `wide`, a popover at `compact`, a sheet below;
 * - the preview is a column at `wide` and a drawer below.
 *
 * `tests/breakpoints.test.ts` parses the CSS and fails if these numbers drift
 * from the theme block, so the mirror cannot rot silently.
 */
export const IX_BREAKPOINTS = {
  phone: 640,
  tablet: 834,
  compact: 1280,
  laptop: 1440,
  wide: 1536,
} as const

export type IxBreakpoint = keyof typeof IX_BREAKPOINTS

/**
 * Tier of a viewport width. The name is the board's drawing that applies at
 * that width, and each drawing holds until the next threshold:
 *
 * | tier      | width        | drawing                                           |
 * |-----------|--------------|---------------------------------------------------|
 * | `wide`    | ≥ 1536       | the canvas: 248px sidebar, preview column, facets |
 * | `laptop`  | 1440 – 1535  | labelled sidebar; preview drawer, facet popover   |
 * | `compact` | 1280 – 1439  | icon rail; preview drawer, facet popover          |
 * | `tablet`  | 834 – 1279   | sidebar overlay, list cards, filter sheet         |
 * | `phone`   | < 834        | one column, cards, filter sheet, header menu      |
 *
 * `laptop` exists because the frozen Playwright suite asserts the labelled
 * sidebar at 1440×1000 (it clicks a group header by name). Board 94 only draws
 * 1280 and 1536, so the band between them is ours to place: the rail runs from
 * 1280 to 1439 and the labels return at 1440, while the preview and the facets
 * keep their compact containers until the canvas at 1536.
 */
export type IxTier = "wide" | "laptop" | "compact" | "tablet" | "phone"

/**
 * The width assumed during SSR and during the first client render.
 *
 * 1280 is the design's own review width and the Playwright default, so the
 * server and the hydrating client agree on the tree. The real width is read
 * once on mount; the shell is never rendered from a guess, and a narrow
 * viewport swaps to its tier after hydration rather than mid-hydration.
 */
export const IX_SSR_WIDTH = IX_BREAKPOINTS.compact

export function resolveTier(width: number): IxTier {
  if (width >= IX_BREAKPOINTS.wide) return "wide"
  if (width >= IX_BREAKPOINTS.laptop) return "laptop"
  if (width >= IX_BREAKPOINTS.compact) return "compact"
  if (width >= IX_BREAKPOINTS.tablet) return "tablet"
  return "phone"
}

/**
 * One listener for the whole app.
 *
 * `document.documentElement.clientWidth` excludes the classic scrollbar, which
 * is the same viewport width the CSS media queries evaluate against — reading
 * `window.innerWidth` here would put the script and the stylesheet one
 * scrollbar apart at the exact thresholds.
 */
const viewportWidth = ref<number>(IX_SSR_WIDTH)
let installed = false

function installViewportTracking(): void {
  if (installed || typeof window === "undefined") return
  installed = true
  const sync = (): void => {
    viewportWidth.value = document.documentElement.clientWidth
  }
  sync()
  window.addEventListener("resize", sync, { passive: true })
  window.addEventListener("orientationchange", sync, { passive: true })
}

/**
 * Reactive breakpoint state for the console shell.
 *
 * Returns the tier plus the handful of derived questions the components ask, so
 * no component has to compare a number itself.
 */
export function useBreakpoint() {
  onMounted(installViewportTracking)

  const tier = computed<IxTier>(() => resolveTier(viewportWidth.value))

  return {
    width: readonly(viewportWidth),
    tier,
    /** 1536+: the design canvas. */
    isWide: computed(() => tier.value === "wide"),
    /** 1280–1439: the sidebar is an icon rail. */
    isRail: computed(() => tier.value === "compact"),
    /** < 1280: the sidebar is an overlay and lists render cards. */
    belowCompact: computed(() => tier.value === "tablet" || tier.value === "phone"),
    /** < 834: one column, filter sheet, header menu. */
    belowTablet: computed(() => tier.value === "phone"),
    /** < 640: the tightest gutter and a stacked footer. */
    isNarrowPhone: computed(() => viewportWidth.value < IX_BREAKPOINTS.phone),
    /** Facets: inline at 1536+, popover from 1280, sheet below. */
    facetPlacement: computed<"inline" | "popover" | "sheet">(() => {
      if (tier.value === "wide") return "inline"
      if (tier.value === "compact" || tier.value === "laptop") return "popover"
      return "sheet"
    }),
    /** Lists: table at 1280+, cards below (never both). */
    listShape: computed<"table" | "cards">(() =>
      tier.value === "tablet" || tier.value === "phone" ? "cards" : "table",
    ),
    /** Preview: a column at 1536+, a drawer below. */
    previewShape: computed<"column" | "drawer">(() => (tier.value === "wide" ? "column" : "drawer")),
  }
}
