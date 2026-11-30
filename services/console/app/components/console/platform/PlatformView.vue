<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue"
import { RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import IxVerdict, { type VerdictTone } from "@/components/console/IxVerdict.vue"
import PlatformDependencyPanel from "./PlatformDependencyPanel.vue"
import PlatformGapsPanel from "./PlatformGapsPanel.vue"
import PlatformPipelinePanel from "./PlatformPipelinePanel.vue"
import PlatformQueuePanel from "./PlatformQueuePanel.vue"
import PlatformRawPanel from "./PlatformRawPanel.vue"
import PlatformRecoveryPanel from "./PlatformRecoveryPanel.vue"
import PlatformSignalStrip from "./PlatformSignalStrip.vue"
import PlatformSourcesPanel from "./PlatformSourcesPanel.vue"
import PlatformTrendPanels from "./PlatformTrendPanels.vue"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { usePlatformHealth, useOperatorContext } from "@/composables/useOperatorData"
import { formatGovernStamp } from "@/lib/govern-format"
import { platformHref, type PlatformState, type PlatformTab } from "@/lib/govern-query"
import { describeSessionReadFailure } from "@/lib/session-read"
import { platformReadinessState } from "@/lib/platform-readiness"
import {
  PLATFORM_CONTRACT,
  PLATFORM_COVERAGE,
  PLATFORM_NOTES,
  PLATFORM_TABS,
  platformDependencyRows,
  platformFreshness,
  platformPipelineFields,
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
 * is a snapshot, not a dashboard product: it has no history, no incident feed, no
 * objective and no capacity read, and each of those absences is a named gap
 * (`IxNotExposed`) rather than a chart or a zero.
 *
 * A failed read fails closed: no fixture, no demo snapshot, no carried-over
 * value. The `?tab=` URL contract is unchanged (`dependencies`, `pipeline`,
 * `recovery`, `raw`); the default tab is the board-38 health overview.
 */
const props = defineProps<{ state: PlatformState }>()
const emit = defineEmits<{ update: [state: PlatformState] }>()

const healthState = usePlatformHealth()
const contextState = useOperatorContext()

const health = computed(() => healthState.data.value ?? null)
const context = computed(() => contextState.data.value ?? null)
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

const signals = computed(() => platformSignals({ health: health.value, staleness: staleness.value }))
const freshness = computed(() => platformFreshness(health.value, staleness.value))
const trends = computed(() => platformTrends(health.value))
const rows = computed(() => platformDependencyRows(health.value))
const queueItems = computed(() => platformQueueItems(health.value))
const recoveryItems = computed(() => platformRecoveryItems(health.value))
const pipelineFields = computed(() => platformPipelineFields(health.value))
const resolved = computed(() => health.value !== null)
const noChecks = computed(() => resolved.value && rows.value.length === 0)

const scopeText = computed(() => {
  const slug = context.value?.org_slug ?? null
  return slug ? `Platform-wide · read with the ${slug} operator session` : "Platform-wide · read with the operator session"
})

const headerVerdict = computed(() => {
  const boundary =
    "One snapshot of one contract, read when this page was opened. It is not a history, an incident record, or a service objective."
  if (health.value) return `${verdict.value.text} ${boundary}`
  return `${verdict.value.text} ${failure.value?.message ?? "The health read did not resolve."} Nothing is inferred to fill the gap.`
})

const range = computed(() =>
  health.value
    ? `Single snapshot observed ${formatGovernStamp(health.value.observed_at)} · stale after 5 minutes`
    : "Single snapshot · none observed on this visit",
)

const tabs = PLATFORM_TABS.map((tab) => ({ value: tab.id, label: tab.label }))

const retryLabel = computed(() => (health.value ? "Re-read" : "Retry"))

function update(patch: Partial<PlatformState>): void {
  emit("update", { ...props.state, ...patch })
}

async function refreshHealth(): Promise<void> {
  refreshing.value = true
  try {
    await Promise.allSettled([healthState.refresh(), contextState.refresh()])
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
  <div class="mx-auto flex w-full max-w-[100rem] min-w-0 flex-1 flex-col gap-3 pb-2">
    <ConsolePageHeader
      title="Platform"
      state="live"
      :observed="health?.observed_at ? formatGovernStamp(health.observed_at) : undefined"
      :verdict="headerVerdict"
      :contract="PLATFORM_CONTRACT"
      :scope="scopeText"
      :range="range"
      :coverage="PLATFORM_COVERAGE"
      :request="failure?.requestId ?? null"
      :notes="PLATFORM_NOTES"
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
        eyebrow="Current snapshot"
        :title="verdict.text"
        :body="verdict.caveat ?? undefined"
        :meta="health?.observed_at ? `${PLATFORM_CONTRACT} · ${formatGovernStamp(health.observed_at)}` : PLATFORM_CONTRACT"
        :sign-in="authStatus === 401"
      >
        <template v-if="!loading" #actions>
          <button type="button" class="ix-button-secondary" @click="refreshHealth">{{ retryLabel }}</button>
        </template>
      </IxVerdict>

      <div
        v-if="loading"
        class="grid grid-cols-2 gap-2 rounded-[10px] border border-line bg-surface p-4 md:grid-cols-3 xl:grid-cols-6"
        aria-busy="true"
        aria-live="polite"
      >
        <p class="sr-only">Reading the platform snapshot</p>
        <div v-for="index in 6" :key="index" class="flex flex-col gap-2">
          <span class="h-3 w-20 rounded bg-raised motion-safe:animate-pulse" />
          <span class="h-7 w-24 rounded bg-raised motion-safe:animate-pulse" />
          <span class="h-3 w-full rounded bg-raised motion-safe:animate-pulse" />
        </div>
      </div>
      <PlatformSignalStrip v-else :signals="signals" />

      <p class="flex flex-wrap items-center gap-x-2 gap-y-1 font-mono text-[0.6875rem] leading-4 text-fg-3">
        <span>{{ freshness }}</span>
        <span aria-hidden="true">·</span>
        <span>src {{ PLATFORM_CONTRACT }}</span>
        <span v-if="health && verdict.tone !== 'ok'" class="text-warn">
          · data ends at {{ formatGovernStamp(health.observed_at) }}
        </span>
      </p>

      <PlatformTrendPanels :trends="trends" />

      <div class="grid min-w-0 gap-3 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <PlatformDependencyPanel
          :rows="rows"
          :resolved="resolved"
          :loading="loading"
          :auth-issue="authIssue"
          @retry="refreshHealth"
        />

        <div class="flex min-w-0 flex-col gap-3">
          <PlatformRecoveryPanel
            :items="recoveryItems"
            :last-backup-at="health?.last_backup_at ?? null"
            :now-ms="nowMs"
            :resolved="resolved"
          />
          <PlatformQueuePanel :items="queueItems" :resolved="resolved" />
        </div>
      </div>

      <div class="grid min-w-0 gap-3 xl:grid-cols-2">
        <PlatformGapsPanel :resolved="resolved" />
        <PlatformSourcesPanel
          :health="health"
          :context="context"
          :staleness="staleness"
          :failure="failure"
          :loading="loading"
          :auth-issue="authIssue"
          :now-ms="nowMs"
        />
      </div>

      <p v-if="noChecks" class="text-[0.6875rem] leading-4 text-fg-3">
        An empty dependency report is not a healthy report. The ingestion and recovery values above are still the
        snapshot's own fields.
      </p>
    </template>

    <PlatformPipelinePanel v-else-if="state.tab === 'pipeline'" :fields="pipelineFields" :resolved="resolved" />
    <PlatformRecoveryPanel
      v-else-if="state.tab === 'recovery'"
      :items="recoveryItems"
      :last-backup-at="health?.last_backup_at ?? null"
      :now-ms="nowMs"
      :resolved="resolved"
    />
    <PlatformRawPanel v-else :health="health" @retry="refreshHealth" />

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>
