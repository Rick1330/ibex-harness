<script setup lang="ts">
import { ChevronRight } from "@lucide/vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import type { EvidenceActionItem } from "@/lib/evidence-view"

/**
 * "Needs action" (board 34): the rows a person can do something about, first.
 *
 * Every row is derived from a count a contract returned, so the panel renders no
 * row for a state that did not happen. The action link exists only when a page
 * exists to open; a row with nothing to open says so by having no control, not
 * by linking to a placeholder.
 */
defineProps<{
  items: EvidenceActionItem[]
  loading: boolean
  /** True when at least one read that produces rows has settled. */
  settled: boolean
  /** The saved view that is filtering this list, for the empty copy. */
  filterLabel: string
  /** "N of M rows · filtered locally", beside the panel's subtitle. */
  resultText: string
}>()
</script>

<template>
  <IxPanel
    title="Needs action"
    sub="first, because these are the only things a person can do something about"
    flush
  >
    <template #actions>
      <span class="font-mono text-[0.6875rem] whitespace-nowrap text-fg-3">{{ resultText }}</span>
    </template>
    <EvidenceSkeleton v-if="loading" :rows="4" label="Reading the delivery and deletion state" class="px-4" />
    <ul v-else-if="items.length" class="flex flex-col">
      <li
        v-for="item in items"
        :key="item.kind"
        class="flex min-h-[2.75rem] flex-wrap items-center gap-4 border-b border-line-subtle px-4 py-1.5 last:border-b-0"
      >
        <IxDot :tone="item.tone" />
        <b class="w-[22rem] shrink-0 text-sm font-medium text-fg-1">{{ item.title }}</b>
        <span class="min-w-0 flex-1 text-xs leading-5 text-fg-3">{{ item.detail }}</span>
        <NuxtLink
          v-if="item.href"
          :to="item.href"
          class="ix-button-secondary inline-flex h-7 items-center gap-1 px-2.5 text-xs"
        >
          {{ item.actionLabel ?? "Open" }}
          <ChevronRight :size="12" :stroke-width="1.9" aria-hidden="true" />
        </NuxtLink>
      </li>
    </ul>
    <p v-else-if="settled" class="px-4 py-6 text-sm text-fg-3">
      <template v-if="filterLabel !== 'Needs action'">
        No row matches <span class="font-mono text-fg-2">{{ filterLabel }}</span> in this window.
      </template>
      <template v-else>
        Nothing needs a person in this window: every delivery settled and no erasure is waiting on a store.
      </template>
    </p>
    <p v-else class="px-4 py-6 text-sm text-fg-3">
      No read has settled, so no row is claimed.
    </p>
  </IxPanel>
</template>
