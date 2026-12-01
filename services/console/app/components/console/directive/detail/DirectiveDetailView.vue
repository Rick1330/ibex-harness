<script setup lang="ts">
import { computed } from "vue"
import { Copy, GitCompare, Link2, SkipBack, SkipForward } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import GovernTabBar from "@/components/console/govern/primitives/GovernTabBar.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import AuthVerdict from "@/components/console/auth/AuthVerdict.vue"
import DirectiveAgentsPanel from "./DirectiveAgentsPanel.vue"
import DirectiveDiffPanel from "./DirectiveDiffPanel.vue"
import DirectiveMetricCompare from "./DirectiveMetricCompare.vue"
import DirectiveNotServedPanel from "./DirectiveNotServedPanel.vue"
import DirectiveUsageChart from "./DirectiveUsageChart.vue"
import DirectiveUsageTable from "./DirectiveUsageTable.vue"
import DirectiveVersionHistory from "./DirectiveVersionHistory.vue"
import { useOperatorDirective, useOperatorDirectives } from "@/composables/useOperatorData"
import {
  DETAIL_RANGE_LABELS,
  DIRECTIVE_TABS,
  directiveStateBadge,
  directiveTitle,
  directiveVerdict,
  diffPair,
  effectiveSince,
  neighbourIds,
  usageKpis,
  type DirectiveTabId,
} from "@/lib/directive-detail"
import {
  directiveAuthStatus,
  directiveDetailFailureMeta,
  describeDirectiveReadFailure,
  DIRECTIVE_DETAIL_CONTRACT,
} from "@/lib/directive-view"
import {
  directiveCoverage,
  proposedDirectiveMismatch,
  useProposedDirective,
} from "@/lib/directive-content"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import {
  serializeLiveDirectiveDetailQuery,
  type LiveDirectiveDetailQuery,
} from "~~/shared/operator/directive-query"
import type { DirectiveUsageRange } from "~~/shared/operator/contracts"

/**
 * The directive detail (board 32, with the five tabs the frozen browser suite
 * pins).
 *
 * Board 32 draws one page with three panel columns and no tab row. The suite
 * asserts a five-tab row (`Directive views` → Versions, Usage, Diff, Promotion,
 * Audit) and the three sentences the tabs without a contract carry, so the tabs
 * stay and the board's panels live inside them: Versions is the board's layout,
 * Usage is the served per-version analysis, and Diff/Promotion/Audit keep their
 * verbatim limitation and add the proposed contract where one exists.
 *
 * Reads: `operator.directives.get.v1` for the record, plus the first index page to
 * resolve the previous/next neighbour in the order the read guarantees. The
 * instruction text and diff are the labelled proposed contract, chipped, and are
 * rendered only after the live record resolved.
 */
const props = defineProps<{
  directiveId: string
  state: LiveDirectiveDetailQuery
  returnTo: string
}>()

const emit = defineEmits<{ update: [state: LiveDirectiveDetailQuery] }>()

const tab = defineModel<DirectiveTabId>("tab", { default: "versions" })

const read = useOperatorDirective(
  () => props.directiveId,
  () => serializeLiveDirectiveDetailQuery(props.state),
)

const detail = computed(() => read.data.value ?? null)
const error = computed(() => read.error.value)
const failure = computed(() => (error.value ? describeDirectiveReadFailure(error.value) : null))
const authStatus = computed(() => directiveAuthStatus(failure.value))
const notFound = computed(() => failure.value?.status === 404)
const failureDetail = computed(
  () => failure.value?.message ?? "The upstream read failed. No values are inferred.",
)
const meta = computed(() => directiveDetailFailureMeta(failure.value))
const loading = computed(() => !detail.value && !error.value && read.status.value === "pending")
const observedAt = computed(() => detail.value?.observed_at ?? null)

/**
 * The refusal sentence this page has always shown. `AuthVerdict` owns the block,
 * the tone, the remedy and — through `meta` — the contract, status and request id
 * line the page already computed; only the page's own wording is passed in.
 */
const authCopy = computed(() =>
  authStatus.value === 403
    ? {
        title: "This session cannot read this directive",
        body: "The signed-in session lacks the operator.directives.get.v1 grant. Signing in again does not grant it; an owner has to change the role.",
      }
    : {
        title: "An operator session is required to read this directive",
        body: "Sign in with a session that can read this organization. No fixture record is substituted.",
      },
)

