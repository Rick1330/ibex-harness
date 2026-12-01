<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue"
import { Filter, Flag } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import {
  INCIDENT_STATE_LABELS,
  type Incident,
  type IncidentListState,
} from "@/lib/incident-preview"
import {
  INCIDENT_BAND_LABELS,
  clearedIncidentQuery,
  incidentAffected,
  incidentOpenedLabel,
  incidentRows,
  incidentSeverityBand,
  incidentSeverityTone,
  incidentStateTone,
  incidentTimeline,
} from "@/lib/incident-view"
import { useIncidentPreview } from "@/lib/incident-content"

/**
 * Incidents (board 41), platform tier, preview.
 *
 * The board draws a query bar, the six-column incident table and the selected
 * incident's timeline. Board 41 runs Affected and Owner together in one cell; the
 * correction recorded in the conformance note is kept — six header cells and six
 * body cells, with state riding in the incident cell.
 */
const props = defineProps<{ state: IncidentListState }>()
const emit = defineEmits<{ update: [state: IncidentListState] }>()

const preview = useIncidentPreview()

function update(patch: Partial<IncidentListState>): void {
  emit("update", { ...props.state, ...patch })
}

const data = computed(() => preview.data?.incidents ?? [])
const rows = computed(() => incidentRows(props.state))

const selectedId = ref<string | null>(props.state.incident || null)
onMounted(() => {
  if (!selectedId.value && rows.value[0]) selectedId.value = rows.value[0].id
})

watch(rows, (next) => {
  if (selectedId.value && next.some((row) => row.id === selectedId.value)) return
  selectedId.value = next[0]?.id ?? null
})

const selected = computed<Incident | null>(() => {
  const active = selectedId.value
  if (!active) return null
  return rows.value.find((row) => row.id === active) ?? data.value.find((row) => row.id === active) ?? null
})
const timeline = computed(() => incidentTimeline(selected.value))

const columns = [
  { key: "status", header: "Status", srOnlyHeader: true, width: "0.875rem" },
  { key: "incident", header: "Incident" },
  { key: "severity", header: "Severity", width: "7.5rem" },
  { key: "affected", header: "Affected", width: "9.375rem" },
  { key: "owner", header: "Owner", width: "9.375rem" },
  { key: "opened", header: "Opened", width: "5.625rem" },
]

const rowKey = (row: never): string => (row as Incident).id

const filterFields = computed(() => [
  ...data.value.slice(0, 12).map((incident) => ({
    group: "Incident",
    field: `incident:${incident.title}`,
    label: incident.title,
  })),
  ...["investigating", "identified", "mitigating", "monitoring", "resolved"].map((value) => ({
    group: "State",
    field: `state:${value}`,
    label: INCIDENT_STATE_LABELS[value as keyof typeof INCIDENT_STATE_LABELS],
  })),
])

function onFilterField(field: string): void {
  const [kind, ...rest] = field.split(":")
  const value = rest.join(":")
  if (kind === "state") {
    update({ states: [value as IncidentListState["states"][number]] })
    return
  }
  if (kind === "incident") update({ search: value })
}

function selectRow(key: string | null): void {
  selectedId.value = key
  update({ incident: key ?? "" })
}

