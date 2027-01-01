<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import SessionNotExposedChip from "@/components/console/session/list/SessionNotExposedChip.vue"
import AgentBarList from "./AgentBarList.vue"
import { useProposedAgentActivity, useProposedAgentDirective, proposedActivityForRecord, proposedDirectiveForRecord } from "@/lib/agent-content"
import {
  DIRECTIVE_STATE_LABELS,
  outcomeCompare,
  useAgentDirectiveDetail,
  directiveUsageBars,
  directiveVersionRows,
  type AgentDirectiveVersionRow,
} from "@/lib/agent-detail"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import type { OperatorAgent } from "~~/shared/operator/contracts"

/**
 * One directive's live history, plus the proposed text and outcome compare
 * (board 29).
 *
 * Mounted only after the summary resolved, so `useAgentDirectiveDetail` is never
 * called with an empty id. The versions table and the per-version bars are live
 * (`operator.directives.read.v1`, a seven-day usage window); the instruction text,
 * the diff and the outcome deltas are the proposed contracts and carry their chip.
 *
 * Both proposed contracts name one agent. When that is not the agent on screen the
 * text, the diff and the deltas are withheld rather than shown as this agent's, and
 * each panel carries the dashed not-exposed row.
 *
 * Two board columns cannot be filled by any served field — a change note and a
 * per-version p95 — and render the dashed marker rather than a guess.
 */
const props = defineProps<{ directiveId: string; agent: OperatorAgent }>()

const read = useAgentDirectiveDetail(() => props.directiveId)
const proposedDirective = useProposedAgentDirective()
const activity = useProposedAgentActivity()

const detail = computed(() => read.detail)
const versions = computed(() => (detail.value ? directiveVersionRows(detail.value) : []))
const usage = computed(() => (detail.value ? directiveUsageBars(detail.value) : []))

/** Board 29's six version columns, in the board's order. */
const versionColumns: IxTableColumn<never>[] = [
  { key: "version", header: "Version", width: "5rem", value: (row) => (row as AgentDirectiveVersionRow).versionLabel },
  { key: "state", header: "State", width: "6rem" },
  { key: "published", header: "Published", width: "10rem", value: (row) => (row as AgentDirectiveVersionRow).publishedLabel },
  { key: "note", header: "Change note" },
  {
    key: "sessions",
    header: "Sessions",
    width: "6rem",
    align: "right",
    value: (row) => {
      const sessions = (row as AgentDirectiveVersionRow).sessions
      return sessions === null ? "—" : formatGovernNumber(sessions)
    },
  },
  { key: "p95", header: "p95", width: "5rem", align: "right" },
]

function versionKey(row: never): string {
  return (row as AgentDirectiveVersionRow).key
}
const usageWindow = computed(() => detail.value?.usage_range ?? "7d")
const usageStart = computed(() => (detail.value ? formatGovernStamp(detail.value.usage_window_start) : ""))

const directiveText = computed(() => proposedDirectiveForRecord(proposedDirective.data, props.agent.slug))
const proposedActivity = computed(() => proposedActivityForRecord(activity.data, props.agent.slug))

const textTitle = computed(() =>
  directiveText.value
    ? `Text of ${directiveText.value.version}, changes from ${directiveText.value.previous_version}`
    : "Directive text",
)
const compare = computed(() => (proposedActivity.value ? outcomeCompare(proposedActivity.value) : null))

function stateTone(state: "live" | "previous" | "retired"): "ok" | "neutral" {
  return state === "live" ? "ok" : "neutral"
}

function lineTone(kind: "same" | "added" | "removed"): string {
  // `*-ink` is the text-on-its-own-tint token; `--ix-ok` / `--ix-crit` measured
  // 4.38:1 and 4.48:1 on the 9% tint in the light theme.
  if (kind === "added") return "bg-diff-add-bg text-ok-ink"
  if (kind === "removed") return "bg-diff-remove-bg text-crit-ink"
  return "text-fg-2"
}

