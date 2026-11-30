<script setup lang="ts">
import { computed, ref } from "vue"
import { Copy, GitCompareArrows, Workflow } from "@lucide/vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import GovernTabBar from "@/components/console/govern/primitives/GovernTabBar.vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import PolicyCatalogueTable from "./PolicyCatalogueTable.vue"
import PolicyChangesTab from "./PolicyChangesTab.vue"
import PolicyDecisionsTab from "./PolicyDecisionsTab.vue"
import PolicyListHeader from "./PolicyListHeader.vue"
import PolicyPreviewPanel from "./PolicyPreviewPanel.vue"
import PolicyRulesTable from "./PolicyRulesTable.vue"
import PolicySnapshotBar from "./PolicySnapshotBar.vue"
import PolicySnapshotsTab from "./PolicySnapshotsTab.vue"
import {
  POLICY_COMPARE_DEFAULT,
  POLICY_TAB_LABELS,
  policyCompareHref,
  policyListHrefV2,
  type PolicyListStateV2,
  type PolicyTab,
} from "@/lib/govern-query"
import { policyChangeFeed, policyDecisionsSince, policySnapshotById, policySnapshots } from "@/lib/policy-preview"
import { GOVERN_NOW, formatGovernNumber } from "@/lib/govern-format"
import {
  buildPolicyFacets,
  clearPolicyToken,
  policyCatalogueRows,
  policyDefinitionFilter,
  policyDefinitionRows,
  policyDefinitionStats,
  policyQueryFromText,
  policyQueryTokens,
} from "@/lib/policy-view"
import { usePolicyPreview } from "@/lib/policy-content"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"

/**
 * The Policies index (board 33).
 *
 * The surface is a preview: `useSurfaceData` hands back labelled fixtures and the
 * page makes no request. The list is the board's catalogue (Policy, Scope,
 * Version, Agents bound, Changed, State) followed by the rule revisions that
 * carry it. Facets and the query bar edit the same URL state the codec in
 * `govern-query` parses, so a copied link reproduces the filters.
 *
 * States: a failed read renders the verdict and no rows; a zero-result filter
 * renders the board 05 empty copy; the live-only branches (401/403, unavailable)
 * are present because the same view becomes live when a route is served.
 */
const props = defineProps<{
  state: PolicyListStateV2
  returnTo: string
}>()

const emit = defineEmits<{ update: [state: PolicyListStateV2] }>()

function update(patch: Partial<PolicyListStateV2>): void {
  emit("update", { ...props.state, ...patch })
}

const preview = usePolicyPreview()

const snapshot = computed(() => policySnapshotById(props.state.snapshot) ?? policySnapshots[0]!)
const allRows = computed(() => policyDefinitionRows(snapshot.value.id))
const filteredRows = computed(() => {
  const filter = policyDefinitionFilter(props.state)
  const query = filter.q.trim().toLowerCase()
  return allRows.value.filter((row) => {
    if (filter.changed && !row.changed) return false
    if (filter.effect !== "all" && row.effect !== filter.effect) return false
    if (filter.mode !== "all" && row.state !== filter.mode) return false
    if (filter.area !== "all" && row.area !== filter.area) return false
    if (!query) return true
    return [row.id, row.label, row.description, row.summary, row.area, row.revision.condition].some((value) =>
      value.toLowerCase().includes(query),
    )
  })
})
const catalogue = computed(() => policyCatalogueRows())
const facets = computed(() => buildPolicyFacets(allRows.value, policyDefinitionFilter(props.state)))
const stats = computed(() => policyDefinitionStats(allRows.value))
const catalogueStats = computed(() => ({
  policies: catalogue.value.length,
  enforced: catalogue.value.filter((row) => row.state === "enforced").length,
  auditOnly: catalogue.value.filter((row) => row.state === "audit only").length,
  agentsBound: catalogue.value.reduce((max, row) => Math.max(max, row.agentsBound), 0),
  changed: catalogue.value.filter((row) => row.changed).length,
}))

const selectedCatalogueId = ref<string | null>(catalogue.value[0]?.id ?? null)
function selectCatalogue(id: string): void {
  selectedCatalogueId.value = id
}

const decisionWindowMs = computed(() => (props.state.range === "30d" ? 30 : 7) * 86_400_000)
const decisionCount = computed(
  () => policyDecisionsSince(new Date(GOVERN_NOW - decisionWindowMs.value).toISOString(), snapshot.value.id).length,
)
const changeCount = computed(() => policyChangeFeed().length)

const tabs = computed(() => [
  { id: "rules", label: `${POLICY_TAB_LABELS.rules} (${allRows.value.length})` },
  { id: "decisions", label: `Decisions (${props.state.range})` },
  { id: "snapshots", label: `${POLICY_TAB_LABELS.snapshots} (${policySnapshots.length})` },
  { id: "changes", label: POLICY_TAB_LABELS.changes },
])

