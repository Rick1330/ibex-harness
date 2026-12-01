<script setup lang="ts">
import { computed } from "vue"
import { Filter, Flag } from "@lucide/vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import ProviderErrorPanel from "./ProviderErrorPanel.vue"
import ProviderModelsPanel from "./ProviderModelsPanel.vue"
import ProviderReadoutDrawer from "./ProviderReadoutDrawer.vue"
import {
  providerReadout,
  providerRowsFor,
  useProvidersSurface,
  PROVIDERS_CONTRACT,
  type ProviderHealth,
} from "@/lib/provider-content"
import { filterProviderRows } from "@/lib/provider-detail"
import type { ProviderListState } from "@/lib/provider-preview"
import type { PreviewState } from "@/lib/preview-state"

/**
 * The Providers page (board 45).
 *
 * The board's query bar carries one `state` token, a table of provider/model
 * pairs and the error-rate line for the degraded model. The row readout stays a
 * drawer; it names credential presence, never a value.
 */
const props = defineProps<{ state: ProviderListState; previewState: PreviewState }>()
const emit = defineEmits<{ update: [state: ProviderListState] }>()

const surfaceData = useProvidersSurface()

const rows = computed(() =>
  surfaceData.data
    ? filterProviderRows(surfaceData.data.models, { q: props.state.search, healths: props.state.healths })
    : [],
)

const effectiveState = computed<PreviewState>(() =>
  props.previewState === "fixture" && rows.value.length === 0 && (props.state.search || props.state.healths.length)
    ? "empty"
    : props.previewState,
)

const readout = computed(() =>
  surfaceData.data && props.state.provider ? providerReadout(surfaceData.data, props.state.provider) : null,
)
const selectedModels = computed(() =>
  surfaceData.data && props.state.provider ? providerRowsFor(surfaceData.data, props.state.provider) : [],
)
const drawerOpen = computed(() => Boolean(readout.value))

const healthOptions: { value: ProviderHealth | "all"; label: string }[] = [
  { value: "all", label: "any" },
  { value: "healthy", label: "healthy" },
  { value: "degraded", label: "degraded" },
  { value: "down", label: "down" },
]

const filterFields = computed(() =>
  (surfaceData.data?.models ?? []).map((row) => ({
    group: "Provider and model",
    field: `model:${row.providerId}/${row.model}`,
    label: `${row.provider} · ${row.model}`,
  })),
)

function update(patch: Partial<ProviderListState>): void {
  emit("update", { ...props.state, ...patch })
}

function onSearch(text: string): void {
  update({ search: text.slice(0, 120) })
}

function onHealth(value: string): void {
  update({ healths: value === "all" ? [] : [value as ProviderHealth] })
}

function onFilterField(field: string): void {
  const [, value] = field.split(":")
  if (value) update({ search: value })
}

function onOpen(providerId: string): void {
  update({ provider: providerId })
}

function onDrawerOpen(open: boolean): void {
  if (!open) update({ provider: "" })
}

const unavailable = computed(() => surfaceData.status === "unavailable")
function retry(): void {
  void surfaceData.refresh()
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <header class="flex flex-col gap-1">
      <h1 class="ix-page-title text-fg-1" tabindex="-1" data-page-title>Providers</h1>
      <p class="text-sm text-fg-3">Which model providers are in use and how are they doing?</p>
    </header>

    <IxQueryBar
      :tokens="[]"
      :text="state.search"
      label="Filter providers and models"
      placeholder="Filter by provider or model…"
      @submit="onSearch"
    >
      <template #actions>
        <label
          class="inline-flex h-6 items-stretch overflow-hidden rounded-md border border-line bg-raised font-mono text-xs"
        >
          <span class="flex items-center border-r border-line px-1.5 text-fg-3">state</span>
          <select
            class="cursor-pointer bg-transparent pr-1.5 pl-2 text-fg-1 outline-none"
            aria-label="Provider state"
            :value="state.healths.length === 1 ? state.healths[0] : 'all'"
            @change="onHealth(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in healthOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>

        <IxFilterPopover :fields="filterFields" label="Filter by provider or model" @select="onFilterField">
          <template #trigger>
            <button
              type="button"
              class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <Filter :size="13" :stroke-width="1.75" aria-hidden="true" />
              Filters
            </button>
          </template>
        </IxFilterPopover>

        <button
          type="button"
          disabled
          aria-disabled="true"
          title="Read-only"
          class="inline-flex h-6 cursor-not-allowed items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-3 opacity-60"
        >
          <Flag :size="13" :stroke-width="1.75" aria-hidden="true" />
          Save view
        </button>
      </template>
    </IxQueryBar>

    <IxVerdict
      v-if="unavailable"
      tone="unavailable"
      eyebrow="contract failed"
      title="Could not read providers"
      body="Showing nothing rather than old data. Your filters are kept."
      meta="operator.providers.read.v1"
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <PreviewStatePanel
      v-else
      :state="effectiveState"
      surface="Providers"
      :contract="PROVIDERS_CONTRACT"
      empty-title="0 providers match"
      empty-body="Clear the search or reset the state filter."
    >
      <template #skeleton>
        <div class="ix-panel" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading providers</p>
          <div class="flex flex-col gap-3 p-4">
            <span v-for="index in 5" :key="index" class="h-8 animate-pulse rounded bg-raised" />
          </div>
        </div>
      </template>

      <template v-if="surfaceData.data">
        <div class="grid min-w-0 items-stretch gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <ProviderModelsPanel :rows="rows" :selected-provider="state.provider" @open="onOpen" />
          <ProviderErrorPanel :series="surfaceData.data.errorSeries" />
        </div>

        <IxNotExposed
          label="Illustrative fixtures"
          reason="no operator route is served for this surface yet"
          source="design only"
        />
      </template>
    </PreviewStatePanel>

    <ProviderReadoutDrawer
      :open="drawerOpen"
      :readout="readout"
      :models="selectedModels"
      @update:open="onDrawerOpen"
    />
  </div>
</template>
