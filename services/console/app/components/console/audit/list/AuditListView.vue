<script setup lang="ts">
import { computed, ref } from "vue"
import { RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { formatGovernNumber, formatGovernRelative, formatGovernStampMillis, GOVERN_NOW } from "@/lib/govern-format"
import { PROPOSED_AUDIT_CONTRACT, useProposedAuditLog, type ProposedAuditLogRow } from "@/lib/audit-content"
import {
  AUDIT_LOG_DEFAULT,
  AUDIT_OUTCOME_LABELS,
  applyAuditClause,
  auditRangeLabel,
  auditTokens,
  filterAuditRows,
  sortAuditRows,
  type AuditLogViewState,
} from "@/lib/audit-view"
import { AUDIT_SAVED_VIEWS } from "@/lib/audit-preview"

/**
 * The Audit log (board 37).
 *
 * The surface is a design preview with no served route, so every row is the
 * labelled fixture the proposed contract describes and the header says
 * "Illustrative". The board's green "Hash chain verified" banner is *not*
 * reproduced: no check ran, and a missing verification is not a pass. The
 * integrity view owns that claim and this page links to it.
 *
 * Filters are the URL: actor, action, target object, outcome and window are
 * explicit parameters, and the query bar's tokens are a projection of them.
 */
const props = defineProps<{ state: AuditLogViewState }>()
const emit = defineEmits<{ update: [state: AuditLogViewState] }>()

const log = useProposedAuditLog()
const rows = computed(() => log.data?.entries ?? [])

const now = GOVERN_NOW
const inRange = computed(() =>
  filterAuditRows(rows.value, { ...props.state, actor: "", action: "", object: "", outcome: "all", q: "" }, now),
)
const filtered = computed(() => sortAuditRows(filterAuditRows(rows.value, props.state, now)))

const queryBar = ref<InstanceType<typeof IxQueryBar> | null>(null)

const tokens = computed(() => auditTokens(props.state))

const views = AUDIT_SAVED_VIEWS.map((view) => ({
  id: view.id,
  label: view.label,
  active: view.id === props.state.view,
}))

const columns: IxTableColumn<never>[] = [
  { key: "action", header: "Action", width: "12rem" },
  { key: "actor", header: "Actor", width: "12.5rem" },
  { key: "target", header: "Target" },
  { key: "detail", header: "Detail" },
  { key: "hash", header: "Hash", width: "9rem" },
  { key: "when", header: "When", width: "5.5rem", mono: true },
  { key: "redactions", header: "Redactions", width: "6rem", align: "right" },
]

const outcomeTone = (outcome: ProposedAuditLogRow["outcome"]): "ok" | "warn" | "crit" | "neutral" =>
  outcome === "applied" ? "ok" : outcome === "rejected" ? "crit" : outcome === "dead_lettered" ? "crit" : "warn"

function update(patch: Partial<AuditLogViewState>): void {
  emit("update", { ...props.state, ...patch })
}

function onSearch(text: string): void {
  update({ q: props.state.q ? `${props.state.q} ${text}`.trim().slice(0, 120) : text.slice(0, 120) })
}

function onRemoveToken(index: number): void {
  const token = tokens.value[index]
  if (!token) return
  update(applyAuditClause(props.state, token.field, ""))
  if (token.field === "range") update({ range: AUDIT_LOG_DEFAULT.range })
}

function clearFilters(): void {
  emit("update", { ...AUDIT_LOG_DEFAULT, range: props.state.range })
}

function focusQuery(): void {
  queryBar.value?.focus()
}

const { helpOpen } = useGovernShortcuts({
  keys: {
    f: focusQuery,
    r: refresh,
  },
})

const shortcutGroups = [
  {
    title: "This page",
    rows: [
      { keys: "F", label: "Focus the filter input" },
      { keys: "/", label: "Focus the filter input" },
      { keys: "r", label: "Re-read the recorded events" },
      { keys: "g a", label: "Go to the audit log" },
      { keys: "?", label: "Show this sheet" },
    ],
  },
]

const refreshing = ref(false)
async function refresh(): Promise<void> {
  refreshing.value = true
  try {
    await log.refresh()
  } finally {
    refreshing.value = false
  }
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Audit log"
      state="illustrative"
      verdict="Preview surface. Every row is a labelled fixture typed against operator.audit.list.v1; the audit stream is not connected and no integrity claim is made here."
      :contract="PROPOSED_AUDIT_CONTRACT"
      scope="organization · preview fixtures"
      :range="auditRangeLabel(state.range)"
      :coverage="`${formatGovernNumber(rows.length)} recorded preview events · no audit stream connected`"
    >
      <div class="text-sm text-fg-3">Every content reveal, export, policy change and erasure, tamper-evident.</div>
      <template #actions>
        <IxPreviewChip />
        <button type="button" class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs" @click="refresh">
          <RefreshCw :size="13" :stroke-width="2" :class="{ 'animate-spin': refreshing }" aria-hidden="true" />
          Re-read
        </button>
      </template>
    </ConsolePageHeader>

    <IxVerdict
      tone="preview"
      eyebrow="Preview"
      title="Hash chain not verified"
      body="No integrity check ran for these entries."
      :meta="PROPOSED_AUDIT_CONTRACT"
    />

    <IxQueryBar
      ref="queryBar"
      :tokens="tokens"
      placeholder="Filter by action, actor, target, detail…"
      label="Entries"
      @submit="onSearch"
      @remove="onRemoveToken"
      @empty="clearFilters"
    >
      <template #actions>
        <IxChip as="button" :active="false" title="Focus the filter input (F)" @click="focusQuery">
          Filters <kbd class="font-mono">F</kbd>
        </IxChip>
      </template>
    </IxQueryBar>

    <IxSavedViews :views="views" @select="update({ view: $event as AuditLogViewState['view'] })" />

    <div class="flex min-w-0 flex-col gap-2">
      <!-- Board 37 titles the table panel `Entries` and subtitles it
           `append-only`; the sub-label is the table's property, not an
           integrity claim (that stays with the verdict above). -->
      <IxPanel title="Entries" sub="append-only" flush class="min-w-0">
        <IxDataTable
          v-if="filtered.length"
          :columns="columns"
          :rows="filtered"
          label="Audit events"
          :row-key="(row) => (row as ProposedAuditLogRow).event_id"
          density="tall"
        >
          <template #cell-action="{ row }">
            <span class="flex items-center gap-2">
              <IxBadge :tone="outcomeTone((row as ProposedAuditLogRow).outcome)">
                {{ AUDIT_OUTCOME_LABELS[(row as ProposedAuditLogRow).outcome] }}
              </IxBadge>
              <NuxtLink
                :to="(row as ProposedAuditLogRow).event_href"
                class="truncate font-mono text-xs text-fg-1 underline-offset-2 hover:underline"
              >
                {{ (row as ProposedAuditLogRow).action }}
              </NuxtLink>
            </span>
          </template>
          <template #cell-actor="{ row }">
            <span class="truncate text-fg-2">{{ (row as ProposedAuditLogRow).actor.display }}</span>
          </template>
          <template #cell-target="{ row }">
            <NuxtLink
              v-if="(row as ProposedAuditLogRow).object_href"
              :to="(row as ProposedAuditLogRow).object_href ?? '/audit'"
              class="block truncate text-fg-2 underline decoration-line-strong underline-offset-2 hover:text-fg-1"
            >
              {{ (row as ProposedAuditLogRow).target.type }} {{ (row as ProposedAuditLogRow).target.id }} · {{ (row as ProposedAuditLogRow).target.name }}
            </NuxtLink>
            <span v-else class="block truncate text-fg-2">
              {{ (row as ProposedAuditLogRow).target.type }} {{ (row as ProposedAuditLogRow).target.id }}
            </span>
          </template>
          <template #cell-detail="{ row }">
            <span class="block truncate text-fg-2">{{ (row as ProposedAuditLogRow).detail }}</span>
          </template>
          <template #cell-hash>
            <IxChip dashed mono title="No per-entry hash is recorded; the chain head belongs to the integrity view">
              not exposed
            </IxChip>
          </template>
          <template #cell-when="{ row }">
            <span
              class="whitespace-nowrap text-fg-3"
              :title="formatGovernStampMillis((row as ProposedAuditLogRow).at)"
            >
              {{ formatGovernRelative((row as ProposedAuditLogRow).at, now) }}
            </span>
          </template>
          <template #cell-redactions="{ row }">
            <span
              v-if="(row as ProposedAuditLogRow).redaction_count > 0"
              class="inline-flex min-w-5 items-center justify-center rounded-full border border-warn/30 bg-warn-tint px-1.5 font-mono text-[0.625rem] font-medium text-warn tabular-nums"
              :title="(row as ProposedAuditLogRow).redacted_fields.join(' · ')"
            >
              {{ (row as ProposedAuditLogRow).redaction_count }}
            </span>
            <span v-else class="text-xs text-fg-3">none</span>
          </template>
        </IxDataTable>

        <div v-else class="p-4">
          <GovernEmptyState
            v-if="inRange.length === 0"
            title="No audit events in this window"
            :reason="`No recorded preview event falls inside ${auditRangeLabel(state.range).toLowerCase()}.`"
            next-step="Widen the time range."
            action-label="Widen to 7 days"
            @action="update({ range: '7d' })"
          />
          <GovernEmptyState
            v-else
            title="0 audit events match"
            :reason="`${formatGovernNumber(inRange.length)} recorded event(s) are in the window and none matches the current filters.`"
            next-step="Clear the filters."
            action-label="Clear filters"
            @action="clearFilters"
          />
        </div>
      </IxPanel>
    </div>

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>
