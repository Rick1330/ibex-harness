<script setup lang="ts">
import { computed } from "vue"

/**
 * The agent glyph (board 25/26). A rounded square with the first letter, tinted
 * from the agent token ramp. The tint is decorative: the name is always beside it,
 * so colour is never the only signal.
 */
const props = withDefaults(defineProps<{ name: string; size?: 24 | 48 }>(), { size: 24 })

const initial = computed(() => props.name.trim().slice(0, 1).toUpperCase() || "?")

/** Stable across server and client: the same name always picks the same token. */
const slot = computed(() => {
  let hash = 0
  for (const char of props.name) hash = (hash * 31 + char.codePointAt(0)!) % 997
  return (hash % 8) + 1
})

const style = computed(() => ({
  "--agent-tone": `var(--ix-agent-${slot.value})`,
  background: `color-mix(in srgb, var(--ix-agent-${slot.value}) 16%, transparent)`,
  color: `var(--ix-agent-${slot.value})`,
}))
</script>

<template>
  <span
    class="inline-flex shrink-0 items-center justify-center rounded-md font-mono font-semibold"
    :class="size === 48 ? 'size-12 text-2xl' : 'size-6 text-xs'"
    :style="style"
    aria-hidden="true"
  >{{ initial }}</span>
</template>
