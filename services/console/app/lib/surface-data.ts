import { SURFACES, type SurfaceDefinition, type SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The one surface seam (plan §2, decision D2).
 *
 * Every view reads through this composable. It decides, from the surface
 * registry, whether a view is live or a labelled preview, and it is the only
 * module that hands fixture data to a component:
 *
 * - `live`        the real read resolved
 * - `partial`     the real read resolved and the surface declared it partial
 * - `fixture`     the surface is a preview, so nothing live was attempted
 * - `unavailable` the real read failed; `data` is null
 *
 * A live surface never falls back to a fixture. That is the invariant the
 * honesty chips and `preview-policy` depend on, so it is enforced here and
 * covered by tests rather than left to each page.
 *
 * `pending` is reported separately: it means the live read has not settled yet,
 * which is not the same claim as `unavailable` and must render a skeleton, not an
 * error.
 */

export type SurfaceDataStatus = "live" | "fixture" | "unavailable" | "partial"

export type SurfaceSource =
  | { kind: "contract"; surfaceKey: SurfaceKey; label: string; contract: string | null }
  | { kind: "fixture"; surfaceKey: SurfaceKey; label: string }
  | { kind: "unavailable"; surfaceKey: SurfaceKey; label: string; contract: string | null }

export type SurfaceResolution<T> =
  | { status: "live" | "partial"; data: T; source: SurfaceSource; error: null }
  | { status: "fixture"; data: T; source: SurfaceSource; error: null }
  | { status: "unavailable"; data: null; source: SurfaceSource; error: string }

export type SurfaceDataOptions<T> = {
  surfaceKey: SurfaceKey
  /** The real read. Must never return a fixture on failure. */
  readLive: () => Promise<T>
  /** Labelled fixture for a preview surface, or the typed proposed contract. */
  fixture: T | (() => T)
  /** Declares a successful live read as partial, e.g. a sampled window. */
  isPartial?: (data: T) => boolean
  /** Reader-facing reason attached to a partial read. */
  partialReason?: string
  /** Cache key override, for a surface read in more than one component. */
  cacheKey?: string
}

export function surfaceDefinition(surfaceKey: SurfaceKey): SurfaceDefinition {
  const surface = (SURFACES as Record<string, SurfaceDefinition>)[surfaceKey]
  if (!surface) throw new Error(`Unknown surface: ${surfaceKey}`)
  return surface
}

function contractSource(surfaceKey: SurfaceKey): SurfaceSource {
  const surface = surfaceDefinition(surfaceKey)
  return {
    kind: "contract",
    surfaceKey,
    label: surface.contract ?? surface.label,
    contract: surface.contract ?? null,
  }
}

function fixtureSource(surfaceKey: SurfaceKey): SurfaceSource {
  return { kind: "fixture", surfaceKey, label: "Preview · fixtures" }
}

function unavailableSource(surfaceKey: SurfaceKey): SurfaceSource {
  const surface = surfaceDefinition(surfaceKey)
  return { kind: "unavailable", surfaceKey, label: surface.label, contract: surface.contract ?? null }
}

function readFixture<T>(fixture: T | (() => T)): T {
  return typeof fixture === "function" ? (fixture as () => T)() : fixture
}

/**
 * The reader-facing reason a read failed.
 *
 * Only values that carry a message are used: an `Error`, a thrown string, or a
 * thrown primitive. Anything else — an object with no message protocol — falls
 * back to the standard sentence rather than being coerced into `[object
 * Object]`, which names nothing a reader can act on.
 */
function errorMessage(error: unknown): string {
  const fallback = "The read failed without a message."
  if (error instanceof Error) return error.message.trim() || fallback
  if (typeof error === "string") return error.trim() || fallback
  if (typeof error === "number" || typeof error === "boolean" || typeof error === "bigint") {
    return error.toString().trim() || fallback
  }
  return fallback
}

/**
 * Pure resolution step. `availability` comes from the registry, so a caller
 * cannot promote a preview surface to live by passing a working read.
 */
export async function resolveSurfaceResult<T>(
  options: SurfaceDataOptions<T> & { availability: SurfaceDefinition["availability"] },
): Promise<SurfaceResolution<T>> {
  if (options.availability === "preview") {
    return {
      status: "fixture",
      data: readFixture(options.fixture),
      source: fixtureSource(options.surfaceKey),
      error: null,
    }
  }

  try {
    const data = await options.readLive()
    const partial = options.isPartial?.(data) ?? false
    return {
      status: partial ? "partial" : "live",
      data,
      source: contractSource(options.surfaceKey),
      error: null,
    }
  } catch (error) {
    return {
      status: "unavailable",
      data: null,
      source: unavailableSource(options.surfaceKey),
      error: errorMessage(error),
    }
  }
}

export type SurfaceData<T> = {
  status: SurfaceDataStatus
  data: T | null
  source: SurfaceSource
  /** True until the live read settles; never conflated with `unavailable`. */
  pending: boolean
  /** Reason a `partial` or `unavailable` result was reported. */
  reason: string | null
  surface: SurfaceDefinition
  refresh: () => Promise<void>
}

/**
 * Nuxt wrapper around `resolveSurfaceResult`.
 *
 * Call it from setup. The async read is created unconditionally (composables must
 * not branch on `await`), but a preview surface is never fetched: `immediate` and
 * `server` are false and the fixture is resolved synchronously, so a preview page
 * issues no request and renders no skeleton.
 */
export function useSurfaceData<T>(options: SurfaceDataOptions<T>): SurfaceData<T> {
  const surface = surfaceDefinition(options.surfaceKey)
  const preview = surface.availability === "preview"

  const asyncData = useAsyncData<SurfaceResolution<T>>(
    `surface-data:${options.cacheKey ?? options.surfaceKey}`,
    () => resolveSurfaceResult({ ...options, availability: surface.availability }),
    { immediate: !preview, server: !preview, watch: [] },
  )

  const immediate: SurfaceResolution<T> | null = preview
    ? {
        status: "fixture",
        data: readFixture(options.fixture),
        source: fixtureSource(options.surfaceKey),
        error: null,
      }
    : null

  const resolution = (): SurfaceResolution<T> | null => immediate ?? asyncData.data.value ?? null
  const pending = (): boolean =>
    !preview && (asyncData.status.value === "pending" || asyncData.status.value === "idle")
  const reason = (): string | null => {
    const current = resolution()
    if (current?.status === "unavailable") return current.error
    if (current?.status === "partial") return options.partialReason ?? "Partial data"
    return null
  }

  const refresh = async (): Promise<void> => {
    if (preview) return
    await asyncData.refresh()
  }

  // A plain object with getters: each read runs during render, so the refs it
  // touches are tracked without wrapping the surface description in a proxy.
  return {
    get status(): SurfaceDataStatus {
      return resolution()?.status ?? "unavailable"
    },
    get data(): T | null {
      return resolution()?.data ?? null
    },
    get source(): SurfaceSource {
      return resolution()?.source ?? unavailableSource(options.surfaceKey)
    },
    get pending(): boolean {
      return pending()
    },
    get reason(): string | null {
      return reason()
    },
    surface,
    refresh,
  }
}

/** The honesty label for a resolution; the chips and the banner share it. */
export function surfaceStatusLabel(status: SurfaceDataStatus): string {
  if (status === "live") return "Live"
  if (status === "partial") return "Partial data"
  if (status === "fixture") return "Preview · fixtures"
  return "Unavailable"
}
