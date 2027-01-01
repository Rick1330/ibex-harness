<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxSpark from "@/components/ix/IxSpark.vue"
import AgentActivityChart from "./AgentActivityChart.vue"
import AgentBarList from "./AgentBarList.vue"
import AgentLatencyChart from "./AgentLatencyChart.vue"
import { useOperatorMemories, useOperatorSessions } from "@/composables/useOperatorData"
import { proposedActivityForRecord, useProposedAgentActivity } from "@/lib/agent-content"
import { agentBehaviorKpis, useAgentDetail, useAgentDirectiveList } from "@/lib/agent-detail"
import { AGENT_EMPTY_SCOPE } from "@/lib/agent-view"
import { injectionModeLabel } from "@/lib/directive-summary"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import { MEMORY_CATEGORY_LABELS, MEMORY_CATEGORY_ORDER } from "@/lib/memory-list"
import { SESSION_STATUS_LABELS } from "@/lib/session-list"
import { buildSessionRows, type SessionRow } from "@/lib/session-view"
import type { MemoryCategory } from "~~/shared/operator/contracts"

/**
 * `/agents/:id` — the Behavior tab (board 26).
 *
 * Three live reads feed the panels a live contract can fill: the agent record
 * (shared with the shell), its five most recent sessions, and one page of its
 * memories for the category breakdown. The two charts and the three 24-hour
 * figures come from the proposed activity contract; the panel carries the chip
 * and states when the fixture describes another agent.
 *
 * A failed sessions or memories read is shown inside its panel with a retry: the
 * rest of the page is still legible, and the panel does not fall back to fixtures.
 */
const read = useAgentDetail()
const agent = computed(() => read.agent)
const activity = useProposedAgentActivity()
const directive = useAgentDirectiveList(() => agent.value?.id ?? "")

const sessionParams = computed(() => {
  const params = new URLSearchParams({ limit: "5" })
  params.set("agent_id", agent.value?.id ?? AGENT_EMPTY_SCOPE)
  return params
})
const memoryParams = computed(() => {
  const params = new URLSearchParams({ limit: "100" })
  params.set("agent_id", agent.value?.id ?? AGENT_EMPTY_SCOPE)
  return params
})
const sessionsState = useOperatorSessions(() => sessionParams.value)
const memoriesState = useOperatorMemories(() => memoryParams.value)

const nowMs = ref<number | null>(null)
let clock: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  nowMs.value = Date.now()
  clock = setInterval(() => {
    nowMs.value = Date.now()
  }, 30_000)
})
onBeforeUnmount(() => {
  if (clock) clearInterval(clock)
})

const proposedActivity = computed(() => proposedActivityForRecord(activity.data, agent.value?.slug ?? null))
const agentActivity = computed(() => {
  const slug = agent.value?.slug
  return slug && proposedActivity.value ? proposedActivity.value.agents[slug] ?? null : null
})
const activityUnavailableReason = computed(() => {
  const slug = agent.value?.slug
  if (!slug) return "agent not verified"
  const fixtureSlug = activity.data.agent_slug
  return fixtureSlug === slug ? "not in this contract" : `fixture covers ${fixtureSlug}, not this agent`
})
const kpis = computed(() =>
  agent.value ? agentBehaviorKpis({ agent: agent.value, activity: agentActivity.value, nowMs: nowMs.value }) : [],
)

/** Recent sessions need no proposed conversation: the board's five columns are live fields. */
const recentSessions = computed<SessionRow[]>(() => {
  if (!agent.value) return []
  const page = sessionsState.data.value?.data ?? []
  return buildSessionRows(page, [agent.value], new Map(), "metadata_only", {}, false).rows
})
const sessionsLoading = computed(
  () => sessionsState.status.value === "pending" && !sessionsState.data.value && !sessionsState.error.value,
)

