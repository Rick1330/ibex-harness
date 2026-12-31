<script setup lang="ts">
import { computed, ref } from "vue"
import { ArrowUpRight, Brain } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import { useProposedConversation } from "@/lib/session-content"
import {
  MEMORY_ROLE_LABELS,
  MEMORY_ROLE_ORDER,
  memoryActivity,
  memoryMismatch,
  useProposedSessionMemory,
  useSessionDetail,
  type MemoryRole,
  type MemoryTouchedRow,
} from "@/lib/session-detail"
import { formatGovernNumber, formatGovernClockSeconds } from "@/lib/govern-format"
import { shortId } from "@/lib/session-list"

/**
 * The Memories tab (board 17).
 *
 * The activity matrix, the touched-memory table and the Selected panel all read
 * the proposed memory contract — content, events and the retrieval list — because
 * `operator.sessions.read.v1` carries no memory field at all. Memory text is
 * therefore always rendered behind a "Proposed contract" chip, and a memory id
 * the proposed content does not cover keeps its id and no text.
 */
const read = useSessionDetail()
const conversation = useProposedConversation()
const memory = useProposedSessionMemory()

const activity = computed(() =>
  memoryActivity(
    conversation.data,
    { content: memory.content, events: memory.events },
    memory.retrievals,
    conversation.data.session_id,
  ),
)

const session = computed(() => read.session)
const mismatch = computed(() =>
  session.value ? memoryMismatch(conversation.data.session_id, session.value.id) : null,
)

const role = ref<MemoryRole | "all">("all")
const kind = ref<string>("all")
const state = ref<string>("all")
const turn = ref<string>("all")

const kinds = computed(() => [...new Set(activity.value.rows.map((row) => row.kind).filter(Boolean))] as string[])
const states = computed(() => [...new Set(activity.value.rows.map((row) => row.state).filter(Boolean))] as string[])

const filtered = computed(() =>
  activity.value.rows.filter((row) => {
    if (role.value !== "all" && !row.roles.includes(role.value)) return false
    if (kind.value !== "all" && row.kind !== kind.value) return false
    if (state.value !== "all" && row.state !== state.value) return false
    if (turn.value === "after") return row.afterSession
    if (turn.value !== "all" && !row.turns.includes(Number(turn.value))) return false
    return true
  }),
)

const selectedId = ref<string | null>(null)
const selected = computed(() => {
  const rows = filtered.value
  if (rows.length === 0) return null
  return rows.find((row) => row.memoryId === selectedId.value) ?? rows[0]!
})

const columns = [
  { key: "memory", header: "Memory" },
  { key: "role", header: "Role here" },
  { key: "category", header: "Category" },
  { key: "status", header: "Status" },
  { key: "turn", header: "Turn" },
  { key: "score", header: "Score", align: "right" as const },
  { key: "tokens", header: "Tokens", align: "right" as const },
]

const rowKey = (row: never): string => (row as MemoryTouchedRow).memoryId

function roleTone(roleName: MemoryRole): "ok" | "memory" | "info" {
  if (roleName === "recalled") return "memory"
  if (roleName === "inserted") return "ok"
  return "info"
}

function turnLabel(row: MemoryTouchedRow): string {
  const turns = row.turns.map((number) => `T${number}`).join(" ")
  if (row.afterSession) return turns ? `${turns} · after` : "after session"
  return turns || "—"
}

const writeEvent = computed(() => {
  const row = selected.value
  if (!row) return null
  return (
    memory.events.find((event) => event.memory_id === row.memoryId && event.origin_session_id === conversation.data.session_id) ??
    null
  )
})

const confidence = computed(() => (selected.value?.confidence === null ? null : (selected.value?.confidence ?? null)))

const usedLater = computed(() => {
  const row = selected.value
  if (!row) return 0
  return memory.retrievals.filter(
    (retrieval) => retrieval.memory_id === row.memoryId && retrieval.session_id !== conversation.data.session_id,
  ).length
})
</script>

