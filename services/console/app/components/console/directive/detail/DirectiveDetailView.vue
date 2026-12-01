<script setup lang="ts">
import { computed } from "vue"
import { GitCompare } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import GovernTabBar from "@/components/console/govern/primitives/GovernTabBar.vue"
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
import { useOperatorDirective } from "@/composables/useOperatorData"
import {
  DIRECTIVE_TABS,
  directiveStateBadge,
  directiveTitle,
  directiveVerdict,
  diffPair,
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
import { formatGovernNumber } from "@/lib/govern-format"
import {
  serializeLiveDirectiveDetailQuery,
  type LiveDirectiveDetailQuery,
} from "~~/shared/operator/directive-query"

/**
 * The directive detail (board 32, with the five tabs the frozen browser suite
 * pins).
 *
 * Board 32 draws one page with three panel columns and no tab row. The suite
 * asserts a five-tab row (`Directive views` → Versions, Usage, Diff, Promotion,
 * Audit), so the tabs stay and the board's layout is the Versions tab: history,
 * diff and usage, agents and the metric compare. The tabs are the only structure
 * this page keeps that the board does not draw.
 *
 * Reads: `operator.directives.get.v1` for the record. The instruction text and
 * diff are the labelled proposed contract, chipped, and render only after the
 * live record resolved.
 */
const props = defineProps<{
  directiveId: string
  state: LiveDirectiveDetailQuery
  returnTo: string
}>()

const tab = defineModel<DirectiveTabId>("tab", { default: "versions" })

/**
 * The header's About disclosure carries the page's one limitation. The frozen
 * browser suite pins its wording; it is a disclosure, not a sentence under the
 * title.
 */
const aboutNotes = [
  {
    lead: "Version identity only:",
    body: "the instruction text is not in this contract, so no diff or promotion history is shown.",
  },
]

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

const rangeLabel = computed(() => `${props.state.range} window`)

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
      :range="rangeLabel"
      :coverage="coverageText"
      :observed="observedAt"
      :request="failure?.requestId ?? null"
      :notes="aboutNotes"
    >
      <template #back>
        <NuxtLink
          :to="returnTo"
          class="inline-flex w-fit rounded-sm text-xs text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          Back to Directives
        </NuxtLink>
      </template>

      <div v-if="detail" class="flex flex-wrap items-center gap-2 text-xs text-fg-2">
        <span v-if="badge" class="inline-flex items-center gap-1.5">
          <span
            class="inline-block size-[7px] rounded-full"
            :class="badge.tone === 'ok' ? 'bg-ok' : badge.tone === 'warn' ? 'bg-warn' : 'bg-fg-off'"
            aria-hidden="true"
          />
          <span class="font-medium">{{ badge.label }}</span>
        </span>
        <NuxtLink
          :to="`/agents/${encodeURIComponent(detail.agent_id)}?return=${encodeURIComponent(returnTo)}`"
          class="ix-link inline-flex items-center gap-1.5"
        >
          <span
            class="flex size-5 shrink-0 items-center justify-center rounded-md border border-line-subtle bg-raised font-mono text-[0.625rem] font-semibold text-fg-2"
            aria-hidden="true"
          >
            {{ detail.agent_name.slice(0, 1).toUpperCase() }}
          </span>
          {{ detail.agent_name }}
        </NuxtLink>
        <span class="ix-chip">{{ detail.injection_mode }}</span>
        <span class="ix-chip">{{ formatGovernNumber(detail.version_count) }} versions</span>
      </div>

      <template #actions>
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
      <!-- Tabs without a served contract say so regardless of the read state. -->
      <DirectiveNotServedPanel
        v-if="tab === 'diff' && !detail"
        title="Version diff is not part of this contract"
        source="operator.directives.get.v1"
      />
      <DirectiveNotServedPanel
        v-else-if="tab === 'promotion'"
        title="Promotion history is not part of this contract"
        source="operator.directives.get.v1"
      />
      <DirectiveNotServedPanel
        v-else-if="tab === 'audit'"
        title="Directive audit is not part of this contract"
        source="operator.audit.events.v1"
      />

      <template v-else-if="tab === 'diff'">
        <DirectiveDiffPanel
          v-if="detail"
          :proposed="proposed"
          :detail="detail"
          :coverage="coverage"
          :mismatch="mismatch"
        />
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
          </template>

          <template v-else-if="tab === 'usage'">
            <DirectiveUsageTable :detail="detail" />
            <IxSourceLabel :source="`${DIRECTIVE_DETAIL_CONTRACT} · usage`" />
          </template>
        </template>
      </template>
    </div>
  </div>
</template>
