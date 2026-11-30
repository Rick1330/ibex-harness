<script setup lang="ts">
import { computed } from "vue"
import { ChevronRight } from "@lucide/vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { OverviewAttentionRow } from "@/lib/overview-view"

/**
 * "Needs attention" (board 11).
 *
 * The dot-edge finding list: a 2px severity edge, the dot, the finding, the
 * detail the source wrote, and where to read it. There is no header row — a
 * finding list is not a table, and the design reads it as a stack of sentences.
 *
 * Every row restates a value a source reported. The list never raises a finding
 * from a comparison the page made itself: severity comes from the status the
 * platform wrote, and the origin contract is printed so the row can be re-checked.
 */
const props = defineProps<{
  rows: OverviewAttentionRow[]
  /** False while a read is still in flight; the list shows its skeleton. */
  settled?: boolean
  /** Why the list is empty, when no snapshot was read at all. */
  emptyNote?: string
  loading?: boolean
}>()

const TONE = { critical: "crit", warning: "warn", info: "info" } as const

const sub = computed(() => {
  if (props.loading && props.rows.length === 0) return "reading the snapshot"
  if (props.rows.length === 0) return "nothing reported"
  return `${props.rows.length} finding${props.rows.length === 1 ? "" : "s"} from this snapshot`
})

function section(label: string): string {
  return label.replace(/^Open\s+/i, "")
}
</script>

<template>
  <IxPanel title="Needs attention" :sub="sub" flush>
    <ol v-if="rows.length > 0" class="flex flex-col" aria-label="Findings reported by this snapshot">
      <li v-for="row in rows" :key="row.id" class="finding" :data-severity="row.severity">
        <NuxtLink v-if="row.link" :to="row.link.href" class="finding-row">
          <IxDot :tone="TONE[row.severity]" />
          <span class="finding-title">{{ row.title }}</span>
          <span class="finding-detail">{{ row.detail }}</span>
          <span class="finding-where">
            {{ section(row.link.label) }}
            <ChevronRight :size="12" :stroke-width="1.9" aria-hidden="true" />
          </span>
        </NuxtLink>
        <div v-else class="finding-row">
          <IxDot :tone="TONE[row.severity]" />
          <span class="finding-title">{{ row.title }}</span>
          <span class="finding-detail">{{ row.detail }}</span>
          <span class="finding-where" />
        </div>
      </li>
    </ol>

    <div v-else-if="loading" class="flex flex-col gap-2 p-4" aria-hidden="true">
      <span v-for="index in 3" :key="index" class="block h-3 rounded bg-raised" :style="{ width: `${88 - index * 12}%` }" />
    </div>

    <div v-else class="flex flex-col gap-1 px-4 py-6">
      <p class="text-sm font-medium text-fg-1">No finding was reported</p>
      <p class="text-xs leading-5 text-fg-3">
        {{
          emptyNote ??
          "Every dependency, queue and recovery field this snapshot carries is in order. That is an observation of one read, not a certification."
        }}
      </p>
    </div>
  </IxPanel>
</template>

<style scoped>
.finding {
  border-top: 1px solid var(--ix-line-subtle);
  border-left: 2px solid transparent;
}

.finding:first-child {
  border-top: 0;
}

.finding[data-severity="critical"] {
  border-left-color: var(--ix-crit);
}

.finding[data-severity="warning"] {
  border-left-color: var(--ix-warn);
}

.finding[data-severity="info"] {
  border-left-color: var(--ix-info);
}

.finding-row {
  display: grid;
  grid-template-columns: 14px minmax(0, 1fr) minmax(0, 1fr) 5.5rem;
  align-items: center;
  gap: 0.625rem;
  min-height: 2.75rem;
  padding: 0.375rem 1rem;
  font-size: 0.84375rem;
  color: var(--ix-fg-2);
}

a.finding-row:hover {
  background: var(--ix-raised);
}

a.finding-row:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: -2px;
}

.finding-title {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--ix-fg-1);
}

.finding-detail {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: 0.78125rem;
  color: var(--ix-fg-3);
}

.finding-where {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 0.25rem;
  font-size: 0.78125rem;
  color: var(--ix-fg-2);
  white-space: nowrap;
}

@media (max-width: 1279px) {
  .finding-row {
    grid-template-columns: 14px minmax(0, 1fr) 5rem;
  }

  .finding-detail {
    display: none;
  }
}
</style>
