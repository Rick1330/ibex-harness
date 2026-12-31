<script setup lang="ts">
import { computed, ref } from "vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import GovernTabBar from "@/components/console/govern/primitives/GovernTabBar.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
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
  policyRuleDetailHref,
  type PolicyListStateV2,
  type PolicyTab,
} from "@/lib/govern-query"
import { policyChangeFeed, policyDecisionsSince, policySnapshotById, policySnapshots } from "@/lib/policy-preview"
import { GOVERN_NOW } from "@/lib/govern-format"
import {
  clearPolicyToken,
  policyCatalogueRows,
  policyDefinitionFilter,
  policyDefinitionRows,
  policyQueryFromText,
  policyQueryTokens,
} from "@/lib/policy-view"
import { usePolicyPreview } from "@/lib/policy-content"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"

/**
 * The Policies index (board 33).
 *
 * The surface is a preview: `useSurfaceData` hands back labelled fixtures and the
 * page makes no request. Board 33 draws the header, the query bar, the policy
 * catalogue and the two side panels: the snapshot in force for one session and
 * the diff that produced it.
 *
 * The tab row and the per-rule table are not on the board; they are kept because
 * the frozen browser suite drives them (`Policy views` → Rules in force,
 * Decisions, Snapshots, Changes, and a row named after a rule). Everything the
 * board does not draw and the suite does not pin — the facet panel, the header
 * actions, the shortcut footer — is gone.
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
const catalogue = computed(() => policyCatalogueRows(snapshot.value.id))

const selectedCatalogueId = ref<string | null>(catalogue.value[0]?.id ?? null)
function selectCatalogue(id: string): void {
  selectedCatalogueId.value = id
}

function ruleDetailHref(ruleId: string): string {
  const href = policyRuleDetailHref(ruleId, { tab: "overview", snapshot: snapshot.value.id, rev: null })
  return `${href}${href.includes("?") ? "&" : "?"}return=${encodeURIComponent(props.returnTo)}`
}

function openRule(ruleId: string): void {
  void navigateTo(ruleDetailHref(ruleId))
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

function clearFilters(): void {
  update({ q: "", effect: "all", mode: "all", area: "all", changed: false })
}

const unavailable = computed(() => preview.status === "unavailable")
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
      v-if="unavailable"
      tone="unavailable"
      eyebrow="Preview read"
      title="Policies unavailable"
      :body="`${preview.reason ?? 'The policy fixture did not resolve.'} Showing nothing rather than stale rows.`"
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
          label="Policies"
          placeholder="Filter by policy, agent, version…"
          @submit="onQuerySubmit"
          @remove="onQueryRemove"
        >
          <template #actions>
            <IxChip as="button" :active="false" title="Focus the filter input (F)" @click="focusSearch">
              Filters <kbd class="font-mono">F</kbd>
            </IxChip>
          </template>
        </IxQueryBar>

        <div class="grid min-w-0 items-start gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <div class="flex min-w-0 flex-col gap-4">
            <IxPanel title="Policy catalogue" :sub="`${catalogue.length} active`" flush>
              <template #actions>
                <IxChip mono dashed>Preview · fixtures</IxChip>
              </template>
              <PolicyCatalogueTable
                :rows="catalogue"
                :selected-id="selectedCatalogueId"
                :snapshot-id="snapshot.id"
                :return-to="returnTo"
                :loading="preview.pending"
                @select="selectCatalogue"
              />
            </IxPanel>

            <IxPanel title="Rules in force" :sub="`${filteredRows.length} of ${allRows.length} rules`" flush>
              <PolicyRulesTable
                v-if="filteredRows.length > 0 || preview.pending"
                :rows="filteredRows"
                :snapshot-id="snapshot.id"
                :return-to="returnTo"
                :loading="preview.pending"
                @select="openRule"
              />
              <div v-else class="p-4">
                <div class="rounded-lg border border-line-subtle bg-surface px-4 py-6" role="status">
                  <h3 class="text-sm font-semibold text-fg-1">No policies match these filters</h3>
                  <button type="button" class="ix-button-secondary mt-3 h-8 px-3 text-xs" @click="clearFilters">
                    Clear filters
                  </button>
                </div>
              </div>
            </IxPanel>
          </div>

          <PolicyPreviewPanel v-if="preview.data" :data="preview.data" class="min-w-0" />
        </div>
      </template>

      <div v-else-if="state.tab === 'decisions'" class="min-w-0">
        <PolicyDecisionsTab :state="state" :snapshot-id="snapshot.id" @update="update" />
      </div>
      <PolicySnapshotsTab v-else-if="state.tab === 'snapshots'" />
      <PolicyChangesTab v-else />

      <IxNotExposed
        label="Illustrative fixtures"
        reason="no operator route is served for this surface yet"
        source="design only"
      />
    </template>

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>
