import {
  ACCESS_CAPABILITIES,
  ACCESS_KEYS,
  ACCESS_MATRIX,
  ACCESS_MEMBERS,
  ACCESS_ROLES,
  ACCESS_SESSIONS,
  accessNotes,
  type AccessKey,
  type AccessMember,
  type AccessSession,
} from "@/lib/access-preview"
import { useSurfaceData, type SurfaceData } from "@/lib/surface-data"

/**
 * The Access surface, board 47.
 *
 * `operator.access` is the intended contract and `shared/operator/surfaces.ts`
 * records `/access` as a platform-tier preview with no served route. The fixture is
 * the recorded one this console already shipped: six keys by prefix only, four
 * members, four sessions and a static role matrix. It moves behind the seam here so
 * the view no longer imports a fixture module directly, and so the surface's
 * status, not the page, decides what is rendered.
 *
 * Content reveal is a role property in the board, not a per-member field. It is
 * modelled here as a role map rather than derived at render time, because deriving
 * a permission from a capability bitmap inside a component is how a UI starts
 * claiming an authorization result it does not have.
 */

export const ACCESS_SURFACE_KEY = "access" as const
export const ACCESS_CONTRACT = "operator.access.keys.v1 + operator.access.members.v1"

export type AccessReveal = "allowed, audited" | "allowed, with reason" | "metadata only"

export type AccessSurface = {
  keys: AccessKey[]
  members: AccessMember[]
  sessions: AccessSession[]
  roles: readonly string[]
  capabilities: readonly string[]
  matrix: boolean[][]
  reveal: Record<string, AccessReveal>
}

export const ACCESS_FIXTURE: AccessSurface = {
  keys: ACCESS_KEYS,
  members: ACCESS_MEMBERS,
  sessions: ACCESS_SESSIONS,
  roles: ACCESS_ROLES,
  capabilities: ACCESS_CAPABILITIES,
  matrix: ACCESS_MATRIX,
  reveal: {
    Owner: "allowed, audited",
    Admin: "allowed, audited",
    Operator: "allowed, with reason",
    Analyst: "metadata only",
    Viewer: "metadata only",
  },
}

/**
 * The read a served route would perform. No route is served, so it throws; the
 * seam never calls it while the registry says `preview`.
 */
export async function readLiveAccessSurface(): Promise<AccessSurface> {
  throw new Error(`${ACCESS_CONTRACT} is design-only: no operator route is served for keys, members or sessions.`)
}

export function useAccessSurface(): SurfaceData<AccessSurface> {
  return useSurfaceData<AccessSurface>({
    surfaceKey: ACCESS_SURFACE_KEY,
    readLive: readLiveAccessSurface,
    fixture: ACCESS_FIXTURE,
  })
}

export { accessNotes }
