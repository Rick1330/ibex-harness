import { computed } from "vue"

import { contentModeLabel } from "@/lib/shell-state"
import { useSurfaceData } from "@/lib/surface-data"
import type { ProposedContentModeState } from "@/lib/v2-contracts"
import { fixtures } from "@/lib/v2-fixtures"

/**
 * The effective capture policy for the top-bar chip.
 *
 * Capture policy is a proposed contract: no route serves it, so the read goes
 * through the seam on the `settings` surface (preview) and is reported as a
 * fixture. `readLive` exists only so the seam has a live path; a preview surface
 * never calls it.
 *
 * This composable is the only place that hands the chrome fixture to a component,
 * so the chip cannot import fixture data itself.
 */
export function useCapturePolicy() {
  const policy = useSurfaceData<ProposedContentModeState>({
    surfaceKey: "settings",
    cacheKey: "content-mode",
    readLive: async () => {
      throw new Error("Capture policy is not part of a served contract yet.")
    },
    fixture: fixtures.contentModeState,
  })

  const state = computed(() => policy.data)
  const label = computed(() =>
    state.value ? contentModeLabel(state.value.org_default, state.value.reveal_audited) : "Content: unavailable",
  )
  const overrides = computed(() =>
    Object.entries(state.value?.agent_overrides ?? {}).map(([agent, mode]) => ({
      agent,
      mode: mode === "full_content" ? "full content" : "metadata only",
    })),
  )

  return { policy, state, label, overrides }
}
