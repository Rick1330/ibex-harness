<script setup lang="ts">
import { computed } from "vue"
import { memoryContentMismatch } from "@/lib/memory-detail"

/**
 * The labelled-fixture note for the proposed memory contract.
 *
 * The seam reports the fixture as a fixture. That is not the same claim as "this
 * memory's capture", so the tab states both facts when the ids differ. It renders
 * nothing when the proposed contract covers the record: the "Proposed contract"
 * chip on each panel is then the whole claim.
 */
const props = defineProps<{ memoryId: string; proposedMemoryId: string }>()

const mismatch = computed(() => memoryContentMismatch(props.proposedMemoryId, props.memoryId))
</script>

<template>
  <p
    v-if="mismatch"
    class="rounded-md border border-dashed border-line-strong bg-raised px-3 py-2 text-xs leading-5 text-fg-2"
  >
    <span class="font-medium text-fg-1">Proposed contract · labelled fixture.</span>
    {{ mismatch }}
  </p>
</template>
