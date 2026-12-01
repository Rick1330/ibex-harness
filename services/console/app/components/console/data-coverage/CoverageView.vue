<script setup lang="ts">
import { computed, ref } from "vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import CoverageTable from "./CoverageTable.vue"
import {
  COVERAGE_GAPS,
  COVERAGE_HOW_A_GAP_CLOSES,
  COVERAGE_SOURCES,
  COVERAGE_WHY_ONE_PAGE,
  coverageCountLabel,
} from "@/lib/coverage-report"
import { buildCoverageReport, type CoverageReport } from "@/lib/coverage-view"

/**
 * Data coverage (board 39).
 *
 * The board's page: four counts, the contract table with its `Used by` and
 * `Registry` columns, then `Why one page`, `How a gap closes` and the one dashed
 * row the design draws. Everything is derived from the repository's own
 * registries; the page reads no operator route and makes no request.
 */
const report = useAsyncData<CoverageReport>("coverage-report", async () => buildCoverageReport(), {
  server: true,
  watch: [],
})

const data = computed(() => report.data.value ?? null)
const pending = computed(() => (report.status.value === "pending" || report.status.value === "idle") && data.value === null)
const failed = computed(() => report.error.value != null)
const empty = computed(() => !pending.value && !failed.value && (data.value?.rows.length ?? 0) === 0)
const degraded = computed(() => data.value?.degraded === true)

const summary = computed(() => data.value?.summary ?? null)

type CoverageKpi = {
  label: string
  value: string
  delta?: string
  deltaTone?: "neutral" | "ok" | "warn" | "crit"
}

const kpis = computed<CoverageKpi[]>(() => {
  const entry = summary.value
  if (!entry) return []
  return [
    {
      label: "Live contracts",
      value: String(entry.live),
      delta: `${entry.livePercent}%`,
      deltaTone: "ok",
    },
    {
      label: "Not served",
      value: String(entry.notServed),
      delta: "shown as inline markers",
      deltaTone: "warn",
    },
    {
      label: "Preview",
      value: String(entry.preview),
      delta: "fixtures, labelled",
      deltaTone: "neutral",
    },
    {
      label: "Pages fully live",
      value: `${entry.fullyLiveSurfaces} of ${entry.totalSurfaces}`,
    },
  ]
})

const refreshing = ref(false)

async function refresh(): Promise<void> {
  refreshing.value = true
  try {
    await report.refresh()
  } finally {
    refreshing.value = false
  }
}

const sources = COVERAGE_SOURCES.join(" · ")
</script>

<template>
  <div class="flex w-full min-w-0 flex-1 flex-col gap-3 pb-2">
    <ConsolePageHeader
      title="Data coverage"
      state="live"
      :observed="data ? 'Read from the build registries' : undefined"
      :verdict="summary ? `${summary.live} of ${summary.total} contracts are served.` : 'Reading the coverage registry.'"
      :contract="sources"
      scope="Console-wide"
      range="Current build"
      :coverage="`${summary?.live ?? 0} live contracts`"
    >
      <div class="text-sm text-fg-3">What this console can and cannot show, by contract.</div>
    </ConsolePageHeader>

    <div v-if="pending" class="grid grid-cols-2 gap-2 rounded-[10px] border border-line bg-surface p-4 md:grid-cols-4" aria-busy="true">
      <div v-for="index in 4" :key="index" class="flex flex-col gap-2">
        <span class="h-3 w-24 rounded bg-raised motion-safe:animate-pulse" />
        <span class="h-7 w-12 rounded bg-raised motion-safe:animate-pulse" />
      </div>
    </div>
    <IxKpiRow v-else-if="kpis.length">
      <IxKpi
        v-for="kpi in kpis"
        :key="kpi.label"
        :label="kpi.label"
        :value="kpi.value"
        :delta="kpi.delta"
        :delta-tone="kpi.deltaTone"
      />
    </IxKpiRow>

    <IxVerdict
      v-if="failed"
      tone="down"
      title="Coverage registry unavailable"
      :body="(report.error.value as Error | null)?.message ?? 'The registry did not resolve.'"
      :meta="sources"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" :disabled="refreshing" @click="refresh">Retry</button>
      </template>
    </IxVerdict>

    <p v-else-if="degraded" class="font-mono text-xs text-warn">
      {{ data?.issues.length }} registry row(s) disagree with the surface registry.
    </p>

    <div class="grid min-w-0 gap-3 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <IxPanel
        title="Contracts"
        :sub="summary ? coverageCountLabel(summary) : 'reading the registry'"
        flush
        class="min-w-0"
      >
        <CoverageTable :rows="data?.rows ?? []" :loading="pending" />
      </IxPanel>

      <div class="flex min-w-0 flex-col gap-3">
        <IxPanel :title="COVERAGE_WHY_ONE_PAGE.title">
          <p class="text-sm leading-[1.375rem] text-fg-2">{{ COVERAGE_WHY_ONE_PAGE.body }}</p>
        </IxPanel>

        <IxPanel title="How a gap closes">
          <ol class="flex flex-col">
            <li
              v-for="step in COVERAGE_HOW_A_GAP_CLOSES"
              :key="step.label"
              class="flex items-center justify-between gap-3 border-b border-line-subtle py-2 text-xs last:border-b-0"
            >
              <span class="text-fg-3">{{ step.label }}</span>
              <span class="font-mono text-fg-2">{{ step.value }}</span>
            </li>
          </ol>
        </IxPanel>

        <IxNotExposed
          v-for="gap in COVERAGE_GAPS"
          :key="gap.label"
          :label="gap.label"
          :reason="gap.reason"
          :source="gap.source"
        />
      </div>
    </div>

    <p v-if="empty" class="text-xs text-fg-3">No coverage is claimed.</p>
  </div>
</template>
