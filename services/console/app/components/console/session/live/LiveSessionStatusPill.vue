<script setup lang="ts">
import { computed } from "vue"
import { Ban, Check, CircleDot, TriangleAlert } from "@lucide/vue"
import type { SessionStatus } from "~~/shared/operator/contracts"

/**
 * The session outcome pill (board 14 preview panel).
 *
 * A bordered pill with an icon *and* a word, because colour is never the only
 * signal. The words match `SESSION_STATUS_LABELS` so a row, a tab and the preview
 * never disagree about what a status is called.
 */
const props = defineProps<{ status: SessionStatus }>()

const config = computed(() => {
  switch (props.status) {
    case "active":
      return { icon: CircleDot, tone: "border-line bg-accent-tint text-info-ink", label: "Active" }
    case "completed":
      return { icon: Check, tone: "border-line bg-ok-tint text-ok-ink", label: "Completed" }
    case "abandoned":
      return { icon: Ban, tone: "border-dashed border-line-strong bg-transparent text-fg-2", label: "Abandoned" }
    default:
      return { icon: TriangleAlert, tone: "border-line bg-crit-tint text-crit-ink", label: "Error" }
  }
})
</script>

<template>
  <span
    class="inline-flex h-[1.375rem] items-center gap-1.5 rounded-md border px-2 text-xs leading-none font-medium whitespace-nowrap"
    :class="config.tone"
    role="status"
  >
    <component :is="config.icon" :size="11" :stroke-width="2.2" aria-hidden="true" />
    {{ config.label }}
  </span>
</template>