const title = computed(() => directiveTitle(detail.value))
const badge = computed(() => (detail.value ? directiveStateBadge(detail.value) : null))
const since = computed(() => (detail.value ? effectiveSince(detail.value) : null))

const neighbourPage = useOperatorDirectives(() => new URLSearchParams({ limit: "100" }))
const neighbours = computed(() => neighbourIds(neighbourPage.data.value ?? null, props.directiveId))

const proposed = useProposedDirective()
const pair = computed(() => (detail.value ? diffPair(detail.value) : null))
const coverage = computed(() =>
  directiveCoverage(proposed.body, proposed.diff, detail.value, pair.value),
)
const mismatch = computed(() =>
  proposedDirectiveMismatch(proposed.body, proposed.diff, detail.value, coverage.value),
)

const tabs = DIRECTIVE_TABS.map((entry) => ({ id: entry.id, label: entry.label }))
const tabBadges = computed<Record<string, string>>(() => {
  const badges: Record<string, string> = {}
  const current = detail.value
  if (!current) return badges
  badges.versions = formatGovernNumber(current.version_count)
  badges.usage = formatGovernNumber(current.usage_total_sessions)
  return badges
})

const kpis = computed(() => (detail.value ? usageKpis(detail.value) : []))

const rangeOptions = (Object.keys(DETAIL_RANGE_LABELS) as DirectiveUsageRange[]).map((value) => ({
  value,
  label: DETAIL_RANGE_LABELS[value],
}))

const verdict = computed(() => {
  if (loading.value) return "Reading the directive and its versions…"
  if (authStatus.value === 401) return "An operator session is required to read this directive"
  if (authStatus.value === 403) return "This session cannot read this directive"
  if (notFound.value) return "This directive does not exist in this organization"
  if (error.value) return "Directive unavailable"
  return directiveVerdict(detail.value)
})

const coverageText = computed(() => {
  const current = detail.value
  if (!current) return "No data shown"
  return `${formatGovernNumber(current.version_count)} versions · ${formatGovernNumber(
    current.usage_total_sessions,
  )} sessions in range`
})

const rangeLabel = computed(() => DETAIL_RANGE_LABELS[props.state.range] ?? props.state.range)

const notes = [
  {
    lead: "What this contract does not carry.",
    body: "Version identity only: the instruction text is not in this contract, so no diff or promotion history is shown.",
  },
  {
    lead: "Live means the pointer, not the newest version.",
    body: "A rollback moves the pointer back to an older version without creating one, so the newest row in the timeline can be retired while the live version is older.",
  },
  {
    lead: "Where the text and diff come from.",
    body: "The diff tab renders the labelled fixture for the proposed v2-contracts/directive contract. It is marked proposed wherever it appears and is never shown when the live read fails.",
  },
]

function onRange(value: string): void {
  emit("update", { ...props.state, range: value as DirectiveUsageRange })
}

function backToVersions(): void {
  tab.value = "versions"
}

function copyLink(): void {
  if (!import.meta.client || !detail.value) return
  void navigator.clipboard?.writeText(`${window.location.origin}/directives/${detail.value.id}`)
}