const unavailable = computed(() => preview.status === "unavailable")
function retry(): void {
  void preview.refresh()
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <header class="flex flex-col gap-1">
      <h1 class="ix-page-title text-fg-1" tabindex="-1" data-page-title>Incidents</h1>
      <p class="text-sm text-fg-3">What is broken now, and who owns it?</p>
    </header>

    <IxQueryBar
      :tokens="[]"
      :text="state.search"
      label="Filter incidents"
      placeholder="Filter incidents by title, owner, service…"
      @submit="update({ search: $event.slice(0, 120) })"
      @empty="update(clearedIncidentQuery(state))"
    >
      <template #actions>
        <label
          class="inline-flex h-6 items-stretch overflow-hidden rounded-md border border-line bg-raised font-mono text-xs"
        >
          <span class="flex items-center border-r border-line px-1.5 text-fg-3">state</span>
          <select
            class="cursor-pointer bg-transparent pr-1.5 pl-2 text-fg-1 outline-none"
            aria-label="Incident state"
            :value="state.states[0] ?? state.view"
            @change="update({ view: ($event.target as HTMLSelectElement).value as IncidentListState['view'], states: [] })"
          >
            <option value="open">open</option>
            <option value="resolved">resolved</option>
            <option value="all">all</option>
          </select>
        </label>

        <IxFilterPopover :fields="filterFields" label="Filter incidents" @select="onFilterField">
          <template #trigger>
            <button
              type="button"
              class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <Filter :size="13" :stroke-width="1.75" aria-hidden="true" />
              Filters
            </button>
          </template>
        </IxFilterPopover>

        <button
          type="button"
          disabled
          aria-disabled="true"
          title="Read-only"
          class="inline-flex h-6 cursor-not-allowed items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-3 opacity-60"
        >
          <Flag :size="13" :stroke-width="1.75" aria-hidden="true" />
          Save view
        </button>
      </template>
    </IxQueryBar>

    <IxVerdict
      v-if="unavailable"
      tone="unavailable"
      eyebrow="contract failed"
      title="Could not read incidents"
      body="Showing nothing rather than old data. Your filters are kept."
      meta="operator.incidents.read.v1 · no route served"
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <template v-else>
      <div class="grid min-w-0 items-start gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <IxPanel title="Incidents" :sub="`${rows.length} ${state.view === 'open' ? 'open' : ''}`.trim()" flush>
          <template #actions>
            <IxPreviewChip />
          </template>

          <IxDataTable
            :columns="columns"
            :rows="rows"
            label="Incidents with severity, affected service, owner and opened time"
            :row-key="rowKey"
            :selected-key="selectedId"
            selectable
            density="tall"
            empty-label="0 incidents match"
            @update:selected-key="selectRow"
            @open="(row) => selectRow((row as Incident).id)"
          >
            <template #cell-status="{ row }">
              <span
                class="block size-2 rounded-full"
                :class="{
                  'bg-crit': incidentSeverityTone((row as Incident).severity) === 'crit' && (row as Incident).state !== 'resolved',
                  'bg-warn': incidentSeverityTone((row as Incident).severity) === 'warn' && (row as Incident).state !== 'resolved',
                  'bg-fg-off': (row as Incident).state === 'resolved' || incidentSeverityTone((row as Incident).severity) === 'neutral',
                }"
                :title="`${(row as Incident).severity} · ${INCIDENT_STATE_LABELS[(row as Incident).state]}`"
                role="img"
                :aria-label="`${(row as Incident).severity}, ${INCIDENT_STATE_LABELS[(row as Incident).state]}`"
              />
            </template>

            <template #cell-incident="{ row }">
              <span class="flex min-w-0 items-center gap-2">
                <span
                  class="truncate text-[0.8125rem] font-medium"
                  :class="(row as Incident).state === 'resolved' ? 'text-fg-2' : 'text-fg-1'"
                >{{ (row as Incident).title }}</span>
                <IxBadge :tone="incidentStateTone((row as Incident).state)">{{ INCIDENT_STATE_LABELS[(row as Incident).state] }}</IxBadge>
              </span>
            </template>

            <template #cell-severity="{ row }">
              <span class="inline-flex items-center gap-1.5">
                <IxBadge :tone="incidentSeverityTone((row as Incident).severity)">{{ (row as Incident).severity }}</IxBadge>
                <span class="text-[0.625rem] text-fg-3">{{ INCIDENT_BAND_LABELS[incidentSeverityBand((row as Incident).severity)] }}</span>
              </span>
            </template>

            <template #cell-affected="{ row }">
              <span class="block truncate text-xs text-fg-2">{{ incidentAffected(row as Incident).join(", ") }}</span>
            </template>

            <template #cell-owner="{ row }">
              <span v-if="(row as Incident).owner" class="truncate text-xs text-fg-2">{{ (row as Incident).owner }}</span>
              <span v-else class="text-xs text-fg-3">unassigned</span>
            </template>

            <template #cell-opened="{ row }">
              <span class="block font-mono text-xs whitespace-nowrap text-fg-3">{{ incidentOpenedLabel(row as Incident) }}</span>
            </template>
          </IxDataTable>
        </IxPanel>

        <IxPanel :title="selected ? selected.title : 'Timeline'" sub="timeline" :heading-level="3">
          <ol v-if="timeline.length" class="flex flex-col" aria-label="Incident timeline">
            <li
              v-for="event in timeline"
              :key="`${event.at}-${event.action}`"
              class="flex gap-3 border-t border-line-subtle py-2 first:border-t-0"
            >
              <span class="w-[3.75rem] shrink-0 font-mono text-[0.6875rem] text-fg-3" :title="event.stamp">{{ event.clock }}</span>
              <span class="min-w-0 text-xs leading-5 text-fg-2">{{ event.detail ?? event.action }}</span>
            </li>
          </ol>
          <p v-else class="text-xs leading-5 text-fg-3">No recorded event is in this incident.</p>
        </IxPanel>
      </div>

      <IxNotExposed
        label="Illustrative fixtures"
        reason="no operator route is served for this surface yet"
        source="design only"
      />
    </template>
  </div>
</template>
