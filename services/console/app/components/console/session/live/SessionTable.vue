<script setup lang="ts">
import { computed } from "vue"
import { useBreakpoint } from "@/composables/useBreakpoint"
import SessionContentCell from "@/components/console/session/list/SessionContentCell.vue"
import SessionMemoryCell from "@/components/console/session/list/SessionMemoryCell.vue"
import SessionNotExposedChip from "@/components/console/session/list/SessionNotExposedChip.vue"
import { SESSION_EXTRACTION_NOTE, sessionColumnVisible, shortId, type SessionColumnId } from "@/lib/session-list"
import type { SessionGroup, SessionRow } from "@/lib/session-view"

/**
 * The Sessions table (board 14).
 *
 * Real `<table>` semantics: a row is a `tr[data-session-row]`, columns are `th`,
 * the status edge is a dot *and* a word (never colour alone), and the selected
 * row marks its own link with `aria-current`. Rows are two lines where the design
 * is two lines, at the board's 54px tall density.
 *
 * Every cell names its source: id, agent, turns, tokens, latency and time come
 * from `operator.sessions.read.v1`; title, snippet, tools and recall come from
 * the proposed conversation (marked in the cell); user is not in the contract and
 * renders the dashed marker.
 *
 * Board 94: below 1280 the same records render as cards and the table is not in
 * the DOM at the same time. A card leads with the conversation cell — title and
 * snippet, because recognition is the point of a list — and turns every other
 * column into a labelled `label: value` field. The card is focusable and Enter
 * selects it, so a phone can triage without a keyboard-less table.
 */
const props = defineProps<{
  groups: SessionGroup[]
  loading: boolean
  columns: SessionColumnId[]
  returnTo: string
  selectedId: string | null
}>()

const emit = defineEmits<{ select: [id: string] }>()

/** The word beside the dot: a colour alone is never a signal (spec §3, §10). */
const STATUS_LABELS: Record<SessionRow["status"], string> = {
  completed: "Completed",
  active: "Active",
  abandoned: "Abandoned",
  error: "Error",
}

const { listShape } = useBreakpoint()
const isCards = computed(() => listShape.value === "cards")
const showExtraction = computed(() => sessionColumnVisible(props.columns, "extraction"))
const showTokens = computed(() => sessionColumnVisible(props.columns, "tokens"))
const columnCount = computed(() => 9 + (showTokens.value ? 1 : 0) + (showExtraction.value ? 1 : 0))
const rows = computed(() => props.groups.flatMap((group) => group.rows))

function agentHref(row: SessionRow): string {
  return `/agents/${encodeURIComponent(row.agentId)}?return=${encodeURIComponent(props.returnTo)}`
}
</script>

