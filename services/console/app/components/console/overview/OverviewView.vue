<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue"
import { RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxSpark from "@/components/ix/IxSpark.vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import OverviewAttentionPanel from "./OverviewAttentionPanel.vue"
import OverviewCapturePanel from "./OverviewCapturePanel.vue"
import OverviewChangePanel from "./OverviewChangePanel.vue"
import OverviewChartData from "./OverviewChartData.vue"
import OverviewLatencyPanel from "./OverviewLatencyPanel.vue"
import OverviewRunsErrorsPanel from "./OverviewRunsErrorsPanel.vue"
import OverviewRunsPanel from "./OverviewRunsPanel.vue"
import OverviewSourcesPanel from "./OverviewSourcesPanel.vue"
import OverviewVerdict from "./OverviewVerdict.vue"
import { useConsoleDemo } from "@/composables/useConsoleDemo"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { useOperatorAgents, useOperatorContext, useOperatorOverview, usePlatformHealth, useTraceList } from "@/composables/useOperatorData"
import { DEMO_CONTEXT, DEMO_OVERVIEW, DEMO_PLATFORM_HEALTH, DEMO_TRACE_LIST } from "@/lib/console-demo"
import { formatGovernStamp } from "@/lib/govern-format"
import { useLiveLatencySeries } from "@/lib/latency-series"
import { useLiveRunSeries } from "@/lib/run-series"
import { isOperatorAuthError, operatorAuthStatus, operatorFailureDetail } from "@/lib/operator-error"
import {
  OVERVIEW_CONTRACT,
  OVERVIEW_NOTES,
  OVERVIEW_RUNS_LIMIT,
  buildOverviewAttention,
  buildOverviewSources,
  overviewCaptureBands,
  overviewKpis,
  overviewRunRows,
  overviewStaleness,
  overviewVerdict,
  seriesCoverage,
  seriesSpanLabel,
} from "@/lib/overview-view"

/**
 * Overview (board 11).
 *
 * Seven live reads:
 *
 * - `operator.context.v1`, `operator.overview.v1`, `operator.platform.health.v1`
 *   and `operator.trace-list.v1` are read live through the shell's composables;
 * - `operator.agents.v1` is read for the Agent column join, because a trace row
 *   carries an agent id and no name;
 * - both charts read `operator.timeseries.read.v1` live through the seam
 *   (`metric=runs` and `metric=latency`). A failed read renders the panel's own
 *   refusal; neither falls back to a fixture.
 *
 * `Runs`, `Error rate` and `p95 latency` are derived from those same two series,
 * so the figures above a chart describe the window the chart plots. When a
 * series did not resolve the three fall back to what this page read, and their
 * labels say which: `rows on page`, or `matched` when the list reported a
 * matched total.
 *
 * Every other figure is a field a read returned or a statistic of the rows this
 * page read, scoped in words. A failed read renders its own state: no figure is
 * carried over from an earlier visit and no preview fixture is substituted for a
 * refused one.
 */
const AGENT_PAGE_QUERY = new URLSearchParams({ limit: "100" })

const contextState = useOperatorContext()
const overviewState = useOperatorOverview()
const healthState = usePlatformHealth()
const tracesState = useTraceList(new URLSearchParams(`limit=${OVERVIEW_RUNS_LIMIT}`))
const agentsState = useOperatorAgents(() => AGENT_PAGE_QUERY)

const demo = useConsoleDemo()

const overview = computed(() => overviewState.data.value ?? (demoActive.value ? DEMO_OVERVIEW : null))
const health = computed(() => healthState.data.value ?? (demoActive.value ? DEMO_PLATFORM_HEALTH : null))
const traces = computed(() => tracesState.data.value ?? (demoActive.value ? DEMO_TRACE_LIST : null))
const context = computed(() => contextState.data.value ?? (demoActive.value ? DEMO_CONTEXT : null))
const agents = computed(() => agentsState.data.value?.data ?? [])

/**
 * Both charts, and the three figures above them, read one window each through
 * the seam. They are declared before `kpis` so the figures can be derived from
 * the very series the charts plot.
 */
const series = useLiveRunSeries({ cacheKey: "overview-runs-series", surfaceKey: "overview" })
const latencySeries = useLiveLatencySeries({ cacheKey: "overview-latency-series", surfaceKey: "overview" })

/** Demo fixtures only fill a gap the live read left; a production build never enables them. */
const demoActive = computed(
  () => demo.value && (!overviewState.data.value || !healthState.data.value || !tracesState.data.value),
)

/* The page reads live data, so ages are measured against a clock the page owns. */
const nowMs = ref<number | null>(null)
let clock: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  nowMs.value = Date.now()
  clock = setInterval(() => {
    nowMs.value = Date.now()
  }, 15_000)
})
onBeforeUnmount(() => {
  if (clock) clearInterval(clock)
})

