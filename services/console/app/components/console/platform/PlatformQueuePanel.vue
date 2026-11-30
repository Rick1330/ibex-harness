<script setup lang="ts">
import { ListOrdered } from "@lucide/vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { PlatformKvItem } from "@/lib/platform-view"

/**
 * Queue depth and saturation (board 38's ingestion facts).
 *
 * Four fields are read from the snapshot. Headroom, utilisation and configured
 * limits are not in `operator.platform.health.v1`, so they are an explicit gap
 * rather than a percentage derived from a depth.
 */
defineProps<{ items: PlatformKvItem[]; resolved: boolean }>()
</script>

<template>
  <IxPanel title="Ingestion and queue" sub="one reading, not a rate">
    <template #icon>
      <ListOrdered :size="14" :stroke-width="1.75" class="text-fg-3" aria-hidden="true" />
    </template>

    <IxKv :items="items" label="Queue and ingestion readout" />

    <div class="mt-3 flex flex-col gap-2">
      <IxNotExposed
        label="Capacity and saturation"
        :reason="
          resolved
            ? 'the contract reports a depth and a lag, not headroom, utilisation, or configured limits'
            : 'no snapshot resolved, so no capacity figure exists to show'
        "
        source="operator.platform.capacity"
      />
      <IxNotExposed
        label="Outbox throughput and consumer lag"
        reason="the snapshot reports a position, not how fast it moves or whether consumers are behind it"
        source="operator.platform.outbox.v1"
      />
    </div>
  </IxPanel>
</template>
