<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue"
import { ArrowDownUp, Search } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKv, { type IxKvItem } from "@/components/ix/IxKv.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import { formatGovernClock, formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import {
  INCIDENT_SORT_LABELS,
  INCIDENT_SORT_KEYS,
  INCIDENT_STATE_LABELS,
  INCIDENT_VIEW_LABELS,
  INCIDENT_VIEWS,
  incidentById,
  type Incident,
  type IncidentListState,
  type IncidentSortKey,
  type IncidentView,
} from "@/lib/incident-preview"
import {
  INCIDENT_BAND_LABELS,
  incidentAffected,
  incidentFacets,
  incidentOpenedLabel,
  incidentRows,
  incidentSeverityBand,
  incidentSeverityTone,
  incidentStateTone,
  incidentStats,
  incidentTimeline,
  incidentWindow,
} from "@/lib/incident-view"
import { useIncidentPreview } from "@/lib/incident-content"

/**
 * Incidents (board 41), platform tier, preview.
 *
 * Board 41 draws a six-column header over rows that merge Affected and Owner into
 * one cell. This view keeps the six declared columns and renders six body cells —
 * the defect is corrected, not copied (plan §4). State rides in the Incident cell
 * as a word, severity keeps the fixture's own `SEV-n` vocabulary with a band word
 * beside it, and started/detected/resolved are a secondary line under Opened, so
 * the six cells carry everything the brief asks for without a seventh column.
 *
 * The incident codec in `incident-preview` owns the URL: search, view, severity,
 * state, owner, sort and the selected incident all round-trip.
 */
const props = defineProps<{ state: IncidentListState }>()
const emit = defineEmits<{ update: [state: IncidentListState] }>()

const preview = useIncidentPreview()

function update(patch: Partial<IncidentListState>): void {
  emit("update", { ...props.state, ...patch })
}

const data = computed(() => preview.data?.incidents ?? [])
const rows = computed(() => incidentRows(props.state))
const stats = computed(() => incidentStats(data.value))
const facets = computed(() => incidentFacets(props.state))
const observedAt = computed(() => preview.data?.observedAt ?? null)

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
  return rows.value.find((row) => row.id === active) ?? incidentById(active)
})
const timeline = computed(() => incidentTimeline(selected.value))

function windowLine(incident: Incident): string {
  const detected = `detected ${formatGovernClock(incident.detectedAt).slice(0, 5)}`
  if (!incident.resolvedAt) return detected
  return `${detected} · resolved ${formatGovernClock(incident.resolvedAt).slice(0, 5)}`
}

function windowRows(incident: Incident): IxKvItem[] {
  const window = incidentWindow(incident)
  return [
    { label: "Started", value: formatGovernStamp(window.started), mono: true },
    { label: "Detected", value: formatGovernStamp(window.detected), mono: true },
    {
      label: "Acknowledged",
      value: window.acknowledged ? formatGovernStamp(window.acknowledged) : "Not reported",
      mono: true,
      tone: window.acknowledged ? "default" : "muted",
    },
    {
      label: "Resolved",
      value: window.resolved ? formatGovernStamp(window.resolved) : "Not resolved",
      mono: true,
      tone: window.resolved ? "ok" : "muted",
    },
  ]
}

function select(incident: Incident): void {
  selectedId.value = incident.id
  update({ incident: incident.id })
}

let searchTimer: ReturnType<typeof setTimeout> | null = null
function onSearchInput(value: string): void {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => update({ search: value }), 150)
}

function onFacetToggle(field: string, value: string, selectedValue: boolean): void {
  if (field === "state") {
    const states = selectedValue
      ? [...props.state.states, value as IncidentListState["states"][number]]
      : props.state.states.filter((entry) => entry !== value)
    update({ states: [...new Set(states)] })
    return
  }
  if (field === "severity") {
    const severities = selectedValue
      ? [...props.state.severities, value as IncidentListState["severities"][number]]
      : props.state.severities.filter((entry) => entry !== value)
    update({ severities: [...new Set(severities)] })
    return
  }
  if (field === "owner") {
    const owners = selectedValue ? [...props.state.owners, value] : props.state.owners.filter((entry) => entry !== value)
    update({ owners: [...new Set(owners)] })
  }
}

function clearFilters(): void {
  update({ search: "", severities: [], states: [], owners: [] })
}

const unavailable = computed(() => preview.status === "unavailable")
const partial = computed(() => preview.status === "partial")
const authStatus = computed<401 | 403 | null>(() => null)