const refreshing = ref(false)

const overviewLoading = computed(
  () => !overview.value && !demoActive.value && !overviewState.error.value && overviewState.status.value === "pending",
)
const healthLoading = computed(
  () => !health.value && !demoActive.value && !healthState.error.value && healthState.status.value === "pending",
)
const tracesLoading = computed(
  () => !traces.value && !demoActive.value && !tracesState.error.value && tracesState.status.value === "pending",
)
const agentsLoading = computed(
  () => !agentsState.data.value && !demoActive.value && !agentsState.error.value && agentsState.status.value === "pending",
)

const tracesAuth = computed(() => operatorAuthStatus(tracesState.error.value))
const tracesFailed = computed(() => !demoActive.value && Boolean(tracesState.error.value))
const agentsFailed = computed(() => !demoActive.value && Boolean(agentsState.error.value))
const agentAuth = computed(() => operatorAuthStatus(agentsState.error.value))

/**
 * A page-level refusal is shown only when a read the whole screen rests on was
 * refused. The trace read feeds two panels; the other reads on the same screen
 * are still readable with this session, so those panels carry their own refusal.
 */
const authIssue = computed(
  () =>
    !demoActive.value &&
    (isOperatorAuthError(overviewState.error.value) ||
      isOperatorAuthError(contextState.error.value) ||
      isOperatorAuthError(healthState.error.value)),
)

const staleness = computed(() => overviewStaleness(health.value?.observed_at ?? null, nowMs.value))

const issues = computed(() =>
  buildOverviewAttention({
    health: health.value,
    traces: traces.value,
    staleness: staleness.value,
    healthFailed: !demoActive.value && Boolean(healthState.error.value),
    tracesFailed: tracesFailed.value,
  }),
)

const verdict = computed(() =>
  overviewVerdict({
    flags: {
      hasOverview: Boolean(overview.value),
      hasHealth: Boolean(health.value),
      hasTraces: Boolean(traces.value),
      authIssue: authIssue.value,
      loading: overviewLoading.value || healthLoading.value,
    },
    issues: issues.value,
    health: health.value,
    staleness: staleness.value,
  }),
)

const verdictTone = computed(() => {
  if (verdict.value.tone === "ok") return "healthy" as const
  if (verdict.value.tone === "warning") return "attention" as const
  return "unknown" as const
})

const kpis = computed(() =>
  overviewKpis({
    overview: overview.value,
    health: health.value,
    traces: traces.value,
    series: series.series,
    latencySeries: latencySeries.series,
  }),
)

const SPARK_TONE = {
  runs: "neutral",
  "error-rate": "crit",
  "p95-latency": "warn",
  capture: "accent",
  "ingestion-lag": "warn",
  "active-users": "neutral",
} as const
const captureBands = computed(() => overviewCaptureBands(traces.value))
const runRows = computed(() => overviewRunRows(traces.value, agents.value))
const runCount = computed(() => traces.value?.returned_count ?? 0)

const sources = computed(() =>
  buildOverviewSources({
    context: context.value,
    overview: overview.value,
    health: health.value,
    traces: traces.value,
    agents: agents.value,
    healthFailed: !demoActive.value && Boolean(healthState.error.value),
    tracesFailed: tracesFailed.value,
    agentsFailed: agentsFailed.value,
    loading: overviewLoading.value || healthLoading.value || tracesLoading.value || agentsLoading.value,
  }),
)

const healthStamp = computed(() => (health.value ? formatGovernStamp(health.value.observed_at) : null))

