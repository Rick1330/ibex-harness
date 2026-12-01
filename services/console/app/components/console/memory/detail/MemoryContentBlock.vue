<script setup lang="ts">
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"

/**
 * The remembered-text block, used wherever the content or its absence appears.
 *
 * Two honest shapes, both from the board: the text with its redaction note and the
 * proposed chip, or the dashed not-exposed marker naming the field. No explanatory
 * sentence is printed beside either.
 */
const props = defineProps<{
  covered: boolean
  captured: boolean
  text: string | null
  redactionNote: string | null
}>()
</script>

<template>
  <div class="flex min-w-0 flex-col gap-2">
    <template v-if="props.covered && props.captured && props.text">
      <span class="text-xs text-fg-3">Source message</span>
      <p class="rounded-[10px] border border-line border-l-2 border-l-memory bg-surface px-3 py-2 text-sm leading-6 text-fg-1">
        “{{ props.text }}”
      </p>
      <p v-if="props.redactionNote" class="text-[0.6875rem] leading-4 text-fg-3">{{ props.redactionNote }}</p>
      <div class="flex flex-wrap items-center gap-2">
        <IxProposedChip subject="source excerpt" />
        <IxSourceLabel source="v2-contracts/memory" title="Proposed memory contract; no route serves it yet" />
      </div>
    </template>

    <IxNotExposed
      v-else
      label="Source message"
      :reason="props.covered ? 'not captured' : 'not in this contract'"
      :source="props.covered ? 'v2-contracts/memory' : 'operator.memories.read.v1'"
    />
  </div>
</template>
