<script setup lang="ts">
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"

/**
 * The remembered-text block, used wherever the content or its absence appears.
 *
 * Three honest shapes:
 *
 * - the proposed contract covers this memory and captured the text: the text, a
 *   redaction note when the capture policy removed a field, and the proposed mark;
 * - the proposed contract covers it but did not capture the text: the `Why` line
 *   says so, with the contract path;
 * - the contract does not cover this memory at all: the dashed not-exposed marker
 *   and a `Why` line naming the live contract.
 *
 * A redacted memory is not withheld, unlike a redacted session message: the
 * policy redacted specific fields, and the fixture keeps the note beside the
 * stored text. The note travels with the text so a reader is never told a redacted
 * value is intact.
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
      <p class="rounded-[10px] border border-line border-l-2 border-l-memory bg-surface px-3 py-2 text-sm leading-6 text-fg-1">
        {{ props.text }}
      </p>
      <p v-if="props.redactionNote" class="text-[0.6875rem] leading-4 text-fg-3">{{ props.redactionNote }}</p>
      <div class="flex flex-wrap items-center gap-2">
        <IxProposedChip subject="memory content" />
        <IxSourceLabel source="v2-contracts/memory" title="Proposed memory contract; no route serves it yet" />
      </div>
    </template>

    <template v-else-if="props.covered">
      <IxNotExposed label="Remembered text" reason="not captured" source="v2-contracts/memory" />
      <p class="text-[0.6875rem] leading-4 text-fg-3">
        Why · memory content was not captured. The proposed contract holds the record without text.
      </p>
    </template>

    <template v-else>
      <IxNotExposed label="Remembered text" reason="not in this contract" source="operator.memories.read.v1" />
      <p class="text-[0.6875rem] leading-4 text-fg-3">
        Why · memory content is not part of this contract. The metadata is the record the read returned.
      </p>
    </template>
  </div>
</template>