const observedAt = computed(() => {
  const stamps = [health.value?.observed_at, overview.value?.observed_at, context.value?.observed_at, traces.value?.observed_at].filter(
    (stamp): stamp is string => Boolean(stamp),
  )
  if (!stamps.length) return null
  return stamps.reduce((newest, stamp) => (Date.parse(stamp) > Date.parse(newest) ? stamp : newest))
})

const headerState = computed<"live" | "partial" | "illustrative">(() =>
  demoActive.value ? "illustrative" : overview.value && health.value && !authIssue.value ? "live" : "partial",
)

/**
 * The scope line states the tenant the read was scoped to, not its display name:
 * the name and slug ride in the status line below the title, where a reader looks
 * for them, and a second copy in the About disclosure would read as two claims.
 */
const scopeText = computed(() => {
  const slug = overview.value?.org_slug ?? context.value?.org_slug
  if (demoActive.value) return slug ? `${slug} · illustrative development read` : "Illustrative development read"
  return slug ? `${slug} · tenant-scoped read` : "Organization not verified"
})

const windowLabel = computed(() =>
  traces.value
    ? `Query window ${formatGovernStamp(traces.value.query_start)} → ${formatGovernStamp(traces.value.query_end)}.`
    : "No run window was read.",
)

/**
 * What the About disclosure says the charts cover.
 *
 * The page asks for the last 24 hours, but the claim follows the window the
 * response reported, so a shorter retention or a different request cannot leave
 * "24 h" standing in the disclosure.
 */
const rangeText = computed(() => {
  const runs = series.series
  if (!runs) return "one read per load · no chart window was read"
  const coverage = seriesCoverage(runs)
  return coverage
    ? `one read per load · charts over the covered ${coverage.covered} of the ${coverage.window} window; earlier buckets are before retention`
    : `one read per load · charts over the last ${seriesSpanLabel(runs)}`
})

/** What the About popover says the page is resting on. */
const headerVerdict = computed(() => {
  if (demoActive.value) {
    return "Illustrative development read. The operator API is not connected in this environment, so this page is showing recorded design fixtures and makes no production claim."
  }
  const detail = !authIssue.value && overviewState.error.value ? operatorFailureDetail(overviewState.error.value) : null
  const base = `${verdict.value.text} Every value comes from a read on this visit; nothing is carried over from an earlier read.`
  return detail ? `${base} ${detail}` : base
})

const coverageText = computed(
  () => (demoActive.value ? "illustrative fixture read" : "7 live reads"),
)

function refreshAll(): void {
  refreshing.value = true
  /* The series are re-read with the rest: a refreshed KPI row over a stale chart is the same disagreement. */
  void Promise.allSettled([
    contextState.refresh(),
    overviewState.refresh(),
    healthState.refresh(),
    tracesState.refresh(),
    agentsState.refresh(),
    series.refresh(),
    latencySeries.refresh(),
  ])
    .then(() => {
      nowMs.value = Date.now()
    })
    .finally(() => {
      refreshing.value = false
    })
}

function copyCurrentLink(): void {
  if (!import.meta.client) return
  void navigator.clipboard.writeText(`${window.location.origin}/`)
}

const { helpOpen } = useGovernShortcuts({
  keys: { r: refreshAll, y: copyCurrentLink },
})

