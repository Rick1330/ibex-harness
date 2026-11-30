<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import type { ProviderModelRow } from "@/lib/provider-content"
import { providerRowViews, type ProviderRowView } from "@/lib/provider-detail"

/**
 * "Providers and models" (board 45).
 *
 * The board's six columns over the four provider/model pairs in use. A row's
 * provider name is a button that opens the read-only configuration readout;
 * nothing else on the row is interactive, and the readout never renders a
 * credential value.
 */
const props = defineProps<{
  rows: ProviderModelRow[]
  selectedProvider: string
}>()

const emit = defineEmits<{ open: [providerId: string] }>()

const views = computed(() => providerRowViews(props.rows))

const columns = [
  { key: "provider", header: "Provider and model" },
  { key: "agents", header: "Agents", align: "right" as const, mono: true, width: "6rem" },
  { key: "requests", header: "Requests, 24 h", align: "right" as const, mono: true, width: "9rem" },
  { key: "p95", header: "p95", align: "right" as const, mono: true, width: "6rem" },
  { key: "error", header: "Error rate", align: "right" as const, mono: true, width: "7rem" },
  { key: "state", header: "State", width: "8rem" },
]

const rowKey = (row: never): string => (row as ProviderRowView).id
const rowTone = (row: never): "ok" | "warn" | "crit" | undefined => (row as ProviderRowView).healthTone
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
      :row-tone="rowTone"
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
          <span class="truncate text-[0.6875rem] leading-4 text-fg-3">{{ (row as ProviderRowView).roles }}</span>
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

    <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
      <IxSourceLabel source="operator.providers.read.v1 · design only" />
      <span class="text-[0.6875rem] leading-4 text-fg-3">
        Health is a word, not a colour. Traffic is a 24-hour count.
      </span>
    </div>
  </IxPanel>
</template>
