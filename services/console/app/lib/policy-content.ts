import { useSurfaceData, type SurfaceData } from "./surface-data"
import {
  policyPreviewDiff,
  policySessionSnapshot,
  type PolicyPreviewDiff,
  type PolicySessionSnapshot,
} from "./policy-preview"

/**
 * The Policies read (board 33). `surfaces.ts` records this surface as a preview
 * with no served route, so the seam returns the labelled fixture and never
 * attempts a request. The live reader is declared anyway so the module is the one
 * place a backend is wired in later; it fails closed until then.
 */
export type PolicyPreviewData = {
  sessionSnapshot: PolicySessionSnapshot
  diff: PolicyPreviewDiff
}

export const policyPreviewFixture: PolicyPreviewData = {
  sessionSnapshot: policySessionSnapshot,
  diff: policyPreviewDiff,
}

function readPolicyLive(): Promise<PolicyPreviewData> {
  return Promise.reject(new Error("No operator policy route is served for this surface."))
}

export function usePolicyPreview(): SurfaceData<PolicyPreviewData> {
  return useSurfaceData<PolicyPreviewData>({
    surfaceKey: "policies",
    readLive: readPolicyLive,
    fixture: policyPreviewFixture,
  })
}