const badges = computed<Record<string, string>>(() => ({
  decisions: String(decisionCount.value),
  changes: String(changeCount.value),
}))

function selectTab(id: string): void {
  update({ tab: id as PolicyTab })
}

const tokens = computed(() => policyQueryTokens(props.state))

function onQuerySubmit(text: string): void {
  emit("update", policyQueryFromText(props.state, text))
}

function onQueryRemove(index: number): void {
  emit("update", clearPolicyToken(props.state, index))
}

function applyFacet(field: string, value: string, selected: boolean): void {
  if (field === "effect") update({ effect: selected ? (value as PolicyListStateV2["effect"]) : "all" })
  else if (field === "mode") update({ mode: selected ? (value as PolicyListStateV2["mode"]) : "all" })
  else if (field === "area") update({ area: selected ? (value as PolicyListStateV2["area"]) : "all" })
}

function clearFilters(): void {
  update({ q: "", effect: "all", mode: "all", area: "all", changed: false })
}

const unavailable = computed(() => preview.status === "unavailable")
const authStatus = computed<401 | 403 | null>(() => null)
const partial = computed(() => preview.status === "partial")

const header = ref<InstanceType<typeof PolicyListHeader> | null>(null)
const queryBar = ref<InstanceType<typeof IxQueryBar> | null>(null)

function focusSearch(): void {
  queryBar.value?.focus()
}

function copyCurrentLink(): void {
  if (!import.meta.client) return
  void navigator.clipboard.writeText(`${window.location.origin}${policyListHrefV2(props.state)}`)
}

const { helpOpen } = useGovernShortcuts({
  onSearch: focusSearch,
  keys: {
    c: () => void navigateTo(policyCompareHref({ ...POLICY_COMPARE_DEFAULT, to: snapshot.value.id })),
    y: copyCurrentLink,
  },
})

const shortcutGroups = [
  {
    title: "Move",
    rows: [
      { keys: "j / k", label: "Next / previous row" },
      { keys: "Enter", label: "Open the selected row" },
      { keys: "/", label: "Focus search" },
      { keys: "Esc", label: "Clear selection or search" },
    ],
  },
  {
    title: "This page",
    rows: [
      { keys: "c", label: "Compare snapshots" },
      { keys: "y", label: "Copy link to this view" },
      { keys: "g p", label: "Go to policies" },
      { keys: "?", label: "Show this sheet" },
    ],
  },
]

function retry(): void {
  void preview.refresh()
}
</script>

