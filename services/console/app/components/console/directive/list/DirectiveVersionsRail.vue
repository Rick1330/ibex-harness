<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { useOperatorDirective } from "@/composables/useOperatorData"
import { diffPair, usageRows, versionHistoryRows } from "@/lib/directive-detail"
import { directiveHref } from "@/lib/directive-view"
import { serializeLiveDirectiveDetailQuery } from "~~/shared/operator/directive-query"
import DirectiveMetricCompare from "../detail/DirectiveMetricCompare.vue"
import type { DirectiveRow } from "@/lib/directive-view"

/**
 * Board 31's right column: the selected directive's release timeline and the
 * compare between its pointer and the version below it.
 *
 * The list contract carries counters, not versions, so the rail reads
 * `operator.directives.get.v1` for the selected row and joins it to the served
 * per-version usage. A failed read leaves one short clause in each panel rather
 * than a timeline built from the list counters.
 */
const props = defineProps<{ row: DirectiveRow; returnTo: string }>()

const read = useOperatorDirective(
  () => props.row.id,
  () => serializeLiveDirectiveDetailQuery({ range: "7d" }),
)

const detail = computed(() => read.data.value ?? null)
const failed = computed(() => Boolean(read.error.value))
const loading = computed(() => read.status.value === "pending" && !detail.value && !read.error.value)

const rows = computed(() => {
  const current = detail.value
  if (!current) return []
  const sessions = new Map(usageRows(current).map((row) => [row.versionNum, row.sessionsLabel]))
  return versionHistoryRows(current).map((row) => ({
    ...row,
    sessionsLabel: sessions.get(row.versionNum) ?? "No sessions",
  }))
})

const pair = computed(() => (detail.value ? diffPair(detail.value) : null))
const fromLabel = computed(() => (pair.value ? `v${pair.value.from}` : "previous"))
const toLabel = computed(() => (pair.value ? `v${pair.value.to}` : "live"))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <IxPanel :title="`${row.agentName} · versions`" sub="release timeline">
      <template #actions>
        <NuxtLink
          :to="directiveHref(row.id, returnTo)"
          class="ix-button-secondary inline-flex h-7 items-center px-2 text-xs"
        >
          Open directive
        </NuxtLink>
      </template>
      <p v-if="loading" class="py-3 text-xs text-fg-3">Reading the timeline…</p>
      <p v-else-if="failed" class="py-3 text-xs text-fg-3">Version timeline unavailable.</p>
      <ol v-else class="flex flex-col">
        <li
          v-for="entry in rows"
          :key="entry.key"
          class="flex items-center gap-3 border-t border-line-subtle py-2 first:border-t-0 first:pt-0"
        >
          <IxDot :tone="entry.isLive ? 'ok' : 'neutral'" />
          <b class="w-8 shrink-0 font-mono text-[0.9375rem] font-medium text-fg-1">{{ entry.versionLabel }}</b>
          <span class="min-w-0 truncate font-mono text-[0.75rem] text-fg-3" :title="entry.publishedTitle">
            {{ entry.publishedLabel }}
          </span>
          <IxChip class="shrink-0">{{ entry.stateLabel.toLowerCase() }}</IxChip>
          <span class="min-w-0 flex-1" />
          <span class="shrink-0 font-mono text-[0.75rem] text-fg-2">{{ entry.sessionsLabel }}</span>
        </li>
        <li v-if="rows.length === 0" class="py-3 text-xs text-fg-3">No version has been published for this directive.</li>
      </ol>
    </IxPanel>

    <DirectiveMetricCompare :from-label="fromLabel" :to-label="toLabel" variant="rail" />
  </div>
</template>
