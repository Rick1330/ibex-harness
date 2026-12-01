<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue"
import { RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import IxVerdict, { type VerdictTone } from "@/components/console/IxVerdict.vue"
import PlatformDependencyPanel from "./PlatformDependencyPanel.vue"
import PlatformGapsPanel from "./PlatformGapsPanel.vue"
import PlatformQueuePanel from "./PlatformQueuePanel.vue"
import PlatformRawPanel from "./PlatformRawPanel.vue"
import PlatformRecoveryPanel from "./PlatformRecoveryPanel.vue"
import PlatformSignalStrip from "./PlatformSignalStrip.vue"
import PlatformTrendPanels from "./PlatformTrendPanels.vue"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { usePlatformHealth } from "@/composables/useOperatorData"
import { formatGovernStamp } from "@/lib/govern-format"
import { platformHref, type PlatformState, type PlatformTab } from "@/lib/govern-query"
import { describeSessionReadFailure } from "@/lib/session-read"
import { platformReadinessState } from "@/lib/platform-readiness"
import {
  PLATFORM_CONTRACT,
  PLATFORM_COVERAGE,
  PLATFORM_TABS,
  platformDependencyRows,
  platformQueueItems,
  platformRecoveryItems,
  platformSignals,
  platformStaleness,
  platformTrends,
  platformVerdict,
} from "@/lib/platform-view"

/**
 * Platform (board 38).
 *
 * One live contract, `operator.platform.health.v1`, read once per visit. The page
 * is the board's snapshot: the verdict, the six figures, the three trend panels,
 * the dependency table and the recovery readout, in that order.
 *
 * A failed read fails closed: no fixture, no demo snapshot, no carried-over
 * value. The `?tab=` URL contract is unchanged (`dependencies`, `pipeline`,
 * `recovery`, `raw`); the default tab is the board-38 health overview.
 */
const props = defineProps<{ state: PlatformState }>()
const emit = defineEmits<{ update: [state: PlatformState] }>()

const healthState = usePlatformHealth()

const health = computed(() => healthState.data.value ?? null)
const failure = computed(() => (healthState.error.value ? describeSessionReadFailure(healthState.error.value) : null))
const authStatus = computed<401 | 403 | null>(() => {
  const status = failure.value?.status ?? null
  return status === 401 || status === 403 ? status : null
})
const authIssue = computed(() => authStatus.value !== null)
const loading = computed(
  () =>
    health.value === null &&
    healthState.error.value == null &&
    (healthState.status.value === "pending" || healthState.status.value === "idle"),
)

const refreshing = ref(false)
const nowMs = ref<number | null>(null)
let clock: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  nowMs.value = Date.now()
  clock = setInterval(() => {
    nowMs.value = Date.now()
  }, 10_000)
})
onBeforeUnmount(() => {
  if (clock) clearInterval(clock)
})

const readiness = computed(() =>
  platformReadinessState({ health: health.value, authIssue: authIssue.value, loading: loading.value }),
)
const staleness = computed(() => platformStaleness(health.value?.observed_at ?? null, nowMs.value))
const verdict = computed(() =>
  platformVerdict({
    health: health.value,
    readiness: readiness.value,
    staleness: staleness.value,
    failureDetail: failure.value?.message ?? null,
  }),
)

const verdictTone = computed<VerdictTone>(() => {
  if (verdict.value.tone === "ok") return "healthy"
  if (verdict.value.tone === "warning") return "attention"
  return "unknown"
})

const signals = computed(() => platformSignals({ health: health.value }))
const trends = computed(() => platformTrends(health.value))
const rows = computed(() => platformDependencyRows(health.value))
const queueItems = computed(() => platformQueueItems(health.value))
const recoveryItems = computed(() => platformRecoveryItems(health.value))
const resolved = computed(() => health.value !== null)

const range = computed(() =>
  health.value ? formatGovernStamp(health.value.observed_at) : "No snapshot read",
)

const tabs = PLATFORM_TABS.map((tab) => ({ value: tab.id, label: tab.label }))

function update(patch: Partial<PlatformState>): void {
  emit("update", { ...props.state, ...patch })
}