<template>
  <div class="mx-auto flex w-full max-w-[110rem] min-w-0 flex-1 flex-col gap-3 pb-2">
    <PolicyListHeader ref="header" :snapshot="snapshot" :rule-count="allRows.length" />

    <PolicySnapshotBar
      :snapshot="snapshot"
      :snapshots="policySnapshots"
      @update:snapshot="update({ snapshot: $event })"
    />

    <IxVerdict
      v-if="authStatus === 401"
      tone="unavailable"
      eyebrow="Live operator read"
      title="An operator session is required to read policies"
      body="Sign in with a session that can read this organization. No fixture rows are substituted."
      sign-in
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="retry">Retry</button>
      </template>
    </IxVerdict>

    <IxVerdict
      v-else-if="authStatus === 403"
      tone="unavailable"
      eyebrow="Live operator read"
      title="This session cannot read the policy catalogue"
      body="The signed-in session lacks the policy read grant. Signing in again does not grant it; an owner has to change the role."
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="retry">Retry</button>
      </template>
    </IxVerdict>

    <IxVerdict
      v-else-if="unavailable"
      tone="unavailable"
      eyebrow="Preview read"
      title="Policy catalogue unavailable"
      :body="`${preview.reason ?? 'The policy fixture did not resolve.'} Showing nothing rather than stale rows. Your filters are kept.`"
      meta="operator.policies.read.v1 · no route served · no request id (preview)"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="retry">Retry</button>
      </template>
    </IxVerdict>

    <IxVerdict
      v-else-if="partial"
      tone="attention"
      eyebrow="Degraded"
      :title="preview.reason ?? 'Policy data is partial'"
      body="Rows missing a decision join show Not reported; no count is estimated."
    />

    <template v-else>
      <IxKpiRow label="Policy counters" wrap>
        <IxKpi label="Policies" :value="formatGovernNumber(catalogueStats.policies)" helper="in this snapshot" />
        <IxKpi label="Enforced" :value="formatGovernNumber(catalogueStats.enforced)" helper="applied at runtime" />
        <IxKpi label="Audit only" :value="formatGovernNumber(catalogueStats.auditOnly)" helper="recorded, not applied" />
        <IxKpi label="Agents bound" :value="formatGovernNumber(catalogueStats.agentsBound)" helper="per policy in the fixture" />
        <IxKpi label="Changed" :value="formatGovernNumber(catalogueStats.changed)" helper="since the previous snapshot" />
      </IxKpiRow>

      <GovernTabBar
        :tabs="tabs"
        :model-value="state.tab"
        :badges="badges"
        aria-label="Policy views"
        @update:model-value="selectTab"
      />

      <template v-if="state.tab === 'rules'">
        <IxQueryBar
          ref="queryBar"
          :tokens="tokens"
          :text="state.q"
          label="Filter policy rules"
          placeholder="Filter by policy, agent, version…   e.g. effect:deny"
          @submit="onQuerySubmit"
          @remove="onQueryRemove"
        >
          <template #actions>
            <button
              type="button"
              class="ix-button-secondary h-7 px-2.5 text-xs"
              :aria-pressed="state.changed"
              @click="update({ changed: !state.changed })"
            >
              Changed in snapshot
              <span class="ml-1 font-mono text-[0.625rem] tabular-nums">{{ stats.changed }}</span>
            </button>
            <NuxtLink :to="policyCompareHref({ ...POLICY_COMPARE_DEFAULT, to: snapshot.id })" class="ix-button-secondary h-7 px-2.5 text-xs">
              <GitCompareArrows :size="12" :stroke-width="1.9" aria-hidden="true" />
              Compare
            </NuxtLink>
            <NuxtLink to="/policies/resolve" class="ix-button-secondary h-7 px-2.5 text-xs">
              <Workflow :size="12" :stroke-width="1.9" aria-hidden="true" />
              Resolve
            </NuxtLink>
          </template>
        </IxQueryBar>

        <div class="grid min-w-0 items-start gap-4 lg:grid-cols-[300px_minmax(0,1fr)] 2xl:grid-cols-[300px_minmax(0,1fr)_390px]">
          <IxFacetPanel
            class="min-w-0"
            :facets="facets"
            :local-count="allRows.length"
            local-note="Filtered locally · illustrative fixture"
            @toggle="applyFacet"
            @clear="clearFilters"
          />

          <div class="flex min-w-0 flex-col gap-4">
            <IxPanel title="Policy catalogue" :sub="`${catalogue.length} active`" flush>
              <template #actions>
                <IxChip mono dashed>Preview · fixtures</IxChip>
              </template>
              <PolicyCatalogueTable :rows="catalogue" :selected-id="selectedCatalogueId" :loading="preview.pending" @select="selectCatalogue" />
            </IxPanel>

            <IxPanel title="Rules in force" :sub="`${filteredRows.length} of ${allRows.length} rules`" flush>
              <PolicyRulesTable
                v-if="filteredRows.length > 0 || preview.pending"
                :rows="filteredRows"
                :snapshot-id="snapshot.id"
                :return-to="returnTo"
                :loading="preview.pending"
              />
              <div v-else class="p-4">
                <div class="rounded-lg border border-line-subtle bg-surface px-4 py-6" role="status">
                  <h3 class="text-sm font-semibold text-fg-1">No policies match these filters</h3>
                  <p class="mt-1 max-w-prose text-xs leading-5 text-fg-2">
                    The search and facets exclude every rule in {{ snapshot.id }}. Clear the filters to see all rules
                    in force.
                  </p>
                  <button type="button" class="ix-button-secondary mt-3 h-8 px-3 text-xs" @click="clearFilters">
                    Clear filters
                  </button>
                </div>
              </div>
            </IxPanel>
          </div>

          <PolicyPreviewPanel v-if="preview.data" :data="preview.data" class="min-w-0 lg:col-span-2 2xl:col-span-1" />
        </div>
      </template>

      <div v-else-if="state.tab === 'decisions'" class="min-w-0">
        <PolicyDecisionsTab :state="state" :snapshot-id="snapshot.id" @update="update" />
      </div>
      <PolicySnapshotsTab v-else-if="state.tab === 'snapshots'" />
      <PolicyChangesTab v-else />

      <IxNotExposed
        label="Live policy feed"
        reason="no operator route is served for this surface yet"
        source="operator.policies.read.v1"
      />

      <p class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.6875rem] leading-4 text-fg-3">
        <span class="inline-flex items-center gap-1">
          <Copy :size="10" :stroke-width="1.8" aria-hidden="true" /> Press c to compare, y to copy this view, ? for
          shortcuts.
        </span>
        <span class="ml-auto font-mono">READ-ONLY</span>
      </p>
    </template>

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>