function lineSign(kind: "same" | "added" | "removed"): string {
  if (kind === "added") return "+"
  if (kind === "removed") return "−"
  return " "
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <div v-if="read.loading" class="grid gap-4 xl:grid-cols-2" aria-hidden="true">
      <div v-for="index in 4" :key="index" class="h-56 motion-safe:animate-pulse rounded-[10px] border border-line bg-surface" />
    </div>

    <div v-else-if="read.failed" class="flex flex-col gap-2 rounded-[10px] border border-line bg-surface p-4">
      <p class="text-sm font-medium text-fg-1">Directive detail unavailable</p>
      <p class="text-xs text-fg-2">Showing nothing rather than old data.</p>
      <button type="button" class="ix-button-secondary h-7 self-start px-2 text-xs" @click="read.retry">Retry</button>
    </div>

    <template v-else-if="detail">
      <div class="grid min-w-0 items-start gap-4 xl:grid-cols-[1.2fr_1fr]">
        <IxPanel title="Versions" sub="append-only history" flush>
          <IxDataTable
            :columns="versionColumns"
            :rows="versions"
            label="Directive versions from operator.directives.read.v1. Change notes and per-version p95 are not in the contract and are marked not exposed."
            :row-key="versionKey"
          >
            <template #cell-version="{ row }">
              <span class="font-mono text-xs text-fg-1">{{ (row as AgentDirectiveVersionRow).versionLabel }}</span>
            </template>
            <template #cell-state="{ row }">
              <IxBadge :tone="stateTone((row as AgentDirectiveVersionRow).state)">
                {{ DIRECTIVE_STATE_LABELS[(row as AgentDirectiveVersionRow).state] }}
              </IxBadge>
            </template>
            <template #cell-published="{ row }">
              <span class="font-mono text-[0.6875rem] whitespace-nowrap text-fg-2">
                {{ (row as AgentDirectiveVersionRow).publishedLabel }}
              </span>
            </template>
            <template #cell-note>
              <SessionNotExposedChip label="note" reason="no change note field" source="operator.directives.read.v1" />
            </template>
            <template #cell-sessions="{ row }">
              <span class="font-mono text-xs tabular-nums">
                {{ (row as AgentDirectiveVersionRow).sessions === null ? "—" : formatGovernNumber((row as AgentDirectiveVersionRow).sessions) }}
              </span>
            </template>
            <template #cell-p95>
              <SessionNotExposedChip label="p95" reason="no per-version percentile" source="operator.directives.read.v1" />
            </template>
          </IxDataTable>
          <p class="border-t border-line-subtle px-3 py-2">
            <IxSourceLabel :source="`operator.directives.read.v1 · usage window ${usageWindow} from ${usageStart}`" />
          </p>
        </IxPanel>

        <IxPanel :title="textTitle">
          <template #actions>
            <IxProposedChip subject="directive text" />
          </template>
          <template v-if="directiveText">
            <div class="ix-scroll max-h-64 min-w-0 overflow-auto rounded-md border border-line-subtle bg-canvas" tabindex="0" role="region" aria-label="Proposed directive diff, scrollable">
              <ol class="flex flex-col font-mono text-[0.75rem] leading-5" aria-label="Proposed directive diff">
                <li
                  v-for="(line, index) in directiveText.diff"
                  :key="index"
                  class="flex min-w-0 items-start gap-2 px-2"
                  :class="lineTone(line.kind)"
                >
                  <span class="w-6 shrink-0 text-right opacity-70" aria-hidden="true">{{ line.left ?? "" }}</span>
                  <span class="w-6 shrink-0 text-right opacity-70" aria-hidden="true">{{ line.right ?? "" }}</span>
                  <span class="w-3 shrink-0 font-semibold" aria-hidden="true">{{ lineSign(line.kind) }}</span>
                  <span class="min-w-0 whitespace-pre-wrap">
                    <span class="sr-only">{{ line.kind === "added" ? "added: " : line.kind === "removed" ? "removed: " : "" }}</span>
                    {{ line.text }}
                  </span>
                </li>
              </ol>
            </div>
            <dl class="mt-2 flex items-center gap-4 text-[0.6875rem] text-fg-3">
              <div class="flex items-center gap-1">
                <dt>added</dt>
                <dd class="font-mono text-fg-2">+{{ directiveText.added }}</dd>
              </div>
              <div class="flex items-center gap-1">
                <dt>removed</dt>
                <dd class="font-mono text-fg-2">−{{ directiveText.removed }}</dd>
              </div>
            </dl>
          </template>
          <IxNotExposed v-else label="Directive text" reason="not in this contract" source="agent.directive.v1" />
          <p class="mt-2 border-t border-line-subtle pt-2">
            <IxSourceLabel source="proposed agent.directive.v1" />
          </p>
        </IxPanel>
      </div>

      <div class="grid min-w-0 items-start gap-4 xl:grid-cols-[1.2fr_1fr]">
        <IxPanel title="Sessions by version" :sub="usageWindow">
          <AgentBarList :items="usage" label="Sessions by directive version" empty-label="No usage recorded" />
          <p class="mt-2 border-t border-line-subtle pt-2">
            <IxSourceLabel source="operator.directives.read.v1 · usage" />
          </p>
        </IxPanel>

        <IxPanel :title="compare ? `Outcome compare, ${compare.versions.from} vs ${compare.versions.to}` : 'Outcome compare'">
          <template #actions>
            <IxProposedChip subject="outcome compare" />
          </template>
          <template v-if="compare">
            <dl class="flex flex-col">
              <div v-for="row in compare.rows" :key="row.label" class="flex h-8 items-center justify-between gap-3 border-b border-line-subtle last:border-b-0">
                <dt class="text-[0.84375rem] text-fg-3">{{ row.label }}</dt>
                <dd class="font-mono text-xs tabular-nums text-fg-1">{{ row.from }} → {{ row.to }}</dd>
              </div>
            </dl>
            <div class="mt-2">
              <IxNotExposed :label="compare.causality.label" :reason="compare.causality.reason" :source="compare.causality.source" />
            </div>
          </template>
          <IxNotExposed v-else label="Outcome compare" reason="not in this contract" source="agent.activity.v1" />
          <p class="mt-2 border-t border-line-subtle pt-2">
            <IxSourceLabel source="proposed agent.activity.v1 · causality not claimed" />
          </p>
        </IxPanel>
      </div>
    </template>
  </div>
</template>
