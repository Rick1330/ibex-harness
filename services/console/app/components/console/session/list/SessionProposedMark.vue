<script setup lang="ts">
/**
 * `SessionProposedMark`: the per-cell honesty marker for proposed content.
 *
 * `IxProposedChip` says "Proposed contract" and is right for a panel header. A
 * list cell needs the same claim in one word: the title and snippet below it come
 * from `v2-contracts/conversation`, which has no served route. The full sentence
 * (and the contract path) is the accessible name and the tooltip, so the claim
 * travels with the text even when the cell is copied out of context.
 */
withDefaults(defineProps<{ subject?: string }>(), { subject: "conversation text" })
</script>

<template>
  <span
    class="inline-flex h-[1.125rem] shrink-0 items-center rounded border border-dashed border-line-strong px-1 font-mono text-[0.625rem] leading-none tracking-[0.04em] text-fg-3 uppercase"
    :aria-label="`Proposed contract: ${subject} has no served route yet`"
    :title="`Proposed contract: ${subject} has no served route yet`"
  >
    proposed
  </span>
</template>
