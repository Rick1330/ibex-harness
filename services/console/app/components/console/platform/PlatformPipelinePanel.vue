<script setup lang="ts">
import { Gauge } from "@lucide/vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { PLATFORM_CONTRACT, type PlatformField } from "@/lib/platform-view"

/**
 * Ingestion and outbox drill-down (board 38's queue facts, expanded).
 *
 * Every row is one field of the snapshot with the platform's own value and a
 * sentence saying what the field does and does not prove. The two things an
 * operator would ask next — what is in the dead-letter queue and how fast the
 * outbox moves — are named gaps, not derived numbers.
 */
defineProps<{ fields: PlatformField[]; resolved: boolean }>()

const VALUE_TONE = {
  default: "text-fg-1",
  warning: "text-warn",
  muted: "text-fg-3",
} as const
</script>

<template>
  <IxPanel title="Ingestion and outbox" sub="fields of one snapshot" flush>
    <template #icon>
      <Gauge :size="14" :stroke-width="1.75" class="text-fg-3" aria-hidden="true" />
    </template>

    <div class="divide-y divide-line-subtle">
      <div v-for="field in fields" :key="field.label" class="flex flex-col gap-1 px-4 py-3 sm:flex-row sm:items-start sm:gap-4">
        <div class="w-full shrink-0 sm:w-52">
          <p class="text-xs font-medium text-fg-1">{{ field.label }}</p>
          <p class="mt-0.5 font-mono text-[0.6875rem] leading-4" :class="VALUE_TONE[field.tone]">{{ field.value }}</p>
        </div>
        <p class="min-w-0 flex-1 text-[0.6875rem] leading-4 text-fg-3">{{ field.detail }}</p>
      </div>
    </div>

    <div class="flex flex-col gap-2 border-t border-line-subtle p-3">
      <IxNotExposed
        label="Dead-letter item contents"
        :reason="
          resolved
            ? 'depth is a count; which aggregates failed, why, and whether they can be replayed are not in the snapshot'
            : 'no snapshot resolved, so there is no depth to explain'
        "
        source="operator.platform.dlq.items.v1"
      />
      <IxNotExposed
        label="Outbox throughput and consumer lag"
        reason="the snapshot reports a position, not how fast it moves or whether consumers are behind it"
        source="operator.platform.outbox.v1"
      />
      <p class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.6875rem] leading-4 text-fg-3">
        <span>These are readings, not rates. A lag of seconds does not describe the last minute.</span>
        <span aria-hidden="true">·</span>
        <span class="font-mono">{{ PLATFORM_CONTRACT }}</span>
      </p>
    </div>
  </IxPanel>
</template>
