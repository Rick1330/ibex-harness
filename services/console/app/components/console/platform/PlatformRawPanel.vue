<script setup lang="ts">
import { computed } from "vue"
import { Braces } from "@lucide/vue"
import type { PublicPlatformHealth } from "~~/shared/operator/public"
import GovernCaveat from "@/components/console/govern/primitives/GovernCaveat.vue"
import GovernCopyId from "@/components/console/govern/primitives/GovernCopyId.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { PLATFORM_CONTRACT } from "@/lib/platform-view"

/**
 * The validated snapshot, printed without interpretation.
 *
 * The board hides the raw body behind "About this data"; the console keeps it on
 * its own tab so a reader can check the object every other tab was built from.
 * Only a contract-validated body is printed — never an upstream error shape.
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
        title="No payload to show"
        reason="The health read did not resolve, so there is no validated snapshot to print. The console does not display an unvalidated body."
        action-label="Re-read"
        @action="emit('retry')"
      />
    </div>

    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-2 px-4 pt-3">
        <p class="text-[0.6875rem] text-fg-3">
          The exact object this page was built from, after contract validation.
        </p>
        <GovernCopyId :id="rawPayload" label="snapshot payload" icon-only />
      </div>

      <div class="p-4">
        <pre
          class="ix-scroll max-h-[26rem] min-w-0 overflow-auto rounded-lg border border-line-subtle bg-raised p-3.5 font-mono text-[0.6875rem] leading-4 text-fg-2"
          tabindex="0"
          aria-label="Raw platform snapshot payload"
          >{{ rawPayload }}</pre>

        <GovernCaveat tone="lock" title="What is not in this body">
          The organization identifier is stripped before the payload reaches the browser, and no tenant record, memory
          content, prompt, or credential is ever part of this contract. A field that the platform did not report appears
          here as <code class="font-mono">null</code> — which is the same absence the other tabs read, printed without
          interpretation.
        </GovernCaveat>
      </div>
    </template>
  </IxPanel>
</template>
