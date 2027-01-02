<script setup lang="ts">
import { computed } from "vue"
import { ArrowUpRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import type { OverviewRunRow } from "@/lib/overview-view"

/**
 * "Recent runs" (board 11, bottom panel).
 *
 * Metadata only: trace, agent, status, duration, evidence state and when. Each
 * row links to the run page, where the served payload is read. A failed read
 * shows the failure and a retry — never rows from an earlier page or a fixture.
 * Rows come from `IxDataTable`: the desktop table at ≥1280, the standard card
 * list below, with one focusable scroll region owned by the primitive.
 */
const props = defineProps<{
  rows: OverviewRunRow[]
  loading: boolean
  failed: boolean
  authStatus: 401 | 403 | null
  windowLabel: string
  /** True when the page-level verdict already carries the session refusal. */
  pageRefusal?: boolean
}>()

const emit = defineEmits<{ refresh: [] }>()

/* The board's own subtitle for this panel: it states what the rows are, not a count of them. */
const sub = "metadata only"

const EVIDENCE_TONE = {
  ok: "ok",
  warn: "warn",
  info: "info",
  memory: "memory",
  crit: "crit",
  neutral: "neutral",
} as const

const columns: IxTableColumn<never>[] = [
  { key: "trace", header: "Trace", width: "7rem" },
  { key: "agent", header: "Agent" },
  { key: "status", header: "Status", width: "5.5rem" },
  { key: "duration", header: "Duration", width: "7.5rem" },
  { key: "evidence", header: "Evidence", width: "7rem" },
  { key: "at", header: "At", width: "8rem" },
]

const skeleton = computed(() => props.loading && props.rows.length === 0)
const skeletonRows = Array.from({ length: 6 }, (_, index) => ({ id: `skeleton-${index}` }))
const tableRows = computed<unknown[]>(() => (skeleton.value ? skeletonRows : props.rows))

function recentRunKey(row: never): string {
  return (row as { id: string }).id
}

function agentLabel(row: OverviewRunRow): string {
  if (row.agentName) return row.agentName
  return row.agentId ? row.agentId.slice(0, 8) : "—"
}
</script>

<template>
  <IxPanel title="Recent runs" :sub="sub" flush aria-label="Recent runs">
    <template #actions>
      <NuxtLink to="/explore" class="ix-button-secondary inline-flex h-7 items-center gap-1 px-2 text-xs">
        Open in Explore
        <ArrowUpRight :size="12" :stroke-width="1.9" aria-hidden="true" />
      </NuxtLink>
    </template>

    <!--
      A 401 is a missing session: sign-in is the remedy. A 403 is a missing grant
      on a signed-in session: the same link would promise something a new session
      cannot deliver, so it is not rendered.
    -->
    <div v-if="failed && !loading" class="p-2">
      <GovernEmptyState
        v-if="pageRefusal"
        title="Run metadata was not read"
        reason="The session refusal above covers this read. One remedy is offered per refusal, so this panel does not repeat it."
      />
      <GovernEmptyState
        v-else-if="authStatus === 401"
        title="Run metadata needs a signed-in session"
        reason="This session is not signed in, so the operator API refused the trace read. The page shows no rows rather than a sample."
        next-step="The organization snapshot and platform health were read with this session and are unaffected."
        sign-in
      />
      <GovernEmptyState
        v-else-if="authStatus === 403"
        title="Run metadata needs the metadata read permission"
        reason="This session was not granted the operator trace read, so the page shows nothing rather than a sample."
        next-step="The organization snapshot and platform health use their own permissions and are unaffected. Signing in again does not add this permission — it is granted with the role issued at sign-in."
      />
      <GovernEmptyState
        v-else
        title="Run metadata could not be read"
        reason="The trace list errored for this organization. No earlier page is reused and no rows are invented."
        :next-step="windowLabel"
        action-label="Retry this read"
        @action="emit('refresh')"
      />
    </div>

    <IxDataTable
      v-else
      :columns="columns"
      :rows="tableRows"
      label="Recent runs"
      :row-key="recentRunKey"
      :decorative-rows="skeleton"
      title-key="trace"
      min-width="46rem"
      empty-label="No runs were returned"
    >
      <template #cell-trace="{ row }">
        <span v-if="skeleton" class="block h-3 w-14 animate-pulse rounded bg-raised" aria-hidden="true" />
        <NuxtLink
          v-else
          :to="`/explore/r/${encodeURIComponent((row as OverviewRunRow).id)}?return=%2F`"
          class="ix-link font-mono text-xs"
          :title="(row as OverviewRunRow).id"
        >
          {{ (row as OverviewRunRow).shortId }}
        </NuxtLink>
      </template>

      <template #cell-agent="{ row }">
        <span v-if="skeleton" class="block h-3 w-2/3 animate-pulse rounded bg-raised" aria-hidden="true" />
        <span
          v-else
          class="block truncate"
          :title="(row as OverviewRunRow).agentId ?? (row as OverviewRunRow).agentName ?? undefined"
        >{{ agentLabel(row as OverviewRunRow) }}</span>
      </template>

      <template #cell-status="{ row }">
        <span v-if="skeleton" class="block h-3 w-10 animate-pulse rounded bg-raised" aria-hidden="true" />
        <span
          v-else
          class="flex items-center gap-1.5 text-xs"
          :class="(row as OverviewRunRow).status === 'error' ? 'text-crit' : 'text-fg-2'"
        >
          <IxDot :tone="(row as OverviewRunRow).status === 'error' ? 'crit' : 'ok'" />
          {{ (row as OverviewRunRow).statusLabel }}
        </span>
      </template>

      <template #cell-duration="{ row }">
        <span v-if="skeleton" class="block h-3 w-12 animate-pulse rounded bg-raised" aria-hidden="true" />
        <span v-else class="font-mono text-xs tabular-nums">{{ (row as OverviewRunRow).durationLabel }}</span>
      </template>

      <template #cell-evidence="{ row }">
        <span v-if="skeleton" class="block h-3 w-14 animate-pulse rounded bg-raised" aria-hidden="true" />
        <IxBadge v-else :tone="EVIDENCE_TONE[(row as OverviewRunRow).evidenceTone]">
          {{ (row as OverviewRunRow).completenessLabel }}
        </IxBadge>
      </template>

      <template #cell-at="{ row }">
        <span v-if="skeleton" class="block h-3 w-8 animate-pulse rounded bg-raised" aria-hidden="true" />
        <span
          v-else
          class="font-mono text-xs text-fg-3"
          :title="formatGovernStamp((row as OverviewRunRow).startedAt)"
        >{{ (row as OverviewRunRow).atLabel }}</span>
      </template>
    </IxDataTable>
  </IxPanel>
</template>