/** Board 26's five recent-session columns, in the board's order. */
const sessionColumns: IxTableColumn<never>[] = [
  { key: "session", header: "Session", value: (row) => (row as SessionRow).shortId },
  { key: "external", header: "External id", value: (row) => (row as SessionRow).externalId ?? "—" },
  { key: "status", header: "Status", value: (row) => SESSION_STATUS_LABELS[(row as SessionRow).status] },
  { key: "turns", header: "Turns", align: "right", value: (row) => (row as SessionRow).turnsLabel },
  { key: "latency", header: "Latency", align: "right", value: (row) => (row as SessionRow).latencyLabel },
]

function sessionKey(row: never): string {
  return (row as SessionRow).id
}

const memoryRows = computed(() => memoriesState.data.value?.data ?? [])
const memoriesLoading = computed(
  () => memoriesState.status.value === "pending" && !memoriesState.data.value && !memoriesState.error.value,
)
const memoriesFailed = computed(() => Boolean(memoriesState.error.value))

const categoryItems = computed(() => {
  const counts = new Map<MemoryCategory, number>()
  for (const memory of memoryRows.value) counts.set(memory.category, (counts.get(memory.category) ?? 0) + 1)
  return MEMORY_CATEGORY_ORDER.filter((category) => (counts.get(category) ?? 0) > 0).map((category) => ({
    label: MEMORY_CATEGORY_LABELS[category],
    value: counts.get(category) ?? 0,
    tone: `var(--ix-cat-${category})`,
  }))
})
const quarantined = computed(() => memoryRows.value.filter((memory) => memory.status === "quarantined").length)

const directiveFailed = computed(() => directive.failed)
const directiveItems = computed(() => {
  const summary = directive.summary
  if (!summary) return []
  return [
    { label: "Live pointer", value: summary.active_version_num === null ? "none" : `v${summary.active_version_num}`, mono: true },
    { label: "Injection", value: injectionModeLabel(summary.injection_mode), mono: false },
    { label: "Versions", value: formatGovernNumber(summary.version_count), mono: true },
    { label: "Updated", value: formatGovernStamp(summary.last_version_at), mono: true },
  ]
})

const configurationItems = computed(() => {
  const value = agent.value
  if (!value) return []
  return [
    { label: "Provider", value: value.default_provider ?? "Not set", mono: false },
    { label: "Model", value: value.default_model ?? "Not set", mono: true },
    { label: "Created", value: formatGovernStamp(value.created_at), mono: true },
    { label: "Updated", value: formatGovernStamp(value.updated_at), mono: true },
  ]
})

