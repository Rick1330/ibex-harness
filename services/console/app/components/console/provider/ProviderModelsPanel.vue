<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import type { ProviderModelRow } from "@/lib/provider-content"
import { providerRowViews, type ProviderRowView } from "@/lib/provider-detail"

/**
 * "Providers and models" (board 45): the board's six columns over the four
 * provider/model pairs in use. The provider name opens the read-only readout;
 * nothing else on the row is interactive.
 */
const props = defineProps<{
  rows: ProviderModelRow[]
  selectedProvider: string
}>()

const emit = defineEmits<{ open: [providerId: string] }>()

const views = computed(() => providerRowViews(props.rows))

const columns = [
  { key: "provider", header: "Provider and model" },
  { key: "agents", header: "Agents", align: "right" as const, mono: true, width: "8.125rem" },
  { key: "requests", header: "Requests, 24 h", align: "right" as const, mono: true, width: "8.125rem" },
  { key: "p95", header: "p95", align: "right" as const, mono: true, width: "6.875rem" },
  { key: "error", header: "Error rate", align: "right" as const, mono: true, width: "6.875rem" },
  { key: "state", header: "State", width: "6.25rem" },
]

const rowKey = (row: never): string => (row as ProviderRowView).id
</script>

<template>
  <IxPanel title="Providers and models" :sub="`${rows.length} in use`" flush>
    <template #actions>
      <IxPreviewChip />
    </template>

    <IxDataTable
      :columns="columns"
      :rows="views"
      label="Providers and models in use, from the labelled preview fixture"
      :row-key="rowKey"
      density="tall"
      empty-label="No provider or model matches this filter."
    >
      <template #cell-provider="{ row }">
        <span class="flex min-w-0 flex-col gap-0.5 text-left">
          <button
            type="button"
            class="w-fit truncate text-left text-sm font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            :aria-label="`Open the configuration readout for ${(row as ProviderRowView).label}`"
            :aria-expanded="selectedProvider === (row as ProviderRowView).providerId"
            @click="emit('open', (row as ProviderRowView).providerId)"
          >
            {{ (row as ProviderRowView).label }}
          </button>
          <span class="truncate text-[0.78125rem] leading-4 text-fg-3">{{ (row as ProviderRowView).roles }}</span>
        </span>
      </template>
      <template #cell-agents="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as ProviderRowView).agentsLabel }}</span>
      </template>
      <template #cell-requests="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as ProviderRowView).requestsLabel }}</span>
      </template>
      <template #cell-p95="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as ProviderRowView).latencyLabel }}</span>
      </template>
      <template #cell-error="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as ProviderRowView).errorLabel }}</span>
      </template>
      <template #cell-state="{ row }">
        <IxBadge :tone="(row as ProviderRowView).healthTone">{{ (row as ProviderRowView).healthLabel }}</IxBadge>
      </template>
    </IxDataTable>
  </IxPanel>
</template>
