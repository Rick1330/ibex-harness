<script setup lang="ts">
import { computed } from "vue"
import { ChevronRight } from "@lucide/vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import { PUBLICATION_LABELS } from "@/lib/explore-view"
import type { PublicOperatorTraceDetail } from "~~/shared/operator/public"

/**
 * "Related" (board 13): one row per object this run touches, and one home for each.
 *
 * Each row links to the surface that owns the object, so the run page never becomes
 * a second home for a session, an agent or a memory. A relation the run did not
 * record is dropped rather than rendered as a dead link.
 */
const props = defineProps<{ detail: PublicOperatorTraceDetail }>()

const rows = computed(() => {
  const detail = props.detail
  const list: Array<{ key: string; label: string; value: string; href: string | null; where: string }> = []
  if (detail.session_id) {
    list.push({
      key: "session",
      label: "session",
      value: detail.session_id.slice(0, 8),
      href: `/sessions/${encodeURIComponent(detail.session_id)}`,
      where: "Sessions",
    })
  }
  if (detail.agent_id) {
    list.push({
      key: "agent",
      label: "agent",
      value: detail.agent_id.slice(0, 8),
      href: `/agents/${encodeURIComponent(detail.agent_id)}`,
      where: "Agents",
    })
  }
  if (detail.directive) {
    list.push({
      key: "directive",
      label: "directive",
      value: detail.directive.content_hash ? detail.directive.content_hash.slice(0, 12) : detail.directive.schema_version,
      href: "/directives",
      where: "Directives",
    })
  }
  list.push({
    key: "memories",
    label: "memories",
    value: `${formatGovernNumber(detail.candidates.length)} candidates`,
    href: detail.agent_id ? `/memories?agent_id=${encodeURIComponent(detail.agent_id)}` : "/memories",
    where: "Memories",
  })
  list.push({
    key: "delivery",
    label: "delivery",
    value: PUBLICATION_LABELS[detail.evidence.publication_state].toLowerCase(),
    href: "/evidence?tab=chain",
    where: "Evidence",
  })
  list.push({
    key: "trace",
    label: "trace",
    value: detail.trace_id.slice(0, 16),
    href: `/explore/t/${encodeURIComponent(detail.trace_id)}`,
    where: "Runs in trace",
  })
  return list
})
</script>

<template>
  <IxPanel title="Related" sub="one home per object" flush>
    <ul class="flex flex-col">
      <li v-for="row in rows" :key="row.key">
        <NuxtLink v-if="row.href" :to="row.href" class="related-row">
          <span class="w-[5.5rem] shrink-0 text-xs text-fg-3">{{ row.label }}</span>
          <span class="min-w-0 flex-1 truncate font-mono text-xs text-fg-1" :title="row.value">{{ row.value }}</span>
          <span class="flex shrink-0 items-center gap-1 text-xs text-fg-2">
            {{ row.where }}
            <ChevronRight :size="12" :stroke-width="1.9" aria-hidden="true" />
          </span>
        </NuxtLink>
        <div v-else class="related-row">
          <span class="w-[5.5rem] shrink-0 text-xs text-fg-3">{{ row.label }}</span>
          <span class="min-w-0 flex-1 truncate font-mono text-xs text-fg-1">{{ row.value }}</span>
          <span class="shrink-0 text-xs text-fg-3">{{ row.where }}</span>
        </div>
      </li>
    </ul>
  </IxPanel>
</template>

<style scoped>
.related-row {
  display: flex;
  min-height: 2.25rem;
  align-items: center;
  gap: 0.75rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 1rem;
}

li:last-child .related-row {
  border-bottom: 0;
}

a.related-row:hover {
  background: var(--ix-raised);
}

a.related-row:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: -2px;
}
</style>
