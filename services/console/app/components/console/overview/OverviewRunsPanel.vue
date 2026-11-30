<script setup lang="ts">
import { computed } from "vue"
import { ArrowUpRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import type { OverviewRunRow } from "@/lib/overview-view"

/**
 * "Recent runs" (board 11, bottom panel).
 *
 * Metadata only: trace, agent, status, duration, evidence state and when. Each
 * row links to the run page, where the served payload is read. A failed read
 * shows the failure and a retry — never rows from an earlier page or a fixture.
 */
const props = defineProps<{
  rows: OverviewRunRow[]
  loading: boolean
  failed: boolean
  authStatus: 401 | 403 | null
  truncated: boolean
  matched: number | null
  windowLabel: string
  /** True when the page-level verdict already carries the session refusal. */
  pageRefusal?: boolean
}>()

const emit = defineEmits<{ refresh: [] }>()

const sub = computed(() => {
  if (props.loading) return "reading run metadata"
  if (props.failed) return "not read"
  if (props.rows.length === 0) return "no rows"
  return props.matched === null
    ? `${formatGovernNumber(props.rows.length)} rows · no matched total`
    : `${formatGovernNumber(props.rows.length)} of ${formatGovernNumber(props.matched)} matched`
})

const EVIDENCE_TONE = {
  ok: "ok",
  warn: "warn",
  info: "info",
  memory: "memory",
  crit: "crit",
  neutral: "neutral",
} as const

function agentLabel(row: OverviewRunRow): string {
  if (row.agentName) return row.agentName
  if (!row.agentId) return "No agent recorded"
  return `${row.agentId.slice(0, 8)} · not in this agent page`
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

    <div v-else class="ix-scroll min-w-0 overflow-auto">
      <table class="recent-table w-full min-w-[46rem] table-fixed border-separate border-spacing-0">
        <caption class="sr-only">
          The newest runs this page read, metadata only. Agent names are joined from the agents read; a run whose agent
          is outside that page shows the agent id.
        </caption>
        <colgroup>
          <col class="w-[7rem]">
          <col>
          <col class="w-[5.5rem]">
          <col class="w-[6rem]">
          <col class="w-[6.5rem]">
          <col class="w-[3.5rem]">
        </colgroup>
        <thead>
          <tr>
            <th scope="col">Trace</th>
            <th scope="col">Agent</th>
            <th scope="col">Status</th>
            <th scope="col">Duration</th>
            <th scope="col">Evidence</th>
            <th scope="col">At</th>
          </tr>
        </thead>
        <tbody>
          <template v-if="loading && rows.length === 0">
            <tr v-for="index in 6" :key="`skeleton-${index}`" aria-hidden="true">
              <td><span class="block h-3 w-14 animate-pulse rounded bg-raised" /></td>
              <td><span class="block h-3 w-2/3 animate-pulse rounded bg-raised" /></td>
              <td><span class="block h-3 w-10 animate-pulse rounded bg-raised" /></td>
              <td><span class="block h-3 w-12 animate-pulse rounded bg-raised" /></td>
              <td><span class="block h-3 w-14 animate-pulse rounded bg-raised" /></td>
              <td><span class="block h-3 w-8 animate-pulse rounded bg-raised" /></td>
            </tr>
          </template>
          <template v-else>
            <tr v-for="row in rows" :key="row.id" :data-run-row="row.id">
              <td class="font-mono text-xs">
                <NuxtLink :to="`/explore/r/${encodeURIComponent(row.id)}?return=%2F`" class="ix-link" :title="row.id">
                  {{ row.shortId }}
                </NuxtLink>
              </td>
              <td class="min-w-0">
                <span class="block truncate" :title="row.agentId ?? row.agentName ?? undefined">{{ agentLabel(row) }}</span>
              </td>
              <td>
                <span class="flex items-center gap-1.5 text-xs" :class="row.status === 'error' ? 'text-crit' : 'text-fg-2'">
                  <IxDot :tone="row.status === 'error' ? 'crit' : 'ok'" />
                  {{ row.statusLabel }}
                </span>
              </td>
              <td class="font-mono text-xs tabular-nums">{{ row.durationLabel }}</td>
              <td>
                <IxBadge :tone="EVIDENCE_TONE[row.evidenceTone]">{{ row.completenessLabel }}</IxBadge>
              </td>
              <td class="font-mono text-xs text-fg-3" :title="formatGovernStamp(row.startedAt)">{{ row.atLabel }}</td>
            </tr>
            <tr v-if="rows.length === 0">
              <td colspan="6" class="recent-empty">
                <span class="block text-sm font-medium text-fg-1">No runs were returned</span>
                <span class="mt-1 block text-xs leading-5 text-fg-3">
                  {{ windowLabel }} An empty page is a valid answer: it means no run matched inside this organization,
                  not that the read failed.
                </span>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <p
      v-if="truncated && matched === null && rows.length > 0"
      class="border-t border-line-subtle px-4 py-2 text-[0.6875rem] leading-4 text-fg-3"
    >
      The list was truncated and reported no matched total, so these rows describe a page and not the organization.
    </p>
  </IxPanel>
</template>

<style scoped>
.recent-table {
  font-size: 0.84375rem;
}

.recent-table thead th {
  position: sticky;
  top: 0;
  z-index: 1;
  height: var(--ix-table-header-height);
  border-bottom: 1px solid var(--ix-line);
  padding: 0 0.75rem;
  background: var(--ix-surface);
  color: var(--ix-fg-3);
  font-size: 0.75rem;
  font-weight: 500;
  text-align: left;
  white-space: nowrap;
}

.recent-table tbody td {
  height: var(--ix-table-row-height);
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.75rem;
  vertical-align: middle;
  color: var(--ix-fg-2);
  white-space: nowrap;
}

.recent-table tbody td:nth-child(2) {
  white-space: normal;
}

.recent-table tbody tr:last-child td {
  border-bottom: 0;
}

.recent-table tbody tr[data-run-row]:hover {
  background: var(--ix-raised);
}

.recent-empty {
  height: auto;
  padding: 1.5rem 1rem;
  white-space: normal;
}
</style>
