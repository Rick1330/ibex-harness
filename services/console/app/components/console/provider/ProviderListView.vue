<script setup lang="ts">
import { computed } from "vue"
import { Filter } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import ProviderErrorPanel from "./ProviderErrorPanel.vue"
import ProviderModelsPanel from "./ProviderModelsPanel.vue"
import ProviderReadoutDrawer from "./ProviderReadoutDrawer.vue"
import {
  providerCount,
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
 * The provider manifest is a design-only surface, so the seam returns the labelled
 * fixture and `readLive` throws. The URL's `provider` field selects a row for the
 * read-only configuration drawer; `q` and `health` narrow the table. Both are the
 * existing provider query contract, unchanged.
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
  { value: "all", label: "any state" },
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

const notes = [
  {
    lead: "Nothing here is served.",
    body: "operator.providers.read.v1 is the intended contract. No operator route serves it, so every row, rate and series is a labelled fixture and no provider is contacted.",
  },
  {
    lead: "A credential is presence only.",
    body: "The drawer reports whether a credential is present, its scope and its rotation window. The console never requests a credential value and never renders one, not even a prefix.",
  },
  {
    lead: "Health is a word.",
    body: "Healthy, degraded and down are the whole vocabulary, and each renders with its word beside the tone. A rate-limit state is separate from health: a provider can be healthy and throttled.",
  },
  {
    lead: "Read-only.",
    body: "No rotate, test, failover or edit control exists. Changing routing or rotating a credential needs a privileged write contract the console does not have.",
  },
]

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
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Providers"
      state="illustrative"
      :verdict="
        surfaceData.data
          ? `Preview renders ${providerCount(surfaceData.data)} providers and ${surfaceData.data.models.length} model pairs. The provider manifest is not served, so no configuration, credential or rate-limit state is claimed.`
          : 'Preview renders provider manifests. The manifest is not served, so no state is claimed.'
      "
      :contract="`${PROVIDERS_CONTRACT} · design only`"
      scope="Organization · inference providers"
      range="24 h traffic and error series"
      :observed="surfaceData.data?.observedAt"
      coverage="0% live · illustrative only"
      :notes="notes"
    >
      <div class="text-sm text-fg-3">Which model providers are in use and how are they doing?</div>
    </ConsolePageHeader>

    <IxQueryBar
      :tokens="[]"
      :text="state.search"
      label="Filter providers and models"
      placeholder="Filter by provider or model…"
      @submit="onSearch"
    >
      <template #actions>
        <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
          <span class="text-fg-3">State</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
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
              class="inline-flex h-6 items-center gap-1.5 rounded border border-line bg-raised px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              title="Build a filter (F)"
            >
              <Filter :size="13" :stroke-width="1.75" aria-hidden="true" />
              Filters
            </button>
          </template>
        </IxFilterPopover>
      </template>
    </IxQueryBar>

    <PreviewStatePanel
      :state="effectiveState"
      surface="Providers"
      :contract="PROVIDERS_CONTRACT"
      empty-title="No provider or model matches this view"
      empty-body="Clear the search or set the state filter back to any state."
    >
      <template #skeleton>
        <div class="ix-panel" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading providers</p>
          <div class="flex flex-col gap-3 p-4">
            <span v-for="index in 5" :key="index" class="h-8 animate-pulse rounded bg-raised" />
          </div>
        </div>
      </template>

      <div v-if="surfaceData.data" class="flex min-w-0 flex-col gap-4">
        <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
          <ProviderModelsPanel :rows="rows" :selected-provider="state.provider" @open="onOpen" />
          <ProviderErrorPanel :series="surfaceData.data.errorSeries" />
        </div>

        <div class="flex flex-wrap items-center justify-between gap-2">
          <IxNotExposed
            label="Illustrative fixtures"
            reason="no operator route is served for this surface yet"
            source="design only"
          />
          <span class="font-mono text-[0.6875rem] text-fg-3">observed {{ surfaceData.data.observedAt }}</span>
        </div>
      </div>
    </PreviewStatePanel>

    <ProviderReadoutDrawer
      :open="drawerOpen"
      :readout="readout"
      :models="selectedModels"
      @update:open="onDrawerOpen"
    />
  </div>
</template>
