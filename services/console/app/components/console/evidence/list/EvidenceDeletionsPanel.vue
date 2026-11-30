<script setup lang="ts">
import { computed } from "vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import { deletionsRows } from "@/lib/evidence-view"
import type { OperatorEvidenceDeletions } from "~~/shared/operator/contracts"

/**
 * "Deletions" (board 34): the tombstone events and the fence in the window.
 *
 * Every row is a field of `operator.evidence.deletions.v1`. The panel title
 * names the window the read used instead of the board's fixed "7 d", because the
 * range control changes it and a fixed title would disagree with the data.
 */
const props = defineProps<{ deletions: OperatorEvidenceDeletions | null; loading: boolean }>()

const rows = computed(() => deletionsRows(props.deletions))
const windowLabel = computed(() =>
  props.deletions ? `window ${props.deletions.window_start.slice(0, 10)} → ${props.deletions.window_end.slice(0, 10)}` : "no window read",
)
</script>

<template>
  <IxPanel title="Deletions" :sub="windowLabel">
    <EvidenceSkeleton v-if="loading" :rows="5" height="1.5rem" label="Reading the deletion record" />
    <IxKv v-else-if="rows.length" :items="rows" label="Deletion events in the window" />
    <p v-else class="py-4 text-sm text-fg-3">The deletion record was not read, so no count is shown.</p>
  </IxPanel>
</template>
