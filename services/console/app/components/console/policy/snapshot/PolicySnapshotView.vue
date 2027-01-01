<script setup lang="ts">
import { computed, ref } from "vue"
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  GitCompareArrows,
  Info,
  Plus,
  Radio,
} from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import GovernCaveat from "@/components/console/govern/primitives/GovernCaveat.vue"
import GovernCopyId from "@/components/console/govern/primitives/GovernCopyId.vue"
import GovernDecisionPill from "@/components/console/govern/primitives/GovernDecisionPill.vue"
import GovernEffectTag from "@/components/console/govern/primitives/GovernEffectTag.vue"
import GovernEmptyValue from "@/components/console/govern/primitives/GovernEmptyValue.vue"
import GovernHashTag from "@/components/console/govern/primitives/GovernHashTag.vue"
import GovernImpactPlan from "@/components/console/govern/primitives/GovernImpactPlan.vue"
import GovernLockedAction from "@/components/console/govern/primitives/GovernLockedAction.vue"
import GovernModeTag from "@/components/console/govern/primitives/GovernModeTag.vue"
import GovernStatTile from "@/components/console/govern/primitives/GovernStatTile.vue"
import GovernTabBar from "@/components/console/govern/primitives/GovernTabBar.vue"
import PolicyLifecycleStepper from "./PolicyLifecycleStepper.vue"
import { formatGovernDuration, formatGovernNumber, formatGovernPercent, formatGovernRelative, formatGovernShortDate, formatGovernStamp, GOVERN_NOW } from "@/lib/govern-format"
import {
  policyImpact,
  policyProvenance,
  policyRawSnapshot,
  policyRulesForSnapshot,
  policySnapshotChangeSummary,
  policySnapshotJson,
  policySnapshotLifecycle,
  policySnapshotRuns,
  policySnapshotState,
  policySnapshots,
  type PolicyRuleView,
  type PolicyRunDecision,
  type PolicySnapshot,
} from "@/lib/policy-preview"
import {
  POLICY_SNAPSHOT_TAB_LABELS,
  policyCompareHref,
  policyRuleDetailHref,
  policySnapshotHref,
  type PolicySnapshotDetailState,
  type PolicySnapshotTab,
} from "@/lib/govern-query"

const props = defineProps<{
  snapshot: PolicySnapshot
  state: PolicySnapshotDetailState
  returnTo: string
}>()

const emit = defineEmits<{ update: [state: PolicySnapshotDetailState] }>()

function selectTab(tab: PolicySnapshotTab): void {
  emit("update", { ...props.state, tab })
}

const index = computed(() => policySnapshots.findIndex((entry) => entry.id === props.snapshot.id))
const newer = computed(() => (index.value > 0 ? policySnapshots[index.value - 1]! : null))
const older = computed(() => (index.value >= 0 ? policySnapshots[index.value + 1] ?? null : null))

const stateLabel = computed(() => policySnapshotState(props.snapshot.id))
const changes = computed(() => policySnapshotChangeSummary(props.snapshot.id))
const rules = computed(() => policyRulesForSnapshot(props.snapshot.id))
const modeCounts = computed(() => ({
  enforced: rules.value.filter((entry) => entry.revision.mode === "enforced").length,
  advisory: rules.value.filter((entry) => entry.revision.mode === "advisory").length,
}))
const lifecycle = computed(() => policySnapshotLifecycle(props.snapshot.id))
const impact = computed(() => policyImpact(props.snapshot.id))
const provenance = computed(() => policyProvenance(props.snapshot.id))
const runs = computed(() =>
  policySnapshotRuns(props.snapshot.id).sort((left, right) => Date.parse(right.at) - Date.parse(left.at)),
)
const raw = computed(() => JSON.stringify(policySnapshotJson(props.snapshot.id), null, 2))

const tabs = [
  { id: "overview", label: POLICY_SNAPSHOT_TAB_LABELS.overview },
  { id: "rules", label: POLICY_SNAPSHOT_TAB_LABELS.rules },
  { id: "impact", label: POLICY_SNAPSHOT_TAB_LABELS.impact },
  { id: "runs", label: POLICY_SNAPSHOT_TAB_LABELS.runs },
  { id: "raw", label: POLICY_SNAPSHOT_TAB_LABELS.raw },
]

const compareHref = computed(() =>
  props.snapshot.previousId
    ? policyCompareHref({ from: props.snapshot.previousId, to: props.snapshot.id, hideUnchanged: false })
    : null,
)