const viewTabs = INCIDENT_VIEWS
const sortValue = `${props.state.sort}:${props.state.direction}`

function onSort(value: string): void {
  const [sort, direction] = value.split(":") as [IncidentSortKey, "asc" | "desc"]
  update({ sort, direction })
}

const headerNotes = [
  {
    lead: "What this surface is.",
    body: "Incidents is a platform-tier preview. No incident response route is served, so every value is an illustrative fixture and the page issues no request.",
  },
  {
    lead: "Severity is the recorded value.",
    body: "SEV-1…SEV-4 are shown as recorded. The band word (major/minor/info) is a label for scanning, never a replacement for the recorded severity.",
  },
  {
    lead: "Timelines only contain recorded events.",
    body: "An event that is absent is absent. The timeline does not infer acknowledgements or mitigations from state.",
  },
]

function retry(): void {
  void preview.refresh()
}
</script>

<template>
  <div class="mx-auto flex w-full max-w-[120rem] min-w-0 flex-1 flex-col gap-4 pb-2">
    <ConsolePageHeader
      title="Incidents"
      state="illustrative"
      verdict="Platform-tier preview. No incident route is served; every value on this page is an illustrative fixture."
      contract="operator.incidents.read.v1 [needs backend]"
      scope="Platform · organization"
      range="Illustrative window"
      :coverage="observedAt ? `Fixture observed ${formatGovernStamp(observedAt)}` : 'Preview fixtures'"
      :notes="headerNotes"
    >
      <div class="text-sm text-fg-3">What is broken now, and who owns it?</div>
    </ConsolePageHeader>

    <IxVerdict
      v-if="authStatus === 401"
      tone="unavailable"
      eyebrow="Live operator read"
      title="An operator session is required to read incidents"
      body="Sign in with a session that can read this organization. No fixture rows are substituted."
      sign-in
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <IxVerdict
      v-else-if="authStatus === 403"
      tone="unavailable"
      eyebrow="Live operator read"
      title="This session cannot read incidents"
      body="The signed-in session lacks the incident read grant."
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <IxVerdict
      v-else-if="unavailable"
      tone="unavailable"
      eyebrow="Preview read"
      title="Incident list unavailable"
      :body="`${preview.reason ?? 'The incident fixture did not resolve.'} Showing nothing rather than stale rows. Your filters are kept.`"
      meta="operator.incidents.read.v1 · no route served · no request id (preview)"
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <IxVerdict
      v-else-if="partial"
      tone="attention"
      eyebrow="Degraded"
      :title="preview.reason ?? 'Incident data is partial'"
      body="Missing fields render as not exposed; no value is estimated."
    />

    <template v-else>
      <IxKpiRow label="Incident counters" wrap>
        <IxKpi label="Open" :value="formatGovernNumber(stats.open)" helper="not resolved" />
        <IxKpi label="Unacknowledged" :value="formatGovernNumber(stats.unacknowledged)" helper="no acknowledgement" />
        <IxKpi label="Major" :value="formatGovernNumber(stats.major)" helper="SEV-1 and SEV-2 open" />
        <IxKpi label="Affected services" :value="formatGovernNumber(stats.affectedSurfaces)" helper="distinct, open" />
        <IxKpi label="Resolved" :value="formatGovernNumber(stats.resolved)" helper="in the fixture" />
      </IxKpiRow>

      <div class="flex flex-wrap items-center gap-2">
        <label class="flex h-8 min-w-64 flex-1 items-center gap-2 rounded-lg border border-line-strong bg-surface px-2.5">
          <Search :size="15" :stroke-width="1.75" class="shrink-0 text-fg-3" aria-hidden="true" />
          <span class="sr-only">Search incidents</span>
          <input
            type="search"
            aria-label="Search incidents"
            class="min-w-0 flex-1 bg-transparent text-[0.84375rem] text-fg-1 placeholder:text-fg-3 focus:outline-none"
            placeholder="Filter incidents by title, owner, service…"
            :value="state.search"
            @input="onSearchInput(($event.target as HTMLInputElement).value)"
          >
        </label>

        <div class="inline-flex h-8 items-center gap-0.5 rounded-lg border border-line bg-surface p-0.5" role="group" aria-label="Incident view">
          <button
            v-for="view in viewTabs"
            :key="view"
            type="button"
            class="inline-flex h-7 items-center rounded-md px-2.5 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            :class="state.view === view ? 'bg-raised text-fg-1' : 'text-fg-3 hover:text-fg-1'"
            :aria-pressed="state.view === view"
            @click="update({ view: view as IncidentView })"
          >
            {{ INCIDENT_VIEW_LABELS[view] }}
          </button>
        </div>

        <label class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-surface px-2 text-xs text-fg-2">
          <ArrowDownUp :size="12" :stroke-width="1.9" aria-hidden="true" />
          <span class="sr-only">Sort incidents</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
            aria-label="Sort incidents"
            :value="sortValue"
            @change="onSort(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="key in INCIDENT_SORT_KEYS" :key="key" :value="`${key}:asc`">
              {{ INCIDENT_SORT_LABELS[key] }} ↑
            </option>
            <option v-for="key in INCIDENT_SORT_KEYS" :key="`${key}:desc`" :value="`${key}:desc`">
              {{ INCIDENT_SORT_LABELS[key] }} ↓
            </option>
          </select>
        </label>
      </div>

      <div class="grid min-w-0 items-start gap-4 lg:grid-cols-[300px_minmax(0,1.35fr)_minmax(0,1fr)]">
        <IxFacetPanel
          class="min-w-0"
          :facets="facets"
          :local-count="data.length"
          local-note="Filtered locally · illustrative fixture"
          @toggle="onFacetToggle"
          @clear="clearFilters"
        />

        <IxPanel title="Incidents" :sub="`${stats.open} open`" flush class="min-w-0">
          <template #actions>
            <IxChip mono dashed>Preview · fixtures</IxChip>
          </template>

          <div v-if="rows.length === 0" class="p-4">
            <div class="rounded-lg border border-line-subtle bg-surface px-4 py-6" role="status">
              <h3 class="text-sm font-semibold text-fg-1">No incidents match these filters</h3>
              <p class="mt-1 max-w-prose text-xs leading-5 text-fg-2">
                The search and facets exclude every recorded incident. Clear the filters to see the full list.
              </p>
              <button type="button" class="ix-button-secondary mt-3 h-8 px-3 text-xs" @click="clearFilters">
                Clear filters
              </button>
            </div>
          </div>

          <div v-else class="min-w-0 overflow-x-auto" role="region" aria-label="Incidents table" tabindex="0">
            <table class="w-full min-w-[48rem] border-collapse text-[0.84375rem]" aria-label="Incidents">
              <caption class="sr-only">
                Incidents with severity, state, affected service, owner and opened time. Severity is the recorded
                SEV-n; the band word is a scanning label.
              </caption>
              <thead>
                <tr class="border-b border-line">
                  <th scope="col" class="h-8 w-6 px-3"><span class="sr-only">Status</span></th>
                  <th scope="col" class="h-8 px-3 text-left text-xs font-medium text-fg-3">Incident</th>
                  <th scope="col" class="h-8 w-[6.5rem] px-3 text-left text-xs font-medium text-fg-3">Severity</th>
                  <th scope="col" class="h-8 w-[8rem] px-3 text-left text-xs font-medium text-fg-3">Affected</th>
                  <th scope="col" class="h-8 w-[7.5rem] px-3 text-left text-xs font-medium text-fg-3">Owner</th>
                  <th scope="col" class="h-8 w-[12rem] px-3 text-left text-xs font-medium text-fg-3">Opened</th>
                </tr>
              </thead>
              <tbody>
                <template v-if="preview.pending">
                  <tr v-for="index in 6" :key="`skeleton-${index}`" aria-hidden="true" class="border-b border-line-subtle">
                    <td colspan="6" class="px-3 py-3">
                      <span class="block h-3 w-1/3 animate-pulse rounded bg-raised" />
                      <span class="mt-1.5 block h-2.5 w-1/5 animate-pulse rounded bg-raised" />
                    </td>
                  </tr>
                </template>
                <tr
                  v-for="incident in preview.pending ? [] : rows"
                  :key="incident.id"
                  :aria-label="`Open ${incident.title}`"
                  :data-selected="selectedId === incident.id ? 'true' : undefined"
                  class="cursor-pointer border-b border-line-subtle transition-colors last:border-b-0 hover:bg-raised/40 data-[selected=true]:bg-raised"
                  @click="select(incident)"
                >
                  <td class="px-3 py-2">
                    <span
                      class="block size-2 rounded-full"
                      :class="{
                        'bg-crit': incidentSeverityTone(incident.severity) === 'crit' && incident.state !== 'resolved',
                        'bg-warn': incidentSeverityTone(incident.severity) === 'warn' && incident.state !== 'resolved',
                        'bg-fg-off': incident.state === 'resolved' || incidentSeverityTone(incident.severity) === 'neutral',
                      }"
                      :title="`${incident.severity} · ${INCIDENT_STATE_LABELS[incident.state]}`"
                      role="img"
                      :aria-label="`${incident.severity}, ${INCIDENT_STATE_LABELS[incident.state]}`"
                    />
                  </td>
                  <td class="px-3 py-2">
                    <span class="flex min-w-0 items-center gap-2">
                      <span class="truncate text-[0.8125rem] font-medium" :class="incident.state === 'resolved' ? 'text-fg-2' : 'text-fg-1'">
                        {{ incident.title }}
                      </span>
                      <IxBadge :tone="incidentStateTone(incident.state)">{{ INCIDENT_STATE_LABELS[incident.state] }}</IxBadge>
                    </span>
                    <span class="mt-0.5 block truncate text-[0.625rem] text-fg-3">
                      {{ incident.id }} · {{ incident.impactSummary }}
                    </span>
                  </td>
                  <td class="px-3 py-2">
                    <span class="inline-flex items-center gap-1.5">
                      <IxBadge :tone="incidentSeverityTone(incident.severity)">{{ incident.severity }}</IxBadge>
                      <span class="text-[0.625rem] text-fg-3">{{ INCIDENT_BAND_LABELS[incidentSeverityBand(incident.severity)] }}</span>
                    </span>
                  </td>
                  <td class="px-3 py-2">
                    <span class="block truncate text-xs text-fg-2">{{ incidentAffected(incident).join(", ") }}</span>
                  </td>
                  <td class="px-3 py-2">
                    <span v-if="incident.owner" class="truncate text-xs text-fg-2">{{ incident.owner }}</span>
                    <span v-else class="text-xs text-warn">unassigned</span>
                  </td>
                  <td class="px-3 py-2">
                    <span class="block font-mono text-xs whitespace-nowrap text-fg-3">{{ incidentOpenedLabel(incident) }}</span>
                    <span
                      class="mt-0.5 block truncate text-[0.625rem] text-fg-3"
                      :title="`${formatGovernStamp(incident.startedAt)} → ${incident.resolvedAt ? formatGovernStamp(incident.resolvedAt) : 'not resolved'}`"
                    >
                      {{ windowLine(incident) }}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </IxPanel>

        <IxPanel
          :title="selected ? selected.title : 'Timeline'"
          sub="timeline"
          :heading-level="3"
          class="min-w-0"
        >
          <template #actions>
            <IxChip mono dashed>Preview · fixtures</IxChip>
          </template>

          <template v-if="selected">
            <IxKv class="mb-3" :items="windowRows(selected)" label="Incident window" />

            <ol v-if="timeline.length" class="flex flex-col" aria-label="Incident timeline">
              <li
                v-for="event in timeline"
                :key="`${event.at}-${event.action}`"
                class="flex gap-3 border-t border-line-subtle py-2 first:border-t-0"
              >
                <span class="w-10 shrink-0 font-mono text-[0.6875rem] text-fg-3" :title="event.stamp">{{ event.clock }}</span>
                <span class="min-w-0">
                  <span class="block text-xs font-medium text-fg-1">{{ event.action }}</span>
                  <span v-if="event.detail" class="mt-0.5 block text-xs leading-5 text-fg-2">{{ event.detail }}</span>
                  <span class="mt-0.5 block text-[0.625rem] text-fg-3">{{ event.actor }}</span>
                </span>
              </li>
            </ol>
            <p v-else class="text-xs leading-5 text-fg-3">No timeline event was recorded for this incident.</p>

            <div v-if="selected.affectedSessions === null || selected.affectedRuns === null" class="mt-3">
              <IxNotExposed
                label="Affected counts"
                reason="the incident fixture records no affected session or run count for this row"
                source="operator.incidents.read.v1.impact"
              />
            </div>
          </template>
          <p v-else class="text-xs leading-5 text-fg-3">Select an incident to read its timeline.</p>
        </IxPanel>
      </div>

      <IxNotExposed
        label="Live incident feed"
        reason="no operator route is served for this surface yet"
        source="operator.incidents.read.v1"
      />
    </template>
  </div>
</template>