async function refreshHealth(): Promise<void> {
  refreshing.value = true
  try {
    await healthState.refresh()
    nowMs.value = Date.now()
  } finally {
    refreshing.value = false
  }
}

function copyCurrentLink(): void {
  if (!import.meta.client) return
  void navigator.clipboard.writeText(`${window.location.origin}${platformHref(props.state)}`)
}

const { helpOpen } = useGovernShortcuts({
  keys: {
    r: refreshHealth,
    y: copyCurrentLink,
    "1": () => update({ tab: "dependencies" }),
    "2": () => update({ tab: "pipeline" }),
    "3": () => update({ tab: "recovery" }),
    "4": () => update({ tab: "raw" }),
  },
})

const shortcutGroups = [
  {
    title: "This page",
    rows: [
      { keys: "1 / 2 / 3 / 4", label: "Health overview · Ingestion and outbox · Recovery and deployment · Snapshot payload" },
      { keys: "r", label: "Re-read the platform snapshot" },
      { keys: "y", label: "Copy link to this tab" },
      { keys: "g x", label: "Go to Explore" },
      { keys: "g e", label: "Go to Evidence" },
      { keys: "?", label: "Show this sheet" },
    ],
  },
]
</script>

<template>
  <div class="flex w-full min-w-0 flex-1 flex-col gap-3 pb-2">
    <ConsolePageHeader
      title="Platform"
      state="live"
      :observed="health?.observed_at ? formatGovernStamp(health.observed_at) : undefined"
      :verdict="verdict.text"
      :contract="PLATFORM_CONTRACT"
      scope="Platform-wide"
      :range="range"
      :coverage="PLATFORM_COVERAGE"
      :request="failure?.requestId ?? null"
    >
      <div class="text-sm text-fg-3">Are dependencies, ingestion and recovery healthy?</div>
      <template #actions>
        <span class="sr-only" aria-live="polite">{{ refreshing ? "Re-reading the platform snapshot" : "" }}</span>
        <button type="button" class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs" :disabled="refreshing" @click="refreshHealth">
          <RefreshCw :size="13" :stroke-width="2" :class="{ 'animate-spin': refreshing }" aria-hidden="true" />
          Re-read
        </button>
      </template>
    </ConsolePageHeader>

    <IxTabs :tabs="tabs" :model-value="state.tab" label="Platform sections" @update:model-value="update({ tab: $event as PlatformTab })" />

    <template v-if="state.tab === 'dependencies'">
      <IxVerdict
        :tone="verdictTone"
        :title="verdict.text"
        :body="verdict.caveat ?? undefined"
        :meta="PLATFORM_CONTRACT"
        :sign-in="authStatus === 401"
      />

      <div
        v-if="loading"
        class="grid grid-cols-2 gap-2 rounded-[10px] border border-line bg-surface p-4 md:grid-cols-3 xl:grid-cols-6"
        aria-busy="true"
      >
        <div v-for="index in 6" :key="index" class="flex flex-col gap-2">
          <span class="h-3 w-20 rounded bg-raised motion-safe:animate-pulse" />
          <span class="h-7 w-24 rounded bg-raised motion-safe:animate-pulse" />
        </div>
      </div>
      <PlatformSignalStrip v-else :signals="signals" />

      <PlatformTrendPanels :trends="trends" />

      <div class="grid min-w-0 gap-3 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <PlatformDependencyPanel
          :rows="rows"
          :resolved="resolved"
          :loading="loading"
          @retry="refreshHealth"
        />

        <div class="flex min-w-0 flex-col gap-3">
          <PlatformRecoveryPanel :items="recoveryItems" />
          <IxNotExposed
            label="Capacity and cost"
            reason="not exposed by the platform contract"
            source="operator.platform.capacity"
          />
          <IxNotExposed
            label="Raw health payload"
            reason="available behind About this data"
            source="operator.platform.health.v1"
          />
        </div>
      </div>

      <PlatformGapsPanel :resolved="resolved" />
    </template>

    <PlatformQueuePanel v-else-if="state.tab === 'pipeline'" :items="queueItems" :resolved="resolved" />
    <PlatformRecoveryPanel v-else-if="state.tab === 'recovery'" :items="recoveryItems" />
    <PlatformRawPanel v-else :health="health" @retry="refreshHealth" />

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>