const copied = ref(false)

async function copyRaw(): Promise<void> {
  if (!import.meta.client) return
  try {
    await navigator.clipboard.writeText(raw.value)
    copied.value = true
    setTimeout(() => {
      copied.value = false
    }, 1_600)
  } catch {
    copied.value = false
  }
}

function ruleHref(ruleId: string): string {
  const href = policyRuleDetailHref(ruleId, { tab: "overview", snapshot: props.snapshot.id, rev: null })
  return `${href}?return=${encodeURIComponent(props.returnTo)}`
}

const ruleColumns: IxTableColumn<never>[] = [
  { key: "rule", header: "Rule", width: "14rem", value: (row) => (row as PolicyRuleView).label },
  { key: "area", header: "Area", width: "6rem", value: (row) => (row as PolicyRuleView).area },
  { key: "effect", header: "Effect", width: "8rem", value: (row) => (row as PolicyRuleView).revision.effect },
  { key: "mode", header: "Mode", width: "7rem", value: (row) => (row as PolicyRuleView).revision.mode },
  {
    key: "fired",
    header: "Fired 7d",
    width: "8rem",
    align: "right",
    value: (row) => {
      const fired = (row as PolicyRuleView).fired
      return fired === null ? undefined : formatGovernNumber(fired)
    },
  },
  { key: "open", header: "Open", width: "2.5rem", srOnlyHeader: true },
]

function ruleKey(row: never): string {
  return (row as PolicyRuleView).id
}

function ruleFiredCount(rule: PolicyRuleView): string {
  return formatGovernNumber(rule.fired ?? 0)
}

const snapshotRunColumns: IxTableColumn<never>[] = [
  { key: "time", header: "Time", width: "8rem", value: (row) => formatGovernRelative((row as PolicyRunDecision).at, GOVERN_NOW) },
  { key: "run", header: "Run", width: "10rem", value: (row) => (row as PolicyRunDecision).runId },
  { key: "agent", header: "Agent", width: "10rem", value: (row) => (row as PolicyRunDecision).agent },
  {
    key: "rule",
    header: "Rule",
    width: "11rem",
    value: (row) => {
      const run = row as PolicyRunDecision
      return `${run.ruleId}@${run.ruleRevision}`
    },
  },
  { key: "decision", header: "Decision", width: "8rem", value: (row) => (row as PolicyRunDecision).decision },
  {
    key: "provenance",
    header: "Provenance",
    width: "7rem",
    value: (row) => ((row as PolicyRunDecision).provenance === "partial" ? "Partial" : "Complete"),
  },
]

function snapshotRunKey(row: never): string {
  const run = row as PolicyRunDecision
  return run.runId + run.ruleId
}
</script>