<template>
  <div v-if="isCards" class="session-cards" role="list" aria-label="Sessions">
    <div
      v-for="row in rows"
      :key="row.id"
      class="session-card"
      role="listitem"
      tabindex="0"
      :data-session-row="row.id"
      :data-selected="selectedId === row.id ? 'true' : undefined"
      :aria-current="selectedId === row.id ? 'true' : undefined"
      @click="emit('select', row.id)"
      @keydown.enter.prevent="emit('select', row.id)"
      @keydown.space.prevent="emit('select', row.id)"
    >
      <div class="session-card-title">
        <span class="session-card-status">
          <span
            class="block size-[7px] shrink-0 rounded-full"
            :class="{
              'bg-ok': row.status === 'completed' || row.status === 'active',
              'bg-crit': row.status === 'error',
              'bg-warn': row.status === 'abandoned',
            }"
            aria-hidden="true"
          />
          <span class="text-[0.6875rem] leading-none text-fg-2">{{ STATUS_LABELS[row.status] }}</span>
        </span>
        <SessionContentCell :row="row" :return-to="returnTo" />
      </div>

      <dl class="session-card-fields">
        <div class="session-card-field">
          <dt>Agent</dt>
          <dd>
            <NuxtLink
              v-if="row.agentName"
              :to="agentHref(row)"
              class="font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline"
              @click.stop
            >
              {{ row.agentName }}
            </NuxtLink>
            <span v-else class="font-mono text-xs text-fg-2">{{ shortId(row.agentId) }}</span>
          </dd>
        </div>
        <div class="session-card-field">
          <dt>Tools called</dt>
          <dd>
            <span v-if="row.content" class="flex flex-wrap items-center gap-1">
              <span
                v-for="tool in row.content.tools.slice(0, 2)"
                :key="tool"
                class="inline-flex h-5 items-center rounded border border-line bg-raised px-1.5 font-mono text-[0.6875rem] leading-none text-fg-2"
              >{{ tool }}</span>
              <span v-if="row.content.tools.length > 2" class="font-mono text-[0.6875rem] text-fg-3">
                +{{ row.content.tools.length - 2 }}
              </span>
              <span v-if="row.content.tools.length === 0" class="text-xs text-fg-3">none</span>
            </span>
            <SessionNotExposedChip
              v-else
              label="tools"
              reason="no captured transcript"
              source="v2-contracts/conversation"
            />
          </dd>
        </div>
        <div class="session-card-field">
          <dt>Memory</dt>
          <dd><SessionMemoryCell :row="row" /></dd>
        </div>
        <div class="session-card-field">
          <dt>User</dt>
          <dd><SessionNotExposedChip label="user" reason="not in this contract" source="operator.sessions.read.v1" /></dd>
        </div>
        <div class="session-card-field">
          <dt>Turns</dt>
          <dd class="font-mono tabular-nums">{{ row.turnsLabel }}</dd>
        </div>
        <div v-if="showTokens" class="session-card-field">
          <dt>Tokens</dt>
          <dd class="font-mono tabular-nums">{{ row.tokensLabelShort }}</dd>
        </div>
        <div class="session-card-field">
          <dt>Latency</dt>
          <dd class="font-mono tabular-nums">{{ row.latencyLabel }}</dd>
        </div>
        <div class="session-card-field">
          <dt>When</dt>
          <dd class="font-mono">{{ row.whenLabel }}</dd>
        </div>
        <div v-if="showExtraction" class="session-card-field">
          <dt>Extracted to</dt>
          <dd>
            <span class="block font-mono tabular-nums">{{ row.extractionLabel }}</span>
            <span class="block text-[0.625rem] leading-4 text-fg-3">{{ row.extractionNote }}</span>
          </dd>
        </div>
      </dl>
    </div>
  </div>

  <div v-else class="session-table-scroll ix-scroll min-w-0 overflow-auto">
    <table class="session-table w-full min-w-[58rem] table-fixed border-separate border-spacing-0">
      <caption class="sr-only">
        Metadata-only session index for this organization. Activity is the later of the completion time and the update
        time, labelled from the session's outcome. Title, snippet, tools and recall come from a proposed conversation
        contract with no served route. User is not in the contract and is marked not exposed.
      </caption>
      <colgroup>
        <col class="w-[5.5rem]">
        <col>
        <col class="w-[10.625rem]">
        <col class="w-[7rem]">
        <col class="w-[11.875rem]">
        <col class="w-[5.375rem]">
        <col class="w-[2.875rem]">
        <col v-if="showTokens" class="w-[4rem]">
        <col class="w-[4rem]">
        <col class="w-[3.5rem]">
        <col v-if="showExtraction" class="w-[6rem]">
      </colgroup>
      <thead>
        <tr>
          <th scope="col"><span class="sr-only">Status</span></th>
          <th scope="col">Conversation</th>
          <th scope="col">Agent</th>
          <th scope="col">User</th>
          <th scope="col">Tools called</th>
          <th scope="col">Memory</th>
          <th scope="col" data-align="right">Turns</th>
          <th v-if="showTokens" scope="col" data-align="right">Tokens</th>
          <th scope="col" data-align="right">Latency</th>
          <th scope="col">When</th>
          <th v-if="showExtraction" scope="col" data-align="right">Extracted to</th>
        </tr>
      </thead>

      <tbody>
        <template v-if="loading">
          <tr v-for="index in 6" :key="`skeleton-${index}`" aria-hidden="true">
            <td><span class="block h-3 w-10 animate-pulse rounded bg-raised" /></td>
            <td>
              <span class="mb-1 block h-3 w-3/5 animate-pulse rounded bg-raised" />
              <span class="block h-2.5 w-2/5 animate-pulse rounded bg-raised" />
            </td>
            <td>
              <span class="mb-1 block h-3 w-4/5 animate-pulse rounded bg-raised" />
              <span class="block h-2.5 w-3/5 animate-pulse rounded bg-raised" />
            </td>
            <td><span class="block h-3 w-2/3 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-4/5 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-1/2 animate-pulse rounded bg-raised" /></td>
            <td data-align="right"><span class="ml-auto block h-3 w-6 animate-pulse rounded bg-raised" /></td>
            <td v-if="showTokens" data-align="right"><span class="ml-auto block h-3 w-10 animate-pulse rounded bg-raised" /></td>
            <td data-align="right"><span class="ml-auto block h-3 w-10 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-10 animate-pulse rounded bg-raised" /></td>
            <td v-if="showExtraction" data-align="right"><span class="ml-auto block h-3 w-10 animate-pulse rounded bg-raised" /></td>
          </tr>
        </template>

        <template v-else>
          <template v-for="group in groups" :key="group.key">
            <tr v-if="groups.length > 1" class="session-group">
              <th scope="colgroup" :colspan="columnCount">
                <span class="text-xs font-medium text-fg-1">{{ group.label }}</span>
                <span class="ml-2 font-mono text-[0.6875rem] text-fg-3">{{ group.rows.length }}</span>
              </th>
            </tr>
            <tr
              v-for="row in group.rows"
              :key="row.id"
              :data-session-row="row.id"
              :data-selected="selectedId === row.id ? 'true' : undefined"
              @click="emit('select', row.id)"
            >
              <td class="relative overflow-hidden !pl-2">
                <span
                  v-if="row.status === 'error' || row.status === 'abandoned'"
                  class="absolute inset-y-0 left-0 w-0.5"
                  :class="row.status === 'error' ? 'bg-crit' : 'bg-warn'"
                  aria-hidden="true"
                />
                <span class="inline-flex items-center gap-1.5">
                  <span
                    class="block size-[7px] shrink-0 rounded-full"
                    :class="{
                      'bg-ok': row.status === 'completed' || row.status === 'active',
                      'bg-crit': row.status === 'error',
                      'bg-warn': row.status === 'abandoned',
                    }"
                    aria-hidden="true"
                  />
                  <span class="text-[0.6875rem] leading-none text-fg-2">{{ STATUS_LABELS[row.status] }}</span>
                </span>
              </td>

              <td class="!whitespace-normal">
                <SessionContentCell :row="row" :return-to="returnTo" />
              </td>

              <td>
                <span class="flex min-w-0 flex-col gap-0.5">
                  <NuxtLink
                    v-if="row.agentName"
                    :to="agentHref(row)"
                    class="truncate text-[0.8125rem] font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    :title="row.agentName"
                  >
                    {{ row.agentName }}
                  </NuxtLink>
                  <span v-else class="truncate font-mono text-xs text-fg-2" :title="row.agentId">
                    {{ shortId(row.agentId) }}
                  </span>
                  <span class="truncate font-mono text-[0.6875rem] leading-4 text-fg-3" :title="row.agentId">
                    {{ row.agentSecondary }}
                  </span>
                </span>
              </td>

              <td>
                <SessionNotExposedChip label="user" reason="not in this contract" source="operator.sessions.read.v1" />
              </td>

              <td class="!whitespace-normal">
                <span v-if="row.content" class="flex flex-wrap items-center gap-1">
                  <span
                    v-for="tool in row.content.tools.slice(0, 2)"
                    :key="tool"
                    class="inline-flex h-5 items-center rounded border border-line bg-raised px-1.5 font-mono text-[0.6875rem] leading-none text-fg-2"
                    :title="tool"
                  >{{ tool }}</span>
                  <span
                    v-if="row.content.tools.length > 2"
                    class="font-mono text-[0.6875rem] text-fg-3"
                    :title="row.content.tools.slice(2).join(', ')"
                  >+{{ row.content.tools.length - 2 }}</span>
                  <span v-if="row.content.tools.length === 0" class="text-xs text-fg-3">none</span>
                </span>
                <SessionNotExposedChip
                  v-else
                  label="tools"
                  reason="no captured transcript"
                  source="v2-contracts/conversation"
                />
              </td>

              <td>
                <SessionMemoryCell :row="row" />
              </td>

              <td data-align="right" class="font-mono text-xs tabular-nums">
                {{ row.turnsLabel }}<span class="sr-only"> turns</span>
              </td>

              <td v-if="showTokens" data-align="right" class="font-mono text-xs whitespace-nowrap tabular-nums">
                <span :title="`${row.tokensLabel} input / output tokens`">{{ row.tokensLabelShort }}</span>
              </td>

              <td data-align="right" class="font-mono text-xs whitespace-nowrap tabular-nums">
                {{ row.latencyLabel }}
              </td>

              <td class="font-mono text-xs whitespace-nowrap">
                <span :title="row.whenTitle">{{ row.whenLabel }}</span>
              </td>

              <td v-if="showExtraction" data-align="right">
                <span class="block font-mono text-xs tabular-nums">{{ row.extractionLabel }}</span>
                <span class="block text-[0.625rem] leading-4 whitespace-nowrap text-fg-3" :title="SESSION_EXTRACTION_NOTE">
                  {{ row.extractionNote }}
                </span>
              </td>
            </tr>
          </template>
        </template>
      </tbody>
    </table>
  </div>

  <span v-if="loading" class="sr-only" role="status">Reading the session index…</span>
