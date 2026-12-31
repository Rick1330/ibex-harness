<script setup lang="ts">
import { computed } from "vue"
import { roleChipLabel } from "@/lib/login-view"

/**
 * The role chip (board 10, top-bar org chip).
 *
 * The Console exposes only agent lifecycle writes (activate, pause, archive)
 * for owner/admin sessions with step-up; all other data surfaces are read-only
 * and the overall status stays provisional. The suffix is fixed by structure.
 * A missing role is labelled `session`, never guessed from the URL or the org
 * name. Shared so the header and any future surface cannot word it differently.
 */
const props = withDefaults(
  defineProps<{
    role?: string | null
  }>(),
  { role: null },
)

const label = computed(() => roleChipLabel(props.role))
</script>

<template>
  <span class="ix-auth-role">{{ label }}</span>
</template>

<style scoped>
.ix-auth-role {
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  line-height: 0.9375rem;
  color: var(--ix-fg-3);
  white-space: nowrap;
}
</style>