<template>
  <div class="mx-auto flex w-full max-w-[100rem] min-w-0 flex-1 flex-col gap-3 pb-2">
    <ConsolePageHeader
      :title="snapshot.id"
      state="illustrative"
      title-mono
      :verdict="`Snapshot ${snapshot.id} is shown as published.`"
      contract="operator.policies.snapshots.v1"
      scope="org_demo_42 · workspace ws_42"
      :range="`${formatGovernShortDate(snapshot.effectiveFrom)} · ${snapshot.id}`"
      coverage="Preview fixtures · no policy read model connected"
      phase="D5 · Phase B2"
      claim="No enforcement, audit, or billing claim."
    >
      <template #back>
        <div class="mb-1 flex items-center justify-between gap-3">
          <NuxtLink :to="returnTo" class="inline-flex items-center gap-1.5 rounded text-xs text-fg-3 transition-colors hover:text-fg-1">
            <ChevronLeft :size="13" :stroke-width="1.9" aria-hidden="true" />
            Back to policies
          </NuxtLink>
          <div class="flex items-center gap-0.5">
            <NuxtLink
              v-if="newer"
              :to="policySnapshotHref(newer.id)"
              class="inline-flex h-7 items-center gap-1 rounded px-1.5 text-[0.6875rem] text-fg-3 hover:bg-raised hover:text-fg-1"
              :aria-label="`Newer snapshot ${newer.id}`"
            >
              <ChevronLeft :size="12" :stroke-width="2" aria-hidden="true" /> Newer
            </NuxtLink>
            <NuxtLink
              v-if="older"
              :to="policySnapshotHref(older.id)"
              class="inline-flex h-7 items-center gap-1 rounded px-1.5 text-[0.6875rem] text-fg-3 hover:bg-raised hover:text-fg-1"
              :aria-label="`Older snapshot ${older.id}`"
            >
              Older <ChevronRight :size="12" :stroke-width="2" aria-hidden="true" />
            </NuxtLink>
          </div>
        </div>
      </template>

      <div class="flex min-w-0 flex-col">
        <div class="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <span
            class="inline-flex h-5.5 items-center gap-1 rounded-full border px-2 text-xs leading-none font-medium"
            :class="stateLabel === 'live' ? 'border-transparent bg-transparent text-ok' : 'border-line bg-raised text-fg-2'"
          >
            <Radio :size="10" :stroke-width="2.2" aria-hidden="true" />
            {{ stateLabel === "live" ? "Live" : "Superseded" }}
          </span>
          <GovernCopyId :id="snapshot.id" label="Snapshot ID" icon-only />
          <GovernHashTag :hash="snapshot.digest" label="snapshot digest" />
        </div>
        <p class="mt-1 mb-0 max-w-3xl text-sm leading-5 text-fg-2">{{ snapshot.message }}</p>
        <p class="mt-1.5 mb-0 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-fg-3">
          <span>Effective {{ formatGovernStamp(snapshot.effectiveFrom) }}</span>
          <span aria-hidden="true">·</span>
          <span>Published {{ formatGovernStamp(snapshot.publishedAt) }} by {{ snapshot.publishedBy }}</span>
          <span aria-hidden="true">·</span>
          <span class="font-mono">{{ rules.length }} rules</span>
        </p>
        <p v-if="snapshot.metadataNote" class="mt-2 mb-0 inline-flex items-start gap-1.5 self-start rounded-md border border-line-subtle bg-surface-2 px-2 py-1 text-xs leading-5 text-fg-2">
          <Info :size="12" :stroke-width="1.9" class="mt-1 shrink-0 text-fg-3" aria-hidden="true" />
          <span class="text-fg-2">{{ snapshot.metadataNote }}</span>
        </p>
      </div>

      <template #actions>
        <NuxtLink v-if="compareHref" :to="compareHref" class="ix-button-secondary h-8 gap-1.5 px-2.5 text-xs">
          <GitCompareArrows :size="13" :stroke-width="1.8" aria-hidden="true" />
          Compare with previous
        </NuxtLink>
        <GovernLockedAction label="New snapshot" :icon="Plus" variant="primary" />
      </template>
    </ConsolePageHeader>

    <GovernCaveat v-if="changes.metadataOnly" tone="info" title="No rule bytes changed.">
      Every rule in this snapshot is identical to {{ snapshot.previousId }}; only the release note differs.
    </GovernCaveat>

    <div class="grid grid-cols-2 gap-2 sm:gap-3 xl:grid-cols-4">
      <GovernStatTile label="Rules in force" :value="String(rules.length)" :helper="`${modeCounts.enforced} enforced · ${modeCounts.advisory} advisory`" compact />
      <GovernStatTile label="Rules changed" :value="String(changes.changed)" :helper="changes.changed === 0 ? 'No rule bytes changed' : changes.names.join(', ')" compact />
      <GovernStatTile label="Linked runs" :value="formatGovernNumber(provenance.linked)" :helper="`${provenance.complete} certified · ${provenance.partial} partial`" :tone="provenance.partial > 0 ? 'warning' : 'default'" compact />
      <GovernStatTile label="Live for" :value="stateLabel === 'live' ? formatGovernDuration(snapshot.effectiveFrom, null) : 'Superseded'" :helper="stateLabel === 'live' ? 'Current runtime snapshot' : `Replaced by ${newer?.id ?? 'a newer snapshot'}`" compact />
    </div>

    <GovernTabBar
      :tabs="tabs"
      :model-value="state.tab"
      aria-label="Snapshot views"
      @update:model-value="selectTab($event as PolicySnapshotTab)"
    />

    <div class="min-w-0">
      <div v-if="state.tab === 'overview'" class="flex flex-col gap-3">
        <IxPanel title="How this snapshot was published" :heading-level="2">
          <PolicyLifecycleStepper :steps="lifecycle" />
        </IxPanel>

        <div class="grid gap-3 lg:grid-cols-2">
          <IxPanel
            title="What changed"
            :sub="`Compared with ${snapshot.previousId ?? 'no earlier snapshot'}`"
            :heading-level="2"
          >
            <p class="text-sm leading-6 text-fg-1">
              <template v-if="changes.metadataOnly">{{ changes.reason }}</template>
              <template v-else-if="changes.changed === 0">No rule changed in this snapshot.</template>
              <template v-else>{{ changes.changed }} rules changed: {{ changes.names.join(", ") }}.</template>
            </p>
            <ul v-if="changes.names.length" class="mt-2 flex flex-wrap gap-1.5">
              <li v-for="name in changes.names" :key="name" class="ix-preview-chip">{{ name }}</li>
            </ul>
          </IxPanel>

          <IxPanel title="Snapshot facts" :heading-level="2" flush>
            <dl class="divide-y divide-line-subtle">
              <div class="flex items-baseline justify-between gap-3 px-4 py-2">
                <dt class="text-xs text-fg-3">Effective from</dt>
                <dd class="text-xs text-fg-1">{{ formatGovernStamp(snapshot.effectiveFrom) }}</dd>
              </div>
              <div class="flex items-baseline justify-between gap-3 px-4 py-2">
                <dt class="text-xs text-fg-3">Published at</dt>
                <dd class="text-xs text-fg-1">{{ formatGovernStamp(snapshot.publishedAt) }}</dd>
              </div>
              <div class="flex items-baseline justify-between gap-3 px-4 py-2">
                <dt class="text-xs text-fg-3">Published by</dt>
                <dd class="text-xs text-fg-1">{{ snapshot.publishedBy }}</dd>
              </div>
              <div class="flex items-baseline justify-between gap-3 px-4 py-2">
                <dt class="text-xs text-fg-3">Previous snapshot</dt>
                <dd>
                  <NuxtLink v-if="snapshot.previousId" :to="policySnapshotHref(snapshot.previousId)" class="font-mono text-[0.6875rem] text-fg-2 underline decoration-line-strong underline-offset-2 hover:text-fg-1">
                    {{ snapshot.previousId }}
                  </NuxtLink>
                  <span v-else class="text-xs text-fg-3">First snapshot</span>
                </dd>
              </div>
              <div class="flex items-baseline justify-between gap-3 px-4 py-2">
                <dt class="text-xs text-fg-3">Digest</dt>
                <dd><GovernHashTag :hash="snapshot.digest" label="snapshot digest" /></dd>
              </div>
            </dl>
          </IxPanel>
        </div>

        <GovernCaveat v-if="provenance.partial > 0" tone="warning" title="Partial provenance.">
          {{ provenance.partial }} of {{ provenance.linked }} linked runs in this snapshot do not join to a certified evidence record. Fire counts on the rules page may be low for that reason.
        </GovernCaveat>
      </div>

      <div v-else-if="state.tab === 'rules'" class="overflow-hidden rounded-lg border border-line-subtle bg-surface">
        <IxDataTable
          :columns="ruleColumns"
          :rows="rules"
          label="Rules in this snapshot"
          :row-key="ruleKey"
          title-key="rule"
        >
          <template #cell-rule="{ row }">
            <NuxtLink
              :to="ruleHref((row as PolicyRuleView).id)"
              class="block max-w-72 truncate text-[0.8125rem] font-medium text-fg-1 underline-offset-3 hover:text-accent-memory hover:underline"
            >
              {{ (row as PolicyRuleView).label }}
            </NuxtLink>
            <span class="mt-0.5 block truncate font-mono text-[0.625rem] text-fg-3">
              {{ (row as PolicyRuleView).id }}@{{ (row as PolicyRuleView).revision.revision }}
            </span>
          </template>
          <template #cell-area="{ row }">
            <span class="text-xs text-fg-2">{{ (row as PolicyRuleView).area }}</span>
          </template>
          <template #cell-effect="{ row }">
            <GovernEffectTag
              :effect="(row as PolicyRuleView).revision.effect"
              :title="(row as PolicyRuleView).revision.condition"
            />
          </template>
          <template #cell-mode="{ row }">
            <GovernModeTag :mode="(row as PolicyRuleView).revision.mode" />
          </template>
          <template #cell-fired="{ row }">
            <span
              v-if="(row as PolicyRuleView).fired !== null"
              class="font-mono text-xs text-fg-2 tabular-nums"
            >{{ ruleFiredCount(row as PolicyRuleView) }}</span>
            <GovernEmptyValue v-else reason="No decision data joined for this rule" />
          </template>
          <template #cell-open="{ row }">
            <NuxtLink
              :to="ruleHref((row as PolicyRuleView).id)"
              class="inline-flex size-6 items-center justify-center rounded text-fg-3 hover:bg-raised hover:text-fg-1"
              :aria-label="`Open ${(row as PolicyRuleView).label}`"
            >
              <ChevronRight :size="14" :stroke-width="1.9" aria-hidden="true" />
            </NuxtLink>
          </template>
        </IxDataTable>
      </div>

      <div v-else-if="state.tab === 'impact'" class="flex flex-col gap-3">
        <GovernCaveat tone="info">
          Replay of recorded decisions against this snapshot.
        </GovernCaveat>
        <GovernImpactPlan :impact="impact" />
        <p class="text-xs leading-5 text-fg-2">
          <span class="font-medium text-fg-1">{{ formatGovernNumber(impact.changed) }} of {{ formatGovernNumber(impact.replayed) }}</span>
          replayed decisions would change ({{ formatGovernPercent(impact.replayed > 0 ? (impact.changed / impact.replayed) * 100 : 0, 1) }}).
        </p>
      </div>

      <div v-else-if="state.tab === 'runs'" class="flex flex-col gap-3">
        <div v-if="runs.length === 0" class="rounded-lg border border-dashed border-line-subtle bg-surface/40 px-4 py-8 text-center text-xs text-fg-3">
          No linked runs for this snapshot.
        </div>
        <div v-else class="overflow-hidden rounded-lg border border-line-subtle bg-surface">
          <IxDataTable
            :columns="snapshotRunColumns"
            :rows="runs"
            label="Runs in this snapshot"
            :row-key="snapshotRunKey"
            title-key="run"
          >
            <template #cell-time="{ row }">
              <span class="text-xs text-fg-2" :title="formatGovernStamp((row as PolicyRunDecision).at)">
                {{ formatGovernRelative((row as PolicyRunDecision).at, GOVERN_NOW) }}
              </span>
            </template>
            <template #cell-run="{ row }">
              <span class="font-mono text-[0.6875rem] text-fg-1">{{ (row as PolicyRunDecision).runId }}</span>
            </template>
            <template #cell-agent="{ row }">
              <span class="block text-xs text-fg-2">{{ (row as PolicyRunDecision).agent }}</span>
              <span class="block font-mono text-[0.625rem] text-fg-3">{{ (row as PolicyRunDecision).agentVersion }}</span>
            </template>
            <template #cell-rule="{ row }">
              <NuxtLink
                :to="ruleHref((row as PolicyRunDecision).ruleId)"
                class="text-xs text-fg-1 underline-offset-3 hover:text-accent-memory hover:underline"
              >
                {{ (row as PolicyRunDecision).ruleId }}@{{ (row as PolicyRunDecision).ruleRevision }}
              </NuxtLink>
            </template>
            <template #cell-decision="{ row }">
              <GovernDecisionPill :decision="(row as PolicyRunDecision).decision" />
            </template>
            <template #cell-provenance="{ row }">
              <span
                class="text-xs"
                :class="(row as PolicyRunDecision).provenance === 'partial' ? 'text-warn' : 'text-fg-2'"
              >
                {{ (row as PolicyRunDecision).provenance === "partial" ? "Partial" : "Complete" }}
              </span>
            </template>
          </IxDataTable>
        </div>
      </div>

      <div v-else class="flex flex-col gap-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <p class="text-xs text-fg-3">The raw snapshot payload as published.</p>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-md border border-line-subtle bg-surface px-2.5 text-xs text-fg-2 transition-colors hover:border-line hover:text-fg-1"
            @click="copyRaw"
          >
            <Check v-if="copied" :size="12" :stroke-width="2.2" class="text-ok" aria-hidden="true" />
            <Copy v-else :size="12" :stroke-width="1.8" aria-hidden="true" />
            {{ copied ? "Copied" : "Copy JSON" }}
          </button>
        </div>
        <pre class="ix-scroll max-h-[38rem] overflow-auto rounded-lg border border-line-subtle bg-surface px-4 py-3 font-mono text-[0.6875rem] leading-5 text-fg-2" tabindex="0" role="region" aria-label="Raw snapshot JSON">{{ raw }}</pre>
        <p class="font-mono text-[0.625rem] text-fg-3">{{ policyRawSnapshot(snapshot.id).length }} rules · digest {{ snapshot.digest.slice(0, 19) }}…</p>
      </div>
    </div>

  </div>
</template>