</template>

<style scoped>
/* Board 94 card shape. Same record, same sources, one column. */
.session-cards {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.5rem;
  padding: 0.5rem;
}

.session-card {
  position: relative;
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.5rem;
  border: 1px solid var(--ix-line-subtle);
  border-radius: 8px;
  padding: 0.625rem 0.75rem;
  background: var(--ix-surface);
}

.session-card[data-selected="true"] {
  background: color-mix(in srgb, var(--ix-oxide) 7%, var(--ix-surface));
  box-shadow: inset 2px 0 0 var(--ix-oxide);
}

.session-card:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: 2px;
}

.session-card-title {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.25rem;
}

.session-card-status {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
}

.session-card-fields {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.125rem;
  margin: 0;
  border-top: 1px solid var(--ix-line-subtle);
  padding-top: 0.375rem;
}

.session-card-field {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 0.5rem;
  font-size: 0.8125rem;
  line-height: 1.25rem;
}

.session-card-field dt {
  flex: none;
  min-width: 5.5rem;
  color: var(--ix-fg-3);
}

.session-card-field dt::after {
  content: ":";
}

.session-card-field dd {
  min-width: 0;
  overflow-wrap: anywhere;
  margin: 0;
  color: var(--ix-fg-2);
}

.session-table {
  font-size: 0.84375rem;
}

