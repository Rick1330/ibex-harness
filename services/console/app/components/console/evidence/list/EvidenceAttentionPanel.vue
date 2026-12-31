<script setup lang="ts">
import { computed } from "vue"
import { ChevronRight } from "@lucide/vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import { evidenceAttentionMessage, type EvidenceActionItem, type EvidenceAttentionState } from "@/lib/evidence-view"

/**
 * "Needs action" (board 34): the rows a person can do something about, first.
 *
 * Every row is derived from a count a contract returned, so the panel renders no
 * row for a state that did not happen, and its link exists only when a page
 * exists to open.
 *
 * An empty list is not one fact: nothing in the window, a filter hiding
 * everything, a read still in flight, or a read that did not return. The page
 * decides which one it is and this panel renders that one clause.
 */
const props = defineProps<{
  items: EvidenceActionItem[]
  loading: boolean
  /** Which of the four empty states this is, when there is no row to show. */
  state: EvidenceAttentionState
}>()

const message = computed(() => evidenceAttentionMessage(props.state))
</script>

<template>
  <IxPanel title="Needs action" sub="first, because these are the only things a person can do something about" flush>
    <EvidenceSkeleton v-if="loading" :rows="4" label="Needs action" class="px-4" />
    <ul v-else-if="items.length" class="flex flex-col">
      <li
        v-for="item in items"
        :key="item.kind"
        class="flex min-h-[2.75rem] flex-wrap items-center gap-4 border-b border-line-subtle px-4 py-1.5 last:border-b-0"
      >
        <IxDot :tone="item.tone" />
        <b class="w-full min-w-0 break-words text-sm font-medium text-fg-1 phone:w-[22rem] phone:shrink-0">{{ item.title }}</b>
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
    <p v-else-if="message" class="px-4 py-6 text-sm text-fg-3">{{ message }}</p>
  </IxPanel>
</template>
