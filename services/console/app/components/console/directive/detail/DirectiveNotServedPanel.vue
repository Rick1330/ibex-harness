<script setup lang="ts">
import { CircleDashed } from "@lucide/vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"

/**
 * A tab whose subject is not served.
 *
 * The frozen browser suite pins the title sentence for three of the five tabs, so
 * the title is the statement and there is no paragraph under it: the sentence
 * says what is missing and the mono line says which contract would carry it.
 */
defineProps<{
  /** The pinned sentence. */
  title: string
  source: string
}>()
</script>

<template>
  <IxPanel :title="title">
    <div class="flex items-start gap-2">
      <CircleDashed :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0 text-fg-3" aria-hidden="true" />
      <div class="flex min-w-0 flex-col gap-1">
        <slot />
        <IxSourceLabel :source="source" />
      </div>
    </div>
  </IxPanel>
</template>