.session-table thead th {
  position: sticky;
  top: 0;
  z-index: 10;
  height: var(--ix-table-header-height);
  border-bottom: 1px solid var(--ix-line);
  padding: 0 0.5rem;
  background: var(--ix-surface);
  color: var(--ix-fg-3);
  font-size: 0.75rem;
  font-weight: 500;
  text-align: left;
  white-space: nowrap;
}

.session-table thead th[data-align="right"],
.session-table tbody td[data-align="right"] {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.session-table tbody td {
  height: 3.375rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.5rem;
  vertical-align: middle;
  color: var(--ix-fg-2);
}

.session-table tbody tr:last-child td {
  border-bottom: 0;
}

.session-table tbody tr[data-session-row] {
  cursor: default;
  transition: background-color 120ms ease;
}

.session-table tbody tr[data-session-row]:hover {
  background: var(--ix-raised);
}

.session-table tbody tr[data-selected="true"] {
  background: color-mix(in srgb, var(--ix-oxide) 7%, var(--ix-surface));
}

.session-table tbody tr[data-selected="true"]:hover {
  background: color-mix(in srgb, var(--ix-oxide) 10%, var(--ix-surface));
}

.session-table tbody tr[data-selected="true"] td:first-child {
  box-shadow: inset 2px 0 0 var(--ix-oxide);
}

.session-table tbody tr.session-group th {
  height: 2rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0 0.5rem;
  background: var(--ix-raised);
  text-align: left;
}
</style>