function retry(): void {
  void read.refresh().catch(() => undefined)
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      :title="title"
      state="live"
      :verdict="verdict"
      :contract="DIRECTIVE_DETAIL_CONTRACT"
      scope="Organization"
      :range="`Usage: ${rangeLabel}`"
      :coverage="coverageText"
      :observed="observedAt"
      :request="failure?.requestId ?? null"
      :notes="notes"
    >
      <template #back>
        <NuxtLink
          :to="returnTo"
          class="inline-flex w-fit rounded-sm text-xs text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          ← Back to directives
        </NuxtLink>
      </template>

      <div class="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[0.6875rem] text-fg-3">
        <span v-if="badge" class="inline-flex items-center gap-1.5">
          <span
            class="inline-block size-[7px] rounded-full"
            :class="badge.tone === 'ok' ? 'bg-ok' : badge.tone === 'warn' ? 'bg-warn' : 'bg-fg-off'"
            aria-hidden="true"
          />
          <span class="font-medium text-fg-2">{{ badge.label }}</span>
        </span>

        <NuxtLink
          v-if="detail"
          :to="`/agents/${encodeURIComponent(detail.agent_id)}?return=${encodeURIComponent(returnTo)}`"
          class="ix-link text-fg-2"
        >
          {{ detail.agent_name }}
        </NuxtLink>

        <span v-if="detail" class="inline-flex items-center gap-1">
          <span class="font-mono" :title="detail.id">{{ detail.id }}</span>
          <button
            type="button"
            class="inline-flex size-5 items-center justify-center rounded text-fg-3 hover:bg-raised hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
            aria-label="Copy the directive id"
            @click="copyLink"
          >
            <Copy :size="11" :stroke-width="2" aria-hidden="true" />
          </button>
        </span>

        <span v-if="since" :title="formatGovernStamp(since)">Effective since {{ formatGovernStamp(since) }}</span>

        <span v-if="detail" class="inline-flex items-center gap-1">
          <NuxtLink
            v-if="neighbours.previous"
            :to="`/directives/${encodeURIComponent(neighbours.previous.id)}?return=${encodeURIComponent(returnTo)}`"
            class="inline-flex items-center gap-1 text-fg-3 hover:text-fg-1"
            aria-label="Previous directive"
          >
            <SkipBack :size="11" :stroke-width="2" aria-hidden="true" />
            Prev
          </NuxtLink>
          <NuxtLink
            v-if="neighbours.next"
            :to="`/directives/${encodeURIComponent(neighbours.next.id)}?return=${encodeURIComponent(returnTo)}`"
            class="inline-flex items-center gap-1 text-fg-3 hover:text-fg-1"
            aria-label="Next directive"
          >
            Next
            <SkipForward :size="11" :stroke-width="2" aria-hidden="true" />
          </NuxtLink>
          <span v-if="!neighbours.previous && !neighbours.next" class="text-fg-3">
            {{ neighbours.inPage ? "No neighbour in this page" : "No neighbour resolved" }}
          </span>
        </span>

        <button
          type="button"
          class="inline-flex items-center gap-1 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          @click="copyLink"
        >
          <Link2 :size="11" :stroke-width="2" aria-hidden="true" />
          Copy link
        </button>
      </div>

      <template #actions>
        <label class="inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-2">
          <span class="sr-only">Usage range</span>
          <span aria-hidden="true">Usage:</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
            aria-label="Usage range"
            :value="state.range"
            @change="onRange(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in rangeOptions" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
        </label>
        <button
          type="button"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          @click="tab = 'diff'"
        >
          <GitCompare :size="13" :stroke-width="2" aria-hidden="true" />
          Compare versions
        </button>
      </template>
    </ConsolePageHeader>

    <GovernTabBar
      :tabs="tabs"
      :model-value="tab"
      aria-label="Directive views"
      panel-id="directive-tabpanel"
      :badges="tabBadges"
      @update:model-value="tab = $event as DirectiveTabId"
    />

    <div id="directive-tabpanel" role="tabpanel" :aria-labelledby="`govern-tab-${tab}`" class="flex min-w-0 flex-col gap-4">
      <!-- Tabs without a served contract explain themselves regardless of the read state. -->
      <template v-if="tab === 'diff'">
        <DirectiveNotServedPanel
          title="Version diff is not part of this contract"
          body="A diff needs both versions' instruction text, and this operator contract carries identity only: number, digest prefix, and size."
          next="A content and diff read model needs its own contract behind the redacted-read permission."
          source="operator.directives.get.v1"
        >
          <p class="text-[0.6875rem] leading-4 text-fg-3">
            Why · the panel below is the labelled proposed contract, not a reading of this directive's text.
          </p>
        </DirectiveNotServedPanel>

        <DirectiveDiffPanel
          v-if="detail"
          :proposed="proposed"
          :detail="detail"
          :coverage="coverage"
          :mismatch="mismatch"
        />
      </template>

      <template v-else-if="tab === 'promotion'">
        <DirectiveNotServedPanel
          title="Promotion history is not part of this contract"
          body="The console is read-only: promoting or rolling back a version needs a write path with step-up, CSRF, and an audit record. No such events exist to show."
          next="Use the version timeline to see which version the pointer names today."
          source="operator.directives.get.v1"
        >
          <button type="button" class="ix-button-secondary h-8 self-start px-3 text-xs" @click="backToVersions">
            Back to versions
          </button>
        </DirectiveNotServedPanel>
      </template>

      <template v-else-if="tab === 'audit'">
        <DirectiveNotServedPanel
          title="Directive audit is not part of this contract"
          body="The operator action ledger records console actions. No directive action has ever been recorded because the console has no directive write path."
          next="Open the audit log once a write contract exists; until then there is nothing to list."
          source="operator.audit.events.v1"
        >
          <NuxtLink to="/audit" class="ix-button-secondary inline-flex h-8 w-fit items-center px-3 text-xs">
            Open the audit log
          </NuxtLink>
        </DirectiveNotServedPanel>
      </template>

      <template v-else>
        <div v-if="loading" class="grid gap-4 2xl:grid-cols-3" aria-hidden="true">
          <div v-for="index in 3" :key="index" class="h-64 rounded-[10px] border border-line bg-surface motion-safe:animate-pulse" />
        </div>

        <AuthVerdict
          v-else-if="authStatus"
          :status="authStatus"
          resource="this directive"
          contract="operator.directives.get.v1"
          :title="authCopy.title"
          :body="authCopy.body"
          :meta="meta"
        >
          <template #actions>
            <button type="button" class="ix-button-secondary" @click="retry">Retry</button>
          </template>
        </AuthVerdict>

        <IxVerdict
          v-else-if="notFound"
          tone="unknown"
          eyebrow="Live operator read"
          title="Directive not found"
          body="The identifier resolved to nothing inside your organization. Another organization's directive is reported the same way."
          :meta="meta"
        >
          <template #actions>
            <button type="button" class="ix-button-secondary" @click="retry">Retry</button>
          </template>
        </IxVerdict>

        <IxVerdict
          v-else-if="error"
          tone="unavailable"
          eyebrow="Live operator read"
          title="Directive unavailable"
          :body="`${failureDetail} No version, usage, or text is substituted.`"
          :meta="meta"
        >
          <template #actions>
            <button type="button" class="ix-button-secondary" @click="retry">Retry</button>
          </template>
        </IxVerdict>

        <template v-else-if="detail">
          <template v-if="tab === 'versions'">
            <div class="grid min-w-0 items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)] 2xl:grid-cols-[minmax(0,520px)_minmax(0,1fr)_minmax(0,520px)]">
              <DirectiveVersionHistory :detail="detail" />

              <div class="flex min-w-0 flex-col gap-4">
                <DirectiveDiffPanel :proposed="proposed" :detail="detail" :coverage="coverage" :mismatch="mismatch" />
                <DirectiveUsageChart :detail="detail" />
              </div>

              <div class="flex min-w-0 flex-col gap-4">
                <DirectiveAgentsPanel :detail="detail" :return-to="returnTo" />
                <DirectiveMetricCompare
                  :from-label="pair ? `v${pair.from}` : 'previous'"
                  :to-label="pair ? `v${pair.to}` : 'live'"
                />
              </div>
            </div>

            <div class="flex flex-wrap items-center justify-between gap-2">
              <IxSourceLabel source="operator.directives.get.v1" />
              <NuxtLink :to="returnTo" class="ix-link text-xs">Back to directives</NuxtLink>
            </div>
          </template>

          <template v-else-if="tab === 'usage'">
            <IxKpiRow label="Directive usage in the window">
              <IxKpi v-for="kpi in kpis" :key="kpi.label" :label="kpi.label" :value="kpi.value" :helper="kpi.helper" />
            </IxKpiRow>

            <DirectiveUsageTable :detail="detail" />

            <p v-if="detail.usage_truncated" class="text-[0.6875rem] leading-4 text-fg-3">
              This directive has more versions in use than fit here. The session total above is exact; the table lists the
              busiest versions in the window.
            </p>
            <p class="text-[0.6875rem] leading-4 text-fg-3">
              Usage comes from the session record: each session stores the version it resolved when it started, so an older
              version can still serve traffic after a rollback. That is the expected shape, not drift.
            </p>
          </template>
        </template>
      </template>
    </div>
  </div>
</template>