function refresh(): void {
  void Promise.all([sessionsState.refresh(), memoriesState.refresh()]).catch(() => undefined)
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <section class="flex min-w-0 flex-col gap-2" aria-label="Agent activity figures">
      <IxKpiRow label="Agent activity">
        <IxKpi
          v-for="kpi in kpis"
          :key="kpi.id"
          :label="kpi.label"
          :value="kpi.value"
          :delta="kpi.delta"
          :delta-tone="kpi.deltaTone"
          :helper="kpi.helper"
        >
          <template v-if="kpi.spark" #spark>
            <IxSpark
              :values="kpi.spark"
              :label="kpi.sparkLabel ?? kpi.label"
              :tone="kpi.id === 'error_rate' ? 'crit' : kpi.id === 'sessions' ? 'accent' : 'neutral'"
              :width="84"
              :height="22"
            />
          </template>
        </IxKpi>
      </IxKpiRow>
    </section>

    <div class="grid min-w-0 items-start gap-4 xl:grid-cols-[1.3fr_1fr]">
      <IxPanel title="Sessions and errors" sub="by 15 min · markers are directive and config changes">
        <template #actions>
          <IxProposedChip v-if="proposedActivity" subject="activity series" />
        </template>
        <div v-if="proposedActivity" class="flex flex-col gap-3">
          <ul class="flex flex-wrap items-center gap-4 text-xs text-fg-2" aria-label="Chart legend">
            <li class="flex items-center gap-1.5">
              <span class="block size-2 rounded-sm bg-viz-1/60" aria-hidden="true" />
              ok
            </li>
            <li class="flex items-center gap-1.5">
              <span class="block size-2 rounded-sm bg-crit/70" aria-hidden="true" />
              error
            </li>
            <li v-for="note in proposedActivity.annotations" :key="note.at" class="flex items-center gap-1.5">
              <span class="block h-3 w-px border-l border-dashed border-line-strong" aria-hidden="true" />
              {{ note.label }}
            </li>
          </ul>
          <AgentActivityChart
            :sessions="proposedActivity.sessions"
            :errors="proposedActivity.errors"
            :from="proposedActivity.from"
            :bucket-minutes="proposedActivity.bucket_minutes"
            :annotations="proposedActivity.annotations"
            label="Sessions and errors"
          />
        </div>
        <IxNotExposed v-else label="Sessions and errors" :reason="activityUnavailableReason" source="agent.activity.v1" />
      </IxPanel>

      <IxPanel title="Latency by directive version" sub="p95">
        <template #actions>
          <IxProposedChip v-if="proposedActivity" subject="latency series" />
        </template>
        <AgentLatencyChart
          v-if="proposedActivity"
          :series="proposedActivity.latency_by_version"
          :from="proposedActivity.from"
          :bucket-minutes="proposedActivity.bucket_minutes"
          :budget-ms="proposedActivity.latency_budget_ms"
          label="p95 latency by directive version"
        />
        <IxNotExposed v-else label="p95 latency by directive version" :reason="activityUnavailableReason" source="agent.activity.v1" />
      </IxPanel>
    </div>

    <div class="grid min-w-0 items-start gap-4 xl:grid-cols-[1.3fr_1fr]">
      <IxPanel title="Recent sessions" :sub="`filtered Sessions · ${formatGovernNumber(agent?.total_sessions ?? 0)}`" flush>
        <template #actions>
          <NuxtLink
            v-if="agent"
            :to="`/agents/${encodeURIComponent(agent.id)}/sessions`"
            class="ix-button-secondary inline-flex h-7 items-center px-2 text-xs"
          >
            Open in Sessions
          </NuxtLink>
        </template>

        <div v-if="sessionsLoading" class="flex flex-col gap-2 p-4" aria-hidden="true">
          <div v-for="index in 5" :key="index" class="h-7 motion-safe:animate-pulse rounded bg-raised" />
        </div>
        <div v-else-if="sessionsState.error.value" class="flex flex-col gap-2 p-4">
          <p class="text-xs text-fg-2">Sessions unavailable.</p>
          <button type="button" class="ix-button-secondary h-7 self-start px-2 text-xs" @click="refresh">Retry</button>
        </div>
        <p v-else-if="recentSessions.length === 0" class="p-4 text-xs text-fg-3">No session recorded.</p>
        <IxDataTable
          v-else
          :columns="sessionColumns"
          :rows="recentSessions"
          label="Recent sessions"
          :row-key="sessionKey"
        >
          <template #cell-session="{ row }">
            <NuxtLink
              :to="`/sessions/${encodeURIComponent((row as SessionRow).id)}`"
              class="font-mono text-xs text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >{{ (row as SessionRow).shortId }}</NuxtLink>
          </template>
          <template #cell-external="{ row }">
            <span class="font-mono text-[0.6875rem] text-fg-3">{{ (row as SessionRow).externalId ?? "—" }}</span>
          </template>
          <template #cell-status="{ row }">
            <span class="text-xs text-fg-2">{{ SESSION_STATUS_LABELS[(row as SessionRow).status] }}</span>
          </template>
          <template #cell-turns="{ row }">
            <span class="font-mono text-xs tabular-nums">{{ (row as SessionRow).turnsLabel }}</span>
          </template>
          <template #cell-latency="{ row }">
            <span class="font-mono text-xs whitespace-nowrap tabular-nums">{{ (row as SessionRow).latencyLabel }}</span>
          </template>
        </IxDataTable>
        <p class="border-t border-line-subtle px-3 py-2">
          <IxSourceLabel source="operator.sessions.read.v1" />
        </p>
      </IxPanel>

      <div class="flex min-w-0 flex-col gap-4">
        <IxPanel
          title="Memories by category"
          :sub="memoriesFailed ? 'read unavailable' : `${formatGovernNumber(memoryRows.length)} in the filtered index`"
        >
          <template #actions>
            <NuxtLink
              v-if="agent"
              :to="`/agents/${encodeURIComponent(agent.id)}/memories`"
              class="text-xs text-fg-3 underline underline-offset-2 hover:text-fg-1"
            >
              Open Memories
            </NuxtLink>
          </template>
          <div v-if="memoriesLoading" class="flex flex-col gap-2" aria-hidden="true">
            <div v-for="index in 5" :key="index" class="h-5 motion-safe:animate-pulse rounded bg-raised" />
          </div>
          <p v-else-if="memoriesFailed" class="text-xs text-fg-2">Memories unavailable.</p>
          <template v-else>
            <AgentBarList :items="categoryItems" label="Memories by category" empty-label="No memory recorded" />
            <p v-if="quarantined > 0" class="mt-2 flex items-center gap-1.5 text-xs text-warn">
              <span class="block size-2 rounded-full bg-warn" aria-hidden="true" />
              {{ quarantined }} quarantined
            </p>
          </template>
          <p class="mt-2 border-t border-line-subtle pt-2">
            <IxSourceLabel source="operator.memories.read.v1 · this page" />
          </p>
        </IxPanel>

        <IxPanel title="Directive" sub="live pointer">
          <div v-if="directive.loading" class="flex flex-col gap-2" aria-hidden="true">
            <div v-for="index in 4" :key="index" class="h-5 motion-safe:animate-pulse rounded bg-raised" />
          </div>
          <p v-else-if="directiveFailed" class="text-xs text-fg-2">Directive unavailable.</p>
          <p v-else-if="!directive.summary" class="text-xs text-fg-3">No directive published.</p>
          <template v-else>
            <dl class="flex flex-col">
              <div v-for="item in directiveItems" :key="item.label" class="flex h-8 items-center justify-between gap-4 border-b border-line-subtle last:border-b-0">
                <dt class="text-[0.84375rem] text-fg-3">{{ item.label }}</dt>
                <dd class="text-[0.84375rem] text-fg-1" :class="{ 'font-mono tabular-nums': item.mono }">{{ item.value }}</dd>
              </div>
            </dl>
            <div class="pt-2">
              <IxNotExposed
                :label="`Sessions on v${directive.summary.active_version_num ?? '—'}, 7 d`"
                reason="per-version usage is only in the directive detail read"
                source="operator.directives.read.v1"
              />
            </div>
          </template>
          <p class="mt-2 border-t border-line-subtle pt-2">
            <IxSourceLabel source="operator.directives.read.v1" />
          </p>
        </IxPanel>

        <IxPanel title="Configuration" sub="read-only projection">
          <dl class="flex flex-col">
            <div v-for="item in configurationItems" :key="item.label" class="flex h-8 items-center justify-between gap-4 border-b border-line-subtle last:border-b-0">
              <dt class="text-[0.84375rem] text-fg-3">{{ item.label }}</dt>
              <dd class="text-[0.84375rem] text-fg-1" :class="{ 'font-mono tabular-nums': item.mono }">{{ item.value }}</dd>
            </div>
          </dl>
          <p class="mt-2 border-t border-line-subtle pt-2">
            <IxSourceLabel source="operator.agents.read.v1" />
          </p>
        </IxPanel>
      </div>
    </div>
  </div>
</template>
