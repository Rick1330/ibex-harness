<script setup lang="ts">
import IxKv from "@/components/ix/IxKv.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"

/**
 * A configuration panel: a titled list of label/value rows with an explicit
 * provenance line.
 *
 * Configuration is a read-only projection, so there is no control here at all —
 * not even a disabled input that could be mistaken for an editor. A panel whose
 * values are proposed carries the chip; a panel mixing live and proposed rows
 * states both sources under the list.
 */
withDefaults(
  defineProps<{
    title: string
    sub?: string
    items: { label: string; value: string | number | null; mono?: boolean }[]
    /** Contract path(s) the values came from, verbatim. */
    source: string
    proposed?: boolean
    note?: string
  }>(),
  { sub: undefined, proposed: false, note: undefined },
)
</script>

<template>
  <IxPanel :title="title" :sub="sub">
    <template v-if="proposed" #actions>
      <IxProposedChip subject="configuration" />
    </template>
    <IxKv :items="items" :label="title" />
    <p v-if="note" class="mt-2 text-[0.6875rem] leading-4 text-fg-3">{{ note }}</p>
    <p class="mt-2 border-t border-line-subtle pt-2">
      <IxSourceLabel :source="source" />
    </p>
  </IxPanel>
</template>
