<script setup lang="ts">
import { ref } from "vue"
import { ArrowUpRight, Keyboard, MousePointerClick, Sparkles } from "@lucide/vue"

/**
 * Development-only component gallery (design spec §8: `/design-system` optional,
 * dev-only).
 *
 * This is not a product surface: it renders the primitive kit with the values the
 * components are designed against, so the shell and the later waves have one page
 * that shows density, tone and keyboard behaviour. It makes no data claim and is
 * removed in a production build.
 */
if (!import.meta.dev) {
  throw createError({ statusCode: 404, statusMessage: "Not found" })
}

useHead({ title: "Design system · IBEX Console" })

const activeTab = ref("conversation")
const selectedRow = ref<string | null>("7c3f9e21")
const range = ref("24h")
const facetState = ref<Record<string, boolean>>({ "support-concierge": true })

const tabs = [
  { value: "conversation", label: "Conversation", count: 4 },
  { value: "timeline", label: "Timeline", count: 12 },
  { value: "memories", label: "Memories", count: 9 },
  { value: "evidence", label: "Evidence" },
]

type DemoRow = {
  id: string
  conversation: string
  snippet: string
  agent: string
  tokens: number
  latency: number
  status: "ok" | "error"
}

const rows: DemoRow[] = [
  {
    id: "7c3f9e21",
    conversation: "Where is my order #48213? It was due Friday",
    snippet: "Great, that's all.",
    agent: "support-concierge",
    tokens: 49_400,
    latency: 4.9,
    status: "ok",
  },
  {
    id: "1b72d0a9",
    conversation: "Reroute parcel to my office address",
    snippet: "Checking carrier options now…",
    agent: "order-triage",
    tokens: 15_500,
    latency: 2.2,
    status: "ok",
  },
  {
    id: "5e1a7c39",
    conversation: "My coupon code SAVE20 does not apply at checkout",
    snippet: "(no assistant reply, model timed out)",
    agent: "support-concierge",
    tokens: 8_100,
    latency: 30,
    status: "error",
  },
]

const columns = [
  { key: "conversation", header: "Conversation", width: "42%" },
  { key: "agent", header: "Agent", width: "18%", mono: true },
  { key: "tokens", header: "Tokens", width: "10%", align: "right" as const, mono: true },
  { key: "latency", header: "Latency", width: "10%", align: "right" as const, mono: true },
  { key: "status", header: "Status", width: "10%" },
]

const facets = [
  {
    field: "status",
    label: "Status",
    values: [
      { value: "completed", label: "Completed", count: 2_744 },
      { value: "active", label: "Active", count: 37 },
      { value: "errored", label: "Errored", count: 96 },
      { value: "abandoned", label: "Abandoned", count: 54 },
    ],
  },
  {
    field: "agent",
    label: "Agent",
    bars: true,
    values: [
      { value: "support-concierge", label: "Support Concierge", count: 1_284, selected: true },
      { value: "order-triage", label: "Order Triage", count: 962 },
      { value: "refund-reviewer", label: "Refund Reviewer", count: 411 },
      { value: "billing-helper", label: "Billing Helper", count: 388 },
    ],
  },
]

const filterFields = [
  { group: "Conversation", field: "text", label: "text contains" },
  { group: "Conversation", field: "user", label: "user" },
  { group: "Agent and model", field: "agent", label: "agent" },
  { group: "Agent and model", field: "model", label: "model" },
  { group: "Behavior", field: "status", label: "status" },
  { group: "Behavior", field: "latency", label: "latency" },
]

const waterSpans = [
  { id: "s1", name: "proxy.request", start: 0, duration: 4_900, kind: "internal" as const, depth: 0 },
  { id: "s2", name: "context.assemble", start: 120, duration: 210, kind: "retrieval" as const, depth: 1 },
  { id: "s3", name: "provider.complete", start: 380, duration: 4_300, kind: "llm" as const, depth: 1 },
  { id: "s4", name: "tool.lookup_order", start: 900, duration: 320, kind: "tool" as const, depth: 2 },
  { id: "s5", name: "policy.evaluate", start: 1_300, duration: 40, kind: "policy" as const, depth: 2 },
]

const steps = [
  { title: "Register the surface", body: "One entry in the surface registry; no page invents its own status." },
  { title: "Pick a template", body: "List with facets, Detail, Investigation, or Preview tier." },
  { title: "Declare the contract", body: "If there is none, the page is Preview and shows the chip." },
]

const savedViews = [
  { id: "all", label: "All sessions", active: true },
  { id: "errored", label: "Errored" },
  { id: "slow", label: "Slow (> 10 s)" },
  { id: "extracted", label: "Memory extracted" },
]

const queryTokens = [
  { field: "range", value: "24 h", negated: false, kind: "filter" as const },
  { field: "agent", value: "support-concierge", negated: false, kind: "filter" as const },
  { field: "has", value: "memory_extracted", negated: false, kind: "has" as const },
  { field: "", value: "where is my order", negated: false, kind: "text" as const },
]

