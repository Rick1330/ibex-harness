<script setup lang="ts">
import { computed } from "vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import { capturePolicyRows } from "@/lib/evidence-view"
import type { OperatorEvidenceSummary } from "~~/shared/operator/contracts"

/**
 * "Capture policy" (board 34).
 *
 * What exists to show at all: the organization default, the per-agent override
 * count, and the legal hold. The board's "field-level redaction" row has no
 * contract behind it — the summary counts redacted runs, it does not name the
 * fields — so it renders as the board's own dashed not-exposed row.
 */
const props = defineProps<{ summary: OperatorEvidenceSummary | null; loading: boolean }>()

const rows = computed(() => capturePolicyRows(props.summary))

/** What the mode means for this page: it decides what exists, never what is shown. */
const why = computed(() => {
  const mode = props.summary?.capture_policy.mode
  if (!mode) return "no organization capture default is set, so no content claim is available."
  return `capture mode ${mode} decides what exists to read at all; this page reports counts either way and never renders content.`
})
</script>

<template>
  <IxPanel title="Capture policy">
    <EvidenceSkeleton v-if="loading" :rows="3" height="1.5rem" label="Reading the capture policy" />
    <template v-else-if="rows.length">
      <IxKv :items="rows" label="Capture policy" />
      <div class="mt-3">
        <IxNotExposed
          label="Field-level redaction"
          reason="the summary counts redacted runs; it does not name the fields removed"
          source="operator.evidence.redaction"
        />
      </div>
      <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
        <span class="font-medium text-fg-2">Why ·</span> {{ why }}
      </p>
    </template>
    <p v-else class="py-4 text-sm text-fg-3">The summary was not read, so the policy is not stated.</p>
  </IxPanel>
</template>
