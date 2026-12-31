<script setup lang="ts">
import { computed } from "vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { versionHistoryRows } from "@/lib/directive-detail"
import type { PublicOperatorDirectiveDetail } from "~~/shared/operator/public"

/**
 * The Version history panel (board 32, left column).
 *
 * The board's rows carry a change note and a state dot; the served contract
 * carries identity only, so the note position holds the served identity (digest
 * prefix and byte size) and the state travels as the dot's accessible name —
 * never as colour alone. Nothing is claimed about a note that was not read.
 */
const props = defineProps<{ detail: PublicOperatorDirectiveDetail }>()

const rows = computed(() => versionHistoryRows(props.detail))
</script>

<template>
  <IxPanel title="Version history">
    <div
      class="ix-scroll max-h-[34rem] min-w-0 overflow-auto pr-1"
      tabindex="0"
      role="region"
      aria-label="Version history, scrollable"
    >
      <ol class="flex flex-col">
        <li
          v-for="row in rows"
          :key="row.key"
          class="flex items-center gap-3 border-t border-line-subtle py-2.5 first:border-t-0 first:pt-0"
          :title="row.publishedTitle"
        >
          <IxDot :tone="row.isLive ? 'ok' : 'neutral'" />
          <span class="sr-only">{{ row.stateLabel }}</span>
          <b class="w-9 shrink-0 font-mono text-sm font-medium text-fg-1">{{ row.versionLabel }}</b>
          <span class="min-w-0 flex-1 truncate font-mono text-[0.6875rem] leading-4 text-fg-3">
            {{ row.digest }} · {{ row.sizeLabel }}
          </span>
          <span class="shrink-0 font-mono text-[0.75rem] text-fg-3">{{ row.publishedLabel }}</span>
        </li>
        <li v-if="rows.length === 0" class="py-2 text-xs text-fg-3">No version has been published for this directive.</li>
      </ol>
    </div>
    <p v-if="detail.versions_truncated" class="mt-2 text-[0.6875rem] leading-4 text-fg-3">
      Newest 200 versions shown.
    </p>
  </IxPanel>
</template>