const sparkValues = [12, 9, 14, 11, 16, 13, 18, 15, 21, 17, 22, 19, 24, 20, 26]
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <header class="flex flex-wrap items-end justify-between gap-4">
      <div class="min-w-0">
        <h1 class="ix-page-title text-fg-1">Design system</h1>
        <p class="mt-1 text-sm text-fg-3">
          The tokens, primitives and density the console is built from. Development only: this page is not served in a
          production build.
        </p>
      </div>
      <IxPreviewChip label="Dev only · sample values" />
    </header>

    <div class="grid min-w-0 gap-4 xl:grid-cols-2">
      <IxPanel title="Type" sub="22/28 · 14/20 · 12.5/16 · 24/30 · 13 mono · 11.5 tracked">
        <dl class="flex flex-col">
          <div class="flex items-center justify-between border-b border-line-subtle py-2">
            <dt class="ix-page-title text-fg-1">Overview</dt>
            <dd class="ix-mono text-fg-3">page title · 22 / 28 · 600</dd>
          </div>
          <div class="flex items-center justify-between border-b border-line-subtle py-2">
            <dt class="ix-panel-title">Recent runs</dt>
            <dd class="ix-mono text-fg-3">panel title · 14 / 20 · 600</dd>
          </div>
          <div class="flex items-center justify-between border-b border-line-subtle py-2">
            <dt class="text-sm text-fg-1">Context is flowing.</dt>
            <dd class="ix-mono text-fg-3">body · 14 / 20 · 400</dd>
          </div>
          <div class="flex items-center justify-between border-b border-line-subtle py-2">
            <dt class="ix-label">Tokens in</dt>
            <dd class="ix-mono text-fg-3">label · 12.5 / 16</dd>
          </div>
          <div class="flex items-center justify-between border-b border-line-subtle py-2">
            <dt class="ix-kpi text-fg-1 tabular">39,936</dt>
            <dd class="ix-mono text-fg-3">value · 24 / 30 · 500 tabular</dd>
          </div>
          <div class="flex items-center justify-between border-b border-line-subtle py-2">
            <dt class="ix-mono-id text-fg-1">7c3f9e21-4b8d-4a6e</dt>
            <dd class="ix-mono text-fg-3">mono id · 13</dd>
          </div>
          <div class="flex items-center justify-between py-2">
            <dt class="ix-micro text-fg-3 uppercase">Local · read-only</dt>
            <dd class="ix-mono text-fg-3">micro · 11.5 · .06em</dd>
          </div>
        </dl>
      </IxPanel>

      <IxPanel title="Status, chips and dots" sub="one hue, one meaning; every state also has a word">
        <div class="flex flex-col gap-4">
          <div class="flex flex-wrap items-center gap-2">
            <IxBadge tone="ok">complete</IxBadge>
            <IxBadge tone="warn">partial</IxBadge>
            <IxBadge tone="crit">error</IxBadge>
            <IxBadge tone="info">sampled</IxBadge>
            <IxBadge tone="memory">active</IxBadge>
            <IxBadge tone="neutral">not served</IxBadge>
            <IxBadge dashed>preview</IxBadge>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <IxChip :icon="Keyboard">⌘K</IxChip>
            <IxChip mono>session 7c3f9e21</IxChip>
            <IxChip active>All sessions</IxChip>
            <IxChip dashed mono>Preview · fixtures</IxChip>
          </div>
          <div class="flex flex-wrap items-center gap-4 text-sm text-fg-2">
            <span class="flex items-center gap-2"><IxDot tone="ok" pulse />Live</span>
            <span class="flex items-center gap-2"><IxDot tone="warn" />Partial</span>
            <span class="flex items-center gap-2"><IxDot tone="crit" />Unavailable</span>
            <span class="flex items-center gap-2"><IxDot tone="memory" label="memory" />Memory</span>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <IxProposedChip subject="message content" />
            <IxSourceLabel source="operator.sessions.read.v1" />
          </div>
        </div>
      </IxPanel>

      <IxPanel title="Figures" sub="IxKpiRow · label 12.5, value 24 tabular, delta mono" class="xl:col-span-2">
        <IxKpiRow label="Session counts">
          <IxKpi label="Runs" value="1,184" delta="+4.2%" delta-tone="ok">
            <template #spark>
              <IxSpark :values="sparkValues" label="Runs per hour, rising from 12 to 26 over 15 buckets" />
            </template>
          </IxKpi>
          <IxKpi label="Errors" value="1.1" unit="%" delta="+0.4 pt" delta-tone="crit" />
          <IxKpi label="Tokens in" value="39.9" unit="k" helper="median per run" />
          <IxKpi label="Latency p95" value="6.4" unit="s" delta="−0.8 s" delta-tone="ok" />
        </IxKpiRow>
      </IxPanel>

      <IxPanel title="Verdict and key/value" sub="3px left border and a tint; identity in a definition list">
        <div class="flex flex-col gap-4">
          <IxVerdict tone="attention" title="Context is flowing, with one gap" body="Capture is complete for 96% of runs. Two runs are missing a provider span." />
          <IxKv
            label="Session identity"
            :items="[
              { label: 'Session', value: '7c3f9e21', mono: true },
              { label: 'Agent', value: 'support-concierge' },
              { label: 'Turns', value: '4', mono: true },
              { label: 'Status', value: 'completed', tone: 'ok' },
            ]"
          />
        </div>
      </IxPanel>

      <IxPanel title="Tabs" sub="role=tablist, arrow keys, Tab leaves" flush>
        <div class="p-4">
          <IxTabs v-model="activeTab" :tabs="tabs" label="Demo views" />
          <p class="mt-3 text-sm text-fg-2">
            Selected: <span class="font-mono text-fg-1">{{ activeTab }}</span>
          </p>
        </div>
      </IxPanel>

      <IxPanel title="Table" sub="sticky 32px header, 36px rows, j/k moves, Enter opens, Esc clears" class="xl:col-span-2" flush>
        <IxDataTable
          :columns="columns"
          :rows="rows"
          :row-key="(row: DemoRow) => row.id"
          label="Demo sessions"
          selectable
          :selected-key="selectedRow"
          :row-tone="(row: DemoRow) => (row.status === 'error' ? 'crit' : undefined)"
          @update:selected-key="selectedRow = $event"
        >
          <template #cell-conversation="{ row }">
            <span class="ix-cell">
              <span class="ix-cell-primary">{{ (row as DemoRow).conversation }}</span>
              <span class="ix-cell-secondary">{{ (row as DemoRow).snippet }}</span>
            </span>
          </template>
          <template #cell-agent="{ row }">
            <span class="ix-cell">
              <span class="ix-cell-primary">{{ (row as DemoRow).agent }}</span>
              <span class="ix-cell-secondary">session {{ (row as DemoRow).id }}</span>
            </span>
          </template>
          <template #cell-tokens="{ row }">{{ (row as DemoRow).tokens.toLocaleString("en-US") }}</template>
          <template #cell-latency="{ row }">{{ (row as DemoRow).latency }} s</template>
          <template #cell-status="{ row }">
            <IxBadge :tone="(row as DemoRow).status === 'error' ? 'crit' : 'ok'">
              {{ (row as DemoRow).status === "error" ? "error" : "complete" }}
            </IxBadge>
          </template>
        </IxDataTable>
      </IxPanel>

      <IxPanel title="Query bar and saved views" sub="one state, three editors; the URL is the permalink" class="xl:col-span-2">
        <div class="flex flex-col gap-3">
          <IxQueryBar :tokens="queryTokens" label="Demo filter query">
            <template #actions>
              <IxChip as="button" :icon="MousePointerClick">Filters <kbd class="ix-micro">F</kbd></IxChip>
            </template>
          </IxQueryBar>
          <IxSavedViews :views="savedViews" />
        </div>
      </IxPanel>

      <IxPanel title="Facets" sub="counts for the current result; a click never returns zero" flush>
        <IxFacetPanel :facets="facets" :local-count="rows.length" @toggle="(field, value) => (facetState = { ...facetState, [value]: !facetState[value] })" />
      </IxPanel>

      <IxPanel title="Builder and time range" sub="F opens the builder; brushing a chart sets the range">
        <div class="flex flex-col gap-3">
          <div class="flex flex-wrap items-center gap-2">
            <IxFilterPopover :fields="filterFields" @select="() => undefined">
              <template #trigger>
                <IxChip as="button" :icon="Sparkles">Add filter</IxChip>
              </template>
            </IxFilterPopover>
            <IxTimeRange v-model="range" bounds="2026-11-23 12:00 → 2026-11-24 12:00" />
          </div>
          <IxNotExposed label="Message content" source="operator.sessions.messages" />
          <IxNotExposed label="Cost per run" reason="no cost read" source="operator.cost.read.v1" />
        </div>
      </IxPanel>

      <IxPanel title="Charts" sub="spark, histogram, waterfall; each carries a text summary">
        <div class="flex flex-col gap-5">
          <div class="flex items-center justify-between gap-4">
            <IxSpark :values="sparkValues" label="Sessions per hour, 15 buckets, 12 to 26" :width="220" :height="28" tone="accent" />
            <IxHisto :bars="[3, 7, 5, 9, 12, 8, 4, 6, 10, 14, 9, 5]" label="Runs per hour" :height="28" />
          </div>
          <IxWaterfall :spans="waterSpans" label="Run 7c3f9e21 spans" />
          <CompositionBar
            title="Run outcomes"
            :segments="[
              { label: 'completed', value: 2744, tone: 'viz-1' },
              { label: 'active', value: 37, tone: 'viz-2' },
              { label: 'errored', value: 96, tone: 'crit' },
              { label: 'abandoned', value: 54, tone: 'viz-5' },
            ]"
          />
        </div>
      </IxPanel>

      <IxPanel title="Steps" sub="ordered list; the order is real" class="xl:col-span-2">
        <IxSteps :steps="steps" label="Adding a surface" />
      </IxPanel>
    </div>

    <p class="ix-mono text-fg-off">
      <ArrowUpRight :size="12" :stroke-width="1.75" aria-hidden="true" />
      tokens.css → main.css · no component hard-codes a colour
    </p>
  </div>
</template>
