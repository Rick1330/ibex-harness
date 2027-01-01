<script setup lang="ts">
import { computed, ref } from "vue"
import { ArrowUpRight, Clock } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import { useProposedConversation } from "@/lib/session-content"
import {
  LANE_MISSING_FIELDS,
  laneRows,
  memoryActivity,
  proposedMismatch,
  relatedDirectiveHref,
  sessionCapture,
  turnColumns,
  turnTraceHref,
  useProposedSessionMemory,
  useSessionDetail,
} from "@/lib/session-detail"
import {
  formatSessionLatency,
  sessionEndLabel,
  sessionExtraction,
  shortId,
} from "@/lib/session-list"
import { formatGovernClockSeconds, formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import type { OperatorSessionTurn } from "~~/shared/operator/contracts"

/**
 * The Timeline tab (board 16).
 *
 * The KPI strip, the Turn requests table and the two side panels are read from
 * `operator.sessions.read.v1` and nothing else: turns, tokens in and out, the
 * summed turn latency, the capture ratio, the fence and the extraction pointer
 * are all fields of that contract.
 *
 * The `Turns as lanes` matrix is the proposed conversation contract's own turns,
 * because per-turn recall, packing and memory writes have no served field. The
 * three lane values no proposed contract carries are named under the matrix
 * instead of being estimated.
 */
const read = useSessionDetail()
const conversation = useProposedConversation()
const memory = useProposedSessionMemory()

const session = computed(() => read.session)
const columns = computed(() => turnColumns(conversation.data))
const lanes = computed(() => laneRows(conversation.data, { content: memory.content, events: memory.events }))
const capture = computed(() => (session.value ? sessionCapture(session.value) : null))
const extraction = computed(() =>
  session.value ? sessionExtraction(session.value.last_extracted_turn, session.value.turn_count) : null,
)
const activity = computed(() =>
  memoryActivity(
    conversation.data,
    { content: memory.content, events: memory.events },
    memory.retrievals,
    conversation.data.session_id,
  ),
)
const mismatch = computed(() => (session.value ? proposedMismatch(conversation.data, session.value.id) : null))

const gridStyle = computed(() => ({
  gridTemplateColumns: `9.375rem repeat(${Math.max(columns.value.length, 1)}, minmax(9rem, 1fr))`,
}))

/** The selected turn column; falls back to the first column when unset. */
const selectedTurnId = ref<string | null>(null)
const selectedColumn = computed(() => {
  const list = columns.value
  if (list.length === 0) return null
  return list.find((column) => column.id === selectedTurnId.value) ?? list[0] ?? null
})

function isSelectedColumn(id: string | undefined): boolean {
  return id !== undefined && selectedColumn.value?.id === id
}

function selectTurn(id: string): void {
  selectedTurnId.value = id
}

const turns = computed<OperatorSessionTurn[]>(() => session.value?.turns ?? [])

const traceHref = (turn: OperatorSessionTurn): string | null =>
  turn.trace && session.value
    ? turnTraceHref(session.value.id, read.returnTo, turn.trace.trace_id)
    : null

const requestColumns = [
  { key: "turn", header: "Turn", width: "4.5rem" },
  { key: "request", header: "Request" },
  { key: "tokens", header: "Tokens in / out", align: "right" as const },
  { key: "latency", header: "Latency", align: "right" as const },
  { key: "evidence", header: "Evidence" },
  { key: "at", header: "At" },
]

const rowKey = (row: never): string => (row as OperatorSessionTurn).id

function openTurn(row: unknown): void {
  const href = traceHref(row as OperatorSessionTurn)
  if (href) void navigateTo(href)
}

function traceCountLabel(count: number): string {
  return `${formatGovernNumber(count)} ${count === 1 ? "trace" : "traces"}`
}

const related = computed(() => {
  const current = session.value
  if (!current) return []
  const rows = [
    {
      key: "runs",
      label: "runs",
      value: traceCountLabel(turns.value.filter((turn) => turn.trace).length),
      action: "Explore",
      to: "/explore",
    },
    {
      key: "memories",
      label: "memories touched",
      value: `${formatGovernNumber(activity.value.distinct)} distinct · proposed`,
      action: "Memories",
      to: `/sessions/${encodeURIComponent(current.id)}/memories`,
    },
    {
      key: "agent",
      label: "agent",
      value: read.agentName ?? shortId(current.agent_id),
      action: "Agent",
      to: `/agents/${encodeURIComponent(current.agent_id)}`,
    },
    {
      key: "directive",
      label: "directive",
      value: current.directive_version_id ? shortId(current.directive_version_id) : "Not pinned",
      action: "Directives",
      // The pinned id is a version id; the owning directive id is not served, so
      // this links to the agent's Directive tab. See `relatedDirectiveHref`.
      to: relatedDirectiveHref(current),
    },
    {
      key: "evidence",
      label: "evidence",
      value: `fence ${formatGovernNumber(current.evidence_fence_version)} · ${capture.value?.label ?? "—"}`,
      action: "Evidence",
      to: `/sessions/${encodeURIComponent(current.id)}/evidence`,
    },
  ]
  return rows
})

const identityItems = computed(() => {
  const current = session.value
  if (!current) return []
  return [
    { label: "Agent id", value: current.agent_id, mono: true },
    { label: "Created", value: formatGovernStamp(current.created_at), mono: true },
    { label: sessionEndLabel(current.status), value: formatGovernStamp(current.completed_at), mono: true },
    { label: "Updated", value: formatGovernStamp(current.updated_at), mono: true },
    {
      label: "Last extracted turn",
      value: extraction.value?.index === null ? "Not recorded" : `${extraction.value?.index ?? 0} · zero-based`,
      mono: true,
    },
  ]
})

const kpis = computed(() => {
  const current = session.value
  const summary = capture.value
  if (!current || !summary) return []
  return [
    {
      label: "Turns",
      value: formatGovernNumber(current.turn_count),
      helper: extraction.value?.index === null ? "no turn recorded" : `extracted to turn ${extraction.value?.index}`,
    },
    { label: "Tokens in", value: formatGovernNumber(current.total_input_tokens), helper: undefined },
    { label: "Tokens out", value: formatGovernNumber(current.total_output_tokens), helper: undefined },
    {
      label: "Total turn latency",
      value: formatSessionLatency(current.total_latency_ms),
      helper: "summed over the turn rows",
    },
    { label: "Capture", value: summary.label, helper: summary.helper },
    {
      label: "Directive",
      value: current.directive_version_id ? shortId(current.directive_version_id) : "Not pinned",
      helper: "injection mode not exposed",
    },
  ]
})

const laneTone: Record<string, string> = {
  memory: "text-span-retrieval",
  factual: "text-cat-factual",
  llm: "text-span-llm",
  tool: "text-span-tool",
  info: "text-memory",
  ok: "text-ok",
  neutral: "text-fg-3",
}

const laneBorder: Record<string, string> = {
  memory: "border-l-span-retrieval",
  factual: "border-l-cat-factual",
  llm: "border-l-span-llm",
  tool: "border-l-span-tool",
  info: "border-l-memory",
  ok: "border-l-ok",
  neutral: "border-l-line-strong",
}
</script>

<template>
  <div role="tabpanel" aria-label="Timeline" class="flex min-w-0 flex-col gap-4">
    <IxKpiRow label="Session timeline figures" wrap>
      <IxKpi v-for="kpi in kpis" :key="kpi.label" :label="kpi.label" :value="kpi.value" :helper="kpi.helper" />
    </IxKpiRow>

    <IxPanel title="Turns as lanes" sub="proposed conversation contract">
      <template #actions>
        <IxChip :icon="Clock">time-proportional latency bar</IxChip>
        <IxProposedChip subject="per-turn activity" />
      </template>

      <p class="mb-3 text-sm leading-5 text-fg-2">Select a turn to inspect its context and response.</p>

      <p v-if="mismatch" class="mb-3 text-[0.6875rem] leading-4 text-fg-3" role="note">
        Proposed fixture does not match this session.
      </p>

      <p
        v-if="columns.length === 0"
        class="rounded-lg border border-dashed border-line-strong px-3 py-6 text-center text-sm text-fg-3"
      >
        No turn for this session
      </p>

      <div
        v-else
        class="ix-scroll min-w-0 overflow-x-auto"
        tabindex="0"
        role="region"
        aria-label="Turns as lanes, scrollable"
      >
        <div class="flex min-w-max flex-col">
        <div class="grid items-end gap-x-2 border-b border-line-subtle pb-2" :style="gridStyle">
          <div />
          <button
            v-for="column in columns"
            :key="column.id"
            type="button"
            class="flex min-w-0 flex-col gap-1.5 rounded-md border border-transparent px-2 py-1.5 text-left transition-colors hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent data-[selected=true]:border-line-strong data-[selected=true]:bg-raised data-[selected=true]:shadow-[inset_3px_0_0_var(--ix-oxide)]"
            :aria-pressed="isSelectedColumn(column.id)"
            :data-selected="isSelectedColumn(column.id) ? 'true' : undefined"
            :data-turn="column.id"
            @click="selectTurn(column.id)"
          >
            <span class="flex min-w-0 flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
              <span class="font-mono text-[0.9375rem] text-fg-1">Turn {{ column.number }}</span>
              <span class="font-mono text-[0.71875rem] text-fg-3">{{ formatGovernClockSeconds(column.at) }}</span>
            </span>
            <span
              class="block h-1.5 rounded-full bg-fg-3"
              :style="{ width: `${column.percent}%` }"
              :title="`${column.latencyLabel} of the slowest turn`"
              aria-hidden="true"
            />
            <span class="sr-only">{{ column.latencyLabel }} of the slowest turn in this session</span>
          </button>
        </div>

        <div
          v-for="lane in lanes"
          :key="lane.id"
          class="grid items-stretch gap-x-2 border-b border-line-subtle py-2 last:border-b-0"
          :style="gridStyle"
        >
          <div class="flex items-center gap-2 px-1 text-[0.8125rem] text-fg-2">
            <span aria-hidden="true" class="inline-block size-2 rounded-full" :class="laneTone[lane.tone] ?? laneTone.neutral" />
            {{ lane.label }}
          </div>
          <div v-for="(cell, index) in lane.cells" :key="`${lane.id}-${index}`" class="px-2">
            <div
              class="rounded-md border-l-2 py-1 pr-2 pl-2.5 transition-colors data-[selected=true]:bg-raised data-[selected=true]:shadow-[inset_3px_0_0_var(--ix-oxide)] data-[selected=true]:ring-1 data-[selected=true]:ring-line-strong"
              :class="cell.missing ? 'border-l-line-strong' : `${laneBorder[lane.tone] ?? laneBorder.neutral} bg-raised`"
              :data-selected="isSelectedColumn(columns[index]?.id) ? 'true' : undefined"
              :data-turn="columns[index]?.id"
            >
              <div
                class="font-mono text-[0.8125rem]"
                :class="
                  cell.missing
                    ? isSelectedColumn(columns[index]?.id)
                      ? 'text-fg-2'
                      : 'text-fg-3'
                    : 'text-fg-1'
                "
              >
                {{ cell.primary }}
              </div>
              <div class="text-xs text-fg-3">{{ cell.secondary ?? (cell.missing ? "not exposed" : "") }}</div>
            </div>
          </div>
        </div>
        </div>
      </div>

      <div class="mt-3 flex flex-col gap-1.5 border-t border-line-subtle pt-3">
        <div class="grid gap-1.5 sm:grid-cols-2">
          <IxNotExposed
            v-for="field in LANE_MISSING_FIELDS"
            :key="field.label"
            :label="field.label"
            reason="no field in the proposed contract"
            :source="field.source"
          />
        </div>
        <IxSourceLabel source="v2-contracts/conversation + v2-contracts/memory" />
      </div>
    </IxPanel>

    <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <IxPanel title="Turn requests" sub="each row opens its run" flush class="min-w-0">
        <IxDataTable
          :columns="requestColumns"
          :rows="turns"
          label="Turn requests"
          :row-key="rowKey"
          selectable
          @open="openTurn"
        >
          <template #cell-turn="{ row }">
            <span class="font-mono text-fg-1">{{ (row as OperatorSessionTurn).turn_index + 1 }}</span>
          </template>
          <template #cell-request="{ row }">
            <span class="font-mono text-[0.71875rem] text-fg-2">{{ (row as OperatorSessionTurn).request_id }}</span>
          </template>
          <template #cell-tokens="{ row }">
            <span class="font-mono text-fg-1">
              {{ formatGovernNumber((row as OperatorSessionTurn).input_tokens) }} /
              {{ formatGovernNumber((row as OperatorSessionTurn).output_tokens) }}
            </span>
          </template>
          <template #cell-latency="{ row }">
            <span class="font-mono text-fg-1">{{ formatSessionLatency((row as OperatorSessionTurn).latency_ms) }}</span>
          </template>
          <template #cell-evidence="{ row }">
            <span class="flex items-center gap-1.5">
              <IxBadge
                :tone="
                  (row as OperatorSessionTurn).trace?.completeness === 'complete' &&
                  (row as OperatorSessionTurn).trace?.status === 'ok'
                    ? 'ok'
                    : (row as OperatorSessionTurn).trace
                      ? 'warn'
                      : 'neutral'
                "
              >
                {{ (row as OperatorSessionTurn).trace?.completeness ?? "not recorded" }}
              </IxBadge>
              <NuxtLink
                v-if="traceHref(row as OperatorSessionTurn)"
                :to="traceHref(row as OperatorSessionTurn) ?? '/explore'"
                class="inline-flex items-center gap-1 rounded-sm font-mono text-[0.6875rem] text-fg-2 underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              >
                run
                <ArrowUpRight :size="11" :stroke-width="2" aria-hidden="true" />
              </NuxtLink>
            </span>
          </template>
          <template #cell-at="{ row }">
            <span class="font-mono text-[0.71875rem] text-fg-3">
              {{ formatGovernClockSeconds((row as OperatorSessionTurn).created_at) }} UTC
            </span>
          </template>
          <template #empty>
            <span class="text-sm text-fg-3">No turn checkpoint is recorded for this session.</span>
          </template>
        </IxDataTable>
      </IxPanel>

      <div class="flex min-w-0 flex-col gap-4">
        <IxPanel title="Related" sub="filtered links, not copies" flush>
          <ul class="flex flex-col">
            <li v-for="row in related" :key="row.key">
              <NuxtLink
                :to="row.to"
                class="flex h-9 items-center gap-3 border-b border-line-subtle px-4 text-[0.8125rem] last:border-b-0 hover:bg-raised focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
              >
                <span class="w-32 shrink-0 text-fg-3">{{ row.label }}</span>
                <span class="min-w-0 flex-1 truncate font-mono text-xs text-fg-1">{{ row.value }}</span>
                <span class="inline-flex items-center gap-1 text-xs text-fg-2">
                  {{ row.action }}
                  <ArrowUpRight :size="12" :stroke-width="2" aria-hidden="true" />
                </span>
              </NuxtLink>
            </li>
          </ul>
        </IxPanel>

        <IxPanel title="Identity and provenance">
          <IxKv :items="identityItems" label="Session identity" />
        </IxPanel>
      </div>
    </div>
  </div>
</template>
