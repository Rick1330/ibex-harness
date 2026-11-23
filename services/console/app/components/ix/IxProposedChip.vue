<script setup lang="ts">
/**
 * `IxProposedChip`: "Proposed contract" (board 15, spec §6).
 *
 * Marks content that has a typed proposed contract but no served route: message
 * and memory text, directive bodies. It is a chip, not a tooltip, so the claim
 * travels with the content when copied.
 */
withDefaults(
  defineProps<{
    /** What the proposed contract covers, e.g. "message content". */
    subject?: string
  }>(),
  { subject: undefined },
)
</script>

<template>
  <IxChip mono dashed>Proposed contract<template v-if="subject">: {{ subject }}</template></IxChip>
</template>
