<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDot from "@/components/ix/IxDot.vue"
import { directiveStateLabel, directiveStateTone } from "@/lib/directive-view"

/**
 * The directive state, as a word and a dot — never a colour alone.
 *
 * The label is the same string the old page printed (`Live v2`, `Inactive`,
 * `Active, no version published`), because the distinction it carries is the
 * point: the pointer decides what is live, and a directive can be active with
 * nothing published.
 */
const props = defineProps<{ isActive: boolean; activeVersionNum: number | null }>()

const label = computed(() => directiveStateLabel(props))
const tone = computed(() => directiveStateTone(props))
</script>

<template>
  <IxBadge :tone="tone">
    <IxDot :tone="tone === 'ok' ? 'ok' : tone === 'warn' ? 'warn' : 'neutral'" />
    {{ label }}
  </IxBadge>
</template>