const shortcutGroups = [
  {
    title: "This page",
    rows: [
      { keys: "r", label: "Re-read every source on this page" },
      { keys: "y", label: "Copy the canonical link to this page" },
      { keys: "g x", label: "Go to Explore" },
      { keys: "?", label: "Show this sheet" },
    ],
  },
]
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Overview"
      :state="headerState"
      :observed="observedAt ? formatGovernStamp(observedAt) : undefined"
      :scope="scopeText"
      :contract="OVERVIEW_CONTRACT"
      :verdict="headerVerdict"
      :range="rangeText"
      :coverage="coverageText"
      :notes="OVERVIEW_NOTES"
    >
      <p class="text-sm leading-5 text-fg-3">What is the organization's memory and context doing right now?</p>
      <template #actions>
        <span class="sr-only" aria-live="polite">{{ refreshing ? "Re-reading the overview sources" : "" }}</span>
        <button type="button" class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs" :disabled="refreshing" @click="refreshAll">
          <RefreshCw :size="13" :stroke-width="2" :class="{ 'animate-spin': refreshing }" aria-hidden="true" />
          Re-read
        </button>
      </template>
    </ConsolePageHeader>

    <p class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.6875rem] leading-4 text-fg-3">
      <span class="text-fg-2">{{ overview?.org_name ?? context?.org_name ?? "Organization not verified" }}</span>
      <span v-if="overview?.org_slug" class="font-mono"> · {{ overview.org_slug }}</span>
      <span aria-hidden="true">·</span>
      <span :title="healthStamp ?? undefined">
        Health
        <span :class="staleness.stale ? 'text-warn' : 'text-fg-2'">{{ staleness.label }}</span>
        <span v-if="healthStamp" class="sr-only"> (read {{ healthStamp }})</span>
      </span>
    </p>

    <OverviewVerdict
      :tone="verdictTone"
      :title="verdict.text"
      :body="verdict.caveat ?? undefined"
      meta="operator.overview.read.v1 · operator.platform.health.v1"
      :sign-in="authIssue"
    />

    <div class="overview-kpis">
      <IxKpiRow>
        <IxKpi
          v-for="kpi in kpis"
          :key="kpi.id"
          :label="kpi.label"
          :value="kpi.value"
          :delta="kpi.delta ?? undefined"
        >
          <template v-if="kpi.spark.length > 1" #spark>
            <IxSpark
              :values="kpi.spark"
              :label="`${kpi.label} per bucket, from the timeseries`"
              :width="84"
              :height="22"
              :tone="SPARK_TONE[kpi.id]"
            />
          </template>
        </IxKpi>
      </IxKpiRow>
    </div>

    <section class="grid min-w-0 gap-4 xl:grid-cols-[1.45fr_1fr]">
      <OverviewRunsErrorsPanel :series="series.series" :pending="series.pending" :reason="series.reason" />
      <OverviewLatencyPanel :series="latencySeries.series" :pending="latencySeries.pending" :reason="latencySeries.reason" />
    </section>

    <OverviewChartData
      :run-series="series.series"
      :run-pending="series.pending"
      :run-reason="series.reason"
      :latency-series="latencySeries.series"
      :latency-pending="latencySeries.pending"
      :latency-reason="latencySeries.reason"
    />

    <section class="grid min-w-0 gap-4 xl:grid-cols-2">
      <OverviewAttentionPanel
        :rows="issues"
        :loading="overviewLoading || healthLoading || tracesLoading"
      />
      <OverviewChangePanel />
    </section>

    <section class="grid min-w-0 gap-4 xl:grid-cols-2 2xl:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
      <div class="flex min-w-0 flex-col gap-4">
        <OverviewCapturePanel :bands="captureBands" :total="runCount" />
        <OverviewSourcesPanel
          :sources="sources"
          :context="context"
          :now-ms="nowMs"
          :stream-enabled="!demoActive && Boolean(overview)"
        />
      </div>

      <OverviewRunsPanel
        :rows="runRows"
        :loading="tracesLoading || agentsLoading"
        :failed="tracesFailed || agentsFailed"
        :auth-status="tracesAuth ?? agentAuth"
        :window-label="windowLabel"
        :page-refusal="authIssue"
        @refresh="refreshAll"
      />
    </section>

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>

<style scoped>
/* Board 94: at 390 the six figures do not fit on one line. Two per row keeps
   the value readable instead of letting six columns squeeze into 44px each. */
@media (max-width: 767px) {
  .overview-kpis :deep(.ix-kpi) {
    flex: 1 1 42%;
    border-right: 0;
    border-bottom: 1px solid var(--ix-line-subtle);
  }

  .overview-kpis :deep(.ix-kpi:nth-child(2n)) {
    border-right: 0;
  }

  .overview-kpis :deep(.ix-kpi:nth-child(odd)) {
    border-right: 1px solid var(--ix-line-subtle);
  }

  .overview-kpis :deep(.ix-kpi:nth-last-child(-n + 2)) {
    border-bottom: 0;
  }
}
</style>
