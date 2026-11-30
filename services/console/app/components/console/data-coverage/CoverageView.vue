<script setup lang="ts">
import { computed, ref } from "vue"
import { Layers, RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import CoverageTable from "./CoverageTable.vue"
import {
  COVERAGE_GAPS,
  COVERAGE_HOW_A_GAP_CLOSES,
  COVERAGE_MEANING,
  COVERAGE_SOURCES,
  COVERAGE_WHY_ONE_PAGE,
  coverageCountLabel,
  coverageSurface,
} from "@/lib/coverage-report"
import { buildCoverageReport, type CoverageReport } from "@/lib/coverage-view"

/**
 * Data coverage (board 39).
 *
 * The page answers one question — what can this console show, by contract — and
 * answers it from the repository's own registries, not from tenant data. It
 * reads no operator route, makes no request, and has no request id; a failure
 * here can only be the build contradicting itself, which is why the error state
 * names the two registry files rather than an endpoint.
 *
 * The surface is the existing `platform` definition (plan D5), resolved through
 * `surfaces.ts`; `/coverage` adds no surface and promotes none.
 */
const surface = coverageSurface()

const report = useAsyncData<CoverageReport>("coverage-report", async () => buildCoverageReport(), {
  server: true,
  watch: [],
})

const refreshing = ref(false)

const data = computed(() => report.data.value ?? null)
const pending = computed(() => (report.status.value === "pending" || report.status.value === "idle") && data.value === null)
const failed = computed(() => report.error.value != null)
const empty = computed(() => !pending.value && !failed.value && (data.value?.rows.length ?? 0) === 0)
const degraded = computed(() => data.value?.degraded === true)

const summary = computed(() => data.value?.summary ?? null)
const kpis = computed(() => {
  const entry = summary.value
  if (!entry) return []
  return [
    {
      label: "Live contracts",
      value: String(entry.live),
      helper: `${entry.livePercent}% of ${entry.total} registered rows`,
    },
    {
      label: "Not served",
      value: String(entry.notServed),
      helper: "shown as inline markers",
    },
    {
      label: "Preview",
      value: String(entry.preview),
      helper: "fixtures, labelled",
    },
    {
      label: "Surfaces fully live",
      value: `${entry.fullyLiveSurfaces} of ${entry.totalSurfaces}`,
      helper: "from shared/operator/surfaces.ts",
    },
  ]
})

const headerVerdict = computed(() => {
  if (failed.value) {
    return `The coverage registry did not resolve: ${(report.error.value as Error | null)?.message ?? "no message"}. No row is substituted, so the table stays empty.`
  }
  if (!data.value) return "Reading the console's contract registry."
  return `${data.value.summary.live} of ${data.value.summary.total} contracts are served. Every other row is a named gap: the console renders an explicit marker instead of a value.`
})

const notes = [
  {
    lead: "Coverage is a contract claim.",
    body: COVERAGE_MEANING,
  },
  {
    lead: "A zero is still a claim.",
    body: "A count on this page is derived from the registry rows above it. No cell is a sample, an estimate, or a placeholder, and an unknown contract is shown as a gap rather than as zero coverage.",
  },
  {
    lead: "No surface is promoted here.",
    body: "This page reports the availability `shared/operator/surfaces.ts` already declares. Reading coverage does not make a preview surface live, and it adds no surface of its own.",
  },
]

const sources = COVERAGE_SOURCES.join(" · ")

async function refresh(): Promise<void> {
  refreshing.value = true
  try {
    await report.refresh()
  } finally {
    refreshing.value = false
  }
}
</script>

<template>
  <div class="mx-auto flex w-full max-w-[100rem] min-w-0 flex-1 flex-col gap-3 pb-2">
    <ConsolePageHeader
      title="Data coverage"
      state="live"
      :observed="data ? 'Read from the build registries' : undefined"
      :verdict="headerVerdict"
      :contract="sources"
      scope="Console-wide · no tenant data read"
      range="Current build · contract set as committed"
      :coverage="`${surface.label} surface definition · ${surface.availability} · no new surface`"
      :notes="notes"
    >
      <div class="text-sm text-fg-3">What this console can and cannot show, by contract.</div>
      <template #actions>
        <span class="sr-only" aria-live="polite">{{ refreshing ? "Re-reading the coverage registry" : "" }}</span>
        <button type="button" class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs" :disabled="refreshing" @click="refresh">
          <RefreshCw :size="13" :stroke-width="2" :class="{ 'animate-spin': refreshing }" aria-hidden="true" />
          Re-read
        </button>
      </template>
    </ConsolePageHeader>

    <div v-if="pending" class="grid grid-cols-2 gap-2 rounded-[10px] border border-line bg-surface p-4 md:grid-cols-4" aria-busy="true" aria-live="polite">
      <p class="sr-only">Reading the coverage registry</p>
      <div v-for="index in 4" :key="index" class="flex flex-col gap-2">
        <span class="h-3 w-24 rounded bg-raised motion-safe:animate-pulse" />
        <span class="h-7 w-12 rounded bg-raised motion-safe:animate-pulse" />
        <span class="h-3 w-full rounded bg-raised motion-safe:animate-pulse" />
      </div>
    </div>
    <IxKpiRow v-else-if="kpis.length" label="Coverage counts">
      <IxKpi v-for="kpi in kpis" :key="kpi.label" :label="kpi.label" :value="kpi.value" :helper="kpi.helper" />
    </IxKpiRow>

    <IxVerdict
      v-if="failed"
      tone="down"
      eyebrow="Registry read"
      title="Coverage registry unavailable"
      :body="`${(report.error.value as Error | null)?.message ?? 'The registry did not resolve.'} No row is shown, and no count is inferred from a partial read.`"
      :meta="`${sources} · no request issued`"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
      </template>
    </IxVerdict>

    <p
      v-else-if="degraded"
      class="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-[10px] border border-warn/30 bg-warn-tint/40 px-3 py-2 text-[0.6875rem] leading-4 text-fg-2"
    >
      <span class="font-medium">Data ends at shared/operator/surfaces.ts.</span>
      <span>
        {{ data?.issues.length }} row(s) disagree with the surface registry, so those rows are listed as issues rather
        than as coverage claims.
      </span>
    </p>

    <div class="grid min-w-0 gap-3 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <IxPanel
        title="Contracts"
        :sub="summary ? coverageCountLabel(summary) : 'reading the registry'"
        flush
        class="min-w-0"
      >
        <template #icon>
          <Layers :size="14" :stroke-width="1.75" class="text-fg-3" aria-hidden="true" />
        </template>

        <CoverageTable :rows="data?.rows ?? []" :loading="pending" />

        <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-4 py-2.5">
          <IxSourceLabel :source="sources" />
          <p class="font-mono text-[0.6875rem] text-fg-3">
            {{ summary ? `${summary.total} rows` : "no rows" }}
          </p>
        </div>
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

        <IxPanel title="What this page read" sub="registries, not requests">
          <dl class="flex flex-col text-xs">
            <div class="flex items-baseline justify-between gap-3 border-b border-line-subtle py-2">
              <dt class="text-fg-3">Availability</dt>
              <dd class="font-mono text-[0.6875rem] text-fg-2">shared/operator/surfaces.ts</dd>
            </div>
            <div class="flex items-baseline justify-between gap-3 border-b border-line-subtle py-2">
              <dt class="text-fg-3">Contract ids</dt>
              <dd class="font-mono text-[0.6875rem] text-fg-2">rest-route-registry.json</dd>
            </div>
            <div class="flex items-baseline justify-between gap-3 border-b border-line-subtle py-2">
              <dt class="text-fg-3">Surface</dt>
              <dd class="text-fg-1">{{ surface.label }} · {{ surface.availability }}</dd>
            </div>
            <div class="flex items-baseline justify-between gap-3 py-2">
              <dt class="text-fg-3">Tenant data</dt>
              <dd class="text-fg-1">None read</dd>
            </div>
          </dl>
          <p class="mt-2 text-[0.6875rem] leading-4 text-fg-3">
            This page performs no operator request, so it has no request id, no 401/403 path, and no partial read. The
            only failure it can render is a registry that contradicts the surface it claims to describe.
          </p>
        </IxPanel>
      </div>
    </div>

    <p v-if="empty" class="text-xs text-fg-3">The registry resolved with no rows. No coverage is claimed.</p>
  </div>
</template>