<template>
  <div role="tabpanel" aria-label="Memories" class="flex min-w-0 flex-col gap-3">
    <div class="flex flex-wrap items-center gap-2">
      <span class="text-[0.78125rem] text-fg-3">Show</span>
      <IxChip as="button" :active="role === 'all'" @click="role = 'all'">
        All
        <span class="font-mono text-xs text-fg-3" aria-hidden="true">{{ formatGovernNumber(activity.distinct) }}</span>
      </IxChip>
      <IxChip
        v-for="name in MEMORY_ROLE_ORDER"
        :key="name"
        as="button"
        :active="role === name"
        @click="role = role === name ? 'all' : name"
      >
        {{ MEMORY_ROLE_LABELS[name] }}
        <span class="font-mono text-xs text-fg-3" aria-hidden="true">{{ formatGovernNumber(activity.counts[name]) }}</span>
      </IxChip>

      <span class="min-w-2 flex-1" />

      <label class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2">
        <span class="text-[0.78125rem] text-fg-3">Category</span>
        <select
          v-model="kind"
          class="h-5 cursor-pointer border-0 bg-transparent text-[0.78125rem] text-fg-1 outline-none"
          aria-label="Category"
        >
          <option value="all">any</option>
          <option v-for="value in kinds" :key="value" :value="value">{{ value }}</option>
        </select>
      </label>
      <label class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2">
        <span class="text-[0.78125rem] text-fg-3">Turn</span>
        <select
          v-model="turn"
          class="h-5 cursor-pointer border-0 bg-transparent text-[0.78125rem] text-fg-1 outline-none"
          aria-label="Turn"
        >
          <option value="all">any</option>
          <option v-for="number in activity.turns" :key="number" :value="String(number)">T{{ number }}</option>
          <option v-if="activity.afterSession" value="after">after session</option>
        </select>
      </label>
      <label class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2">
        <span class="text-[0.78125rem] text-fg-3">Status</span>
        <select
          v-model="state"
          class="h-5 cursor-pointer border-0 bg-transparent text-[0.78125rem] text-fg-1 outline-none"
          aria-label="Status"
        >
          <option value="all">any</option>
          <option v-for="value in states" :key="value" :value="value">{{ value }}</option>
        </select>
      </label>
    </div>

    <p
      v-if="mismatch"
      class="rounded-lg border border-dashed border-line-strong px-3 py-2 text-xs leading-5 text-fg-3"
      role="note"
    >
      Proposed fixture does not match this session.
    </p>

    <IxPanel title="Memory activity across turns" sub="when memory was read and written in this session">
      <template #actions>
        <IxProposedChip subject="memory activity" />
      </template>

      <p
        v-if="activity.rows.length === 0"
        class="rounded-lg border border-dashed border-line-strong px-3 py-6 text-center text-sm text-fg-3"
      >
        No memory for this session
      </p>

      <div
        v-else
        class="ix-scroll overflow-x-auto"
        tabindex="0"
        role="region"
        aria-label="Memory activity table, scrollable"
      >
        <table class="w-full border-collapse text-[0.8125rem]">
          <caption class="sr-only">
            Memory activity per turn, from the proposed memory contract.
          </caption>
          <thead>
            <tr>
              <th scope="col" class="w-40 border-b border-line px-2 pb-1.5 text-left text-xs font-medium text-fg-3">
                Activity
              </th>
              <th
                v-for="number in activity.turns"
                :key="number"
                scope="col"
                class="border-b border-line px-2 pb-1.5 text-left font-mono text-xs font-normal text-fg-3"
              >
                TURN {{ number }}
              </th>
              <th
                v-if="activity.afterSession"
                scope="col"
                class="border-b border-line px-2 pb-1.5 text-left font-mono text-xs font-normal text-fg-3"
              >
                AFTER
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in activity.matrix" :key="row.role">
              <th scope="row" class="border-b border-line-subtle px-2 py-1.5 text-left text-[0.8125rem] font-normal text-fg-3">
                {{ MEMORY_ROLE_LABELS[row.role] }}
              </th>
              <td
                v-for="(cell, index) in row.cells"
                :key="`${row.role}-${index}`"
                class="border-b border-line-subtle px-2 py-1.5 font-mono"
                :class="cell.count > 0 ? 'text-fg-1' : 'text-fg-off'"
              >
                {{ cell.count > 0 ? cell.count : "·" }}
              </td>
              <td
                v-if="activity.afterSession"
                class="border-b border-line-subtle px-2 py-1.5 font-mono"
                :class="row.after > 0 ? 'text-fg-1' : 'text-fg-off'"
              >
                {{ row.after > 0 ? row.after : "·" }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </IxPanel>

    <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <IxPanel
        title="Memories touched in this session"
        :sub="`${formatGovernNumber(activity.distinct)} distinct · ${formatGovernNumber(activity.written)} written · ${formatGovernNumber(activity.read)} read`"
        flush
        class="min-w-0"
      >
        <template #actions>
          <IxSourceLabel source="v2-contracts/memory" />
        </template>
        <IxDataTable
          :columns="columns"
          :rows="filtered"
          label="Memories touched in this session"
          :row-key="rowKey"
          selectable
          :selected-key="selected?.memoryId ?? null"
          @update:selected-key="selectedId = $event"
        >
          <template #cell-memory="{ row }">
            <span class="flex min-w-0 flex-col gap-0.5 text-left">
              <span class="truncate text-fg-1">
                {{ (row as MemoryTouchedRow).text ?? "Text not in the proposed contract" }}
              </span>
              <span class="font-mono text-[0.6875rem] text-fg-3">{{ shortId((row as MemoryTouchedRow).memoryId) }}</span>
            </span>
          </template>
          <template #cell-role="{ row }">
            <span class="flex flex-wrap gap-1">
              <IxBadge
                v-for="name in (row as MemoryTouchedRow).roles"
                :key="name"
                :tone="roleTone(name)"
              >{{ MEMORY_ROLE_LABELS[name] }}</IxBadge>
            </span>
          </template>
          <template #cell-category="{ row }">
            <span class="font-mono text-xs text-fg-2">{{ (row as MemoryTouchedRow).kind ?? "—" }}</span>
          </template>
          <template #cell-status="{ row }">
            <IxBadge :tone="(row as MemoryTouchedRow).state === 'active' ? 'memory' : 'neutral'">
              {{ (row as MemoryTouchedRow).state ?? "—" }}
            </IxBadge>
          </template>
          <template #cell-turn="{ row }">
            <span class="font-mono text-xs text-fg-2">{{ turnLabel(row as MemoryTouchedRow) }}</span>
          </template>
          <template #cell-score="{ row }">
            <span class="font-mono text-xs text-fg-2">
              {{ (row as MemoryTouchedRow).score === null ? "—" : (row as MemoryTouchedRow).score!.toFixed(2) }}
            </span>
          </template>
          <template #cell-tokens="{ row }">
            <span class="font-mono text-xs text-fg-2">{{ (row as MemoryTouchedRow).tokens ?? "—" }}</span>
          </template>
          <template #empty>
            <span class="text-sm text-fg-3">No memory matches these filters. {{ activity.distinct }} are loaded.</span>
          </template>
        </IxDataTable>
      </IxPanel>

      <IxPanel title="Selected row preview">
        <template #actions>
          <IxProposedChip subject="memory content" />
        </template>
        <div v-if="selected" class="flex flex-col gap-2.5">
          <p class="text-sm leading-5 text-fg-1">
            {{ selected.text ?? "Text not in the proposed contract" }}
          </p>
          <div class="flex flex-wrap items-center gap-1.5">
            <IxBadge v-for="name in selected.roles" :key="name" :tone="roleTone(name)">
              {{ MEMORY_ROLE_LABELS[name] }}
            </IxBadge>
            <IxBadge v-if="selected.kind" tone="neutral">{{ selected.kind }}</IxBadge>
            <IxBadge v-if="selected.state" tone="memory">{{ selected.state }}</IxBadge>
          </div>

          <p v-if="writeEvent?.note" class="text-xs leading-5 text-fg-3">{{ writeEvent.note }}</p>

          <IxKv
            :items="[
              { label: 'Confidence', value: confidence === null ? 'not recorded' : confidence.toFixed(2), mono: true },
              { label: 'Score here', value: selected.score === null ? 'not recalled' : selected.score.toFixed(2), mono: true },
              { label: 'Tokens', value: selected.tokens ?? '—', mono: true },
              {
                label: 'Written',
                value: writeEvent ? formatGovernClockSeconds(writeEvent.at) : 'not written by this session',
                mono: true,
              },
              {
                label: 'Used later',
                value: `${formatGovernNumber(usedLater)} ${usedLater === 1 ? 'retrieval' : 'retrievals'} in other sessions`,
                mono: true,
              },
            ]"
            label="Selected memory"
          />

          <IxNotExposed
            label="Extractor and dedup"
            reason="the extractor model and the dedup decision are not in the proposed memory contract"
            source="v2-contracts/memory"
          />

          <NuxtLink
            :to="`/memories/${encodeURIComponent(selected.memoryId)}`"
            class="ix-button-secondary inline-flex h-8 w-fit items-center gap-1.5 px-2.5 text-xs"
          >
            <Brain :size="13" :stroke-width="1.9" aria-hidden="true" />
            Open memory
            <ArrowUpRight :size="12" :stroke-width="2" aria-hidden="true" />
          </NuxtLink>
        </div>
        <p v-else class="py-6 text-sm text-fg-3">No memory selected</p>
      </IxPanel>
    </div>
  </div>
</template>
