<script setup lang="ts">
import { computed } from "vue"
import { Braces } from "@lucide/vue"
import type { PublicPlatformHealth } from "~~/shared/operator/public"
import GovernCopyId from "@/components/console/govern/primitives/GovernCopyId.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { PLATFORM_CONTRACT } from "@/lib/platform-view"

/**
 * The validated snapshot, printed without interpretation.
 *
 * Only a contract-validated body is printed — never an upstream error shape — and
 * a read that did not resolve says why instead of printing a partial object.
 */
const props = defineProps<{
  health: PublicPlatformHealth | null
}>()

const emit = defineEmits<{ retry: [] }>()

const rawPayload = computed(() => (props.health ? JSON.stringify(props.health, null, 2) : ""))
</script>

<template>
  <IxPanel title="Snapshot payload" :sub="PLATFORM_CONTRACT" flush>
    <template #icon>
      <Braces :size="14" :stroke-width="1.75" class="text-fg-3" aria-hidden="true" />
    </template>

    <div v-if="!props.health" class="p-3">
      <GovernEmptyState
        title="Could not read the snapshot"
        action-label="Re-read"
        @action="emit('retry')"
      />
    </div>

    <div v-else class="p-4">
      <div class="mb-2 flex justify-end">
        <GovernCopyId :id="rawPayload" label="snapshot payload" icon-only />
      </div>
      <pre
        class="ix-scroll max-h-[26rem] min-w-0 overflow-auto rounded-lg border border-line-subtle bg-raised p-3.5 font-mono text-[0.6875rem] leading-4 text-fg-2"
        tabindex="0"
        >{{ rawPayload }}</pre>
    </div>
  </IxPanel>
</template>
