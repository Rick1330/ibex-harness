<script setup lang="ts">
import { CircleDashed } from "@lucide/vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"

/**
 * A tab whose subject is not served, stated as a panel (board 32 carries no tab
 * row; the frozen browser suite pins these three sentences, so they stay verbatim
 * and each explanation follows them).
 *
 * It renders whatever the read state is: a tab with no contract explains itself
 * before data arrives, which is why the page keeps it above the loading/error
 * branch.
 */
withDefaults(
  defineProps<{
    /** The pinned sentence; also the panel title. */
    title: string
    body: string
    source: string
    /** The next step a reader can take, rendered under the body. */
    next?: string
  }>(),
  { next: undefined },
)
</script>

<template>
  <IxPanel :title="title">
    <div class="flex items-start gap-2">
      <CircleDashed :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0 text-fg-3" aria-hidden="true" />
      <div class="flex min-w-0 flex-col gap-2">
        <p class="text-xs leading-5 text-fg-2">{{ body }}</p>
        <p v-if="next" class="text-xs leading-5 text-fg-3">{{ next }}</p>
        <slot />
        <IxSourceLabel :source="source" />
      </div>
    </div>
  </IxPanel>
</template>
