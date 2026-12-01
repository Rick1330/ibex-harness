<script setup lang="ts">
import { computed } from "vue"
import { ArrowDown, ArrowUp } from "@lucide/vue"
import type { SessionRow } from "@/lib/session-view"

/**
 * The Memory cell (board 14 `↓9 ↑3`: recalled down, extracted up).
 *
 * Recall is counted from the proposed conversation's retrieval references, so it
 * is shown with the source in the accessible name. Extracted is not carried by
 * that contract at all: the arrow stays, in a dashed marker, and names why rather
 * than printing a zero that would read as "nothing was extracted".
 *
 * A row no proposed conversation covers has neither count and says so.
 */
const props = defineProps<{ row: SessionRow }>()

const recalled = computed(() => (props.row.content ? props.row.content.recalledCount : null))
const detail = computed(() => {
  if (props.row.content === null) return "No proposed conversation covers this session, so neither count is known."
  return "Recalled is the number of retrieval references in the proposed conversation contract. Extracted is not in that contract."
})
</script>

<template>
  <span class="inline-flex items-center gap-1.5 font-mono text-xs" :title="detail" :aria-label="detail">
    <template v-if="recalled !== null">
      <span class="inline-flex items-center text-memory">
        <ArrowDown :size="11" :stroke-width="2.2" aria-hidden="true" />{{ recalled }}
      </span>
      <span v-if="recalled !== null" class="inline-flex items-center rounded border border-dashed border-line-strong px-1 text-[0.625rem] text-fg-3">
        <ArrowUp :size="10" :stroke-width="2.2" aria-hidden="true" />
        <span aria-hidden="true">n/e</span>
        <span class="sr-only">extracted not exposed</span>
      </span>
    </template>
    <span
      v-else
      class="inline-flex items-center rounded border border-dashed border-line-strong px-1 text-[0.625rem] text-fg-3"
    >
      n/e<span class="sr-only">not exposed</span>
    </span>
  </span>
</template>
