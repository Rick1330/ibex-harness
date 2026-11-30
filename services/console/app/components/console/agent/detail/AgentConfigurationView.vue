<script setup lang="ts">
import { computed } from "vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import AgentKvPanel from "./AgentKvPanel.vue"
import CapturePolicyReadout from "./CapturePolicyReadout.vue"
import { useCapturePolicy } from "@/composables/useCapturePolicy"
import { useProposedAgentConfiguration, proposedConfigurationMismatch } from "@/lib/agent-content"
import { effectiveCaptureMode, useAgentDetail } from "@/lib/agent-detail"
import { formatGovernStamp } from "@/lib/govern-format"

/**
 * `/agents/:id/configuration` — the Configuration tab (board 30).
 *
 * Every panel is read-only. Provider and model are live; temperature, limits,
 * memory behaviour, redaction and the tool allowlist are the proposed
 * configuration contract; the capture policy is the same proposed content-mode
 * contract the top bar reads. Each panel names its source, and the page ends with
 * the board's `.una` row: edits happen in the control plane.
 */
const read = useAgentDetail()
const agent = computed(() => read.agent)
const proposed = useProposedAgentConfiguration()
const capture = useCapturePolicy()
const effective = computed(() =>
  agent.value ? effectiveCaptureMode(capture.state.value, agent.value) : null,
)
const mismatch = computed(() =>
  agent.value ? proposedConfigurationMismatch(proposed.data, agent.value.slug) : null,
)

const modelItems = computed(() => {
  const value = agent.value
  return [
    { label: "Provider", value: value?.default_provider ?? "Not set" },
    { label: "Model", value: value?.default_model ?? "Not set", mono: true },
    { label: "Temperature", value: proposed.data.temperature, mono: true },
    { label: "Max output tokens", value: proposed.data.max_output_tokens, mono: true },
    { label: "Fallback", value: proposed.data.fallback_model, mono: true },
    { label: "Created", value: formatGovernStamp(value?.created_at), mono: true },
    { label: "Updated", value: formatGovernStamp(value?.updated_at), mono: true },
  ]
})

const memoryItems = computed(() => [
  { label: "Extraction", value: proposed.data.extraction },
  { label: "Categories", value: proposed.data.categories },
  { label: "Recall budget", value: proposed.data.recall_budget, mono: true },
  { label: "Rerank threshold", value: proposed.data.rerank_threshold, mono: true },
  { label: "Dedup merge threshold", value: proposed.data.dedup_threshold, mono: true },
  { label: "Max memories per turn", value: proposed.data.max_memories_per_turn, mono: true },
])

const toolItems = computed(() => [
  { label: "Tool allowlist", value: proposed.data.tool_allowlist },
  { label: "Max turns per session", value: proposed.data.max_turns, mono: true },
  { label: "Session idle timeout", value: proposed.data.idle_timeout, mono: true },
  { label: "Retention", value: proposed.data.retention },
])
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <p v-if="mismatch" class="rounded-md border border-dashed border-line-strong px-2 py-1.5 text-[0.6875rem] leading-4 text-fg-3" role="note">
      {{ mismatch }}
    </p>

    <div class="grid min-w-0 items-start gap-4 xl:grid-cols-2">
      <AgentKvPanel
        title="Model and provider"
        sub="live identity, proposed limits"
        :items="modelItems"
        source="operator.agents.read.v1 · proposed agent.configuration.v1"
        note="Provider, model, created and updated are live agent fields. Temperature, max output and fallback are the proposed configuration contract."
      />

      <AgentKvPanel
        title="Memory behaviour"
        :items="memoryItems"
        source="proposed agent.configuration.v1"
        proposed
      />

      <IxPanel title="Capture policy" sub="effective mode, read-only">
        <template #actions>
          <span class="font-mono text-[0.6875rem] text-fg-3">effective</span>
        </template>
        <CapturePolicyReadout v-if="effective" :capture="effective" />
        <p v-else class="text-xs text-fg-3">The capture-policy contract did not resolve.</p>
        <p class="mt-2 border-t border-line-subtle pt-2">
          <IxSourceLabel source="proposed content-mode contract · settings surface" />
        </p>
      </IxPanel>

      <AgentKvPanel
        title="Tools and limits"
        :items="toolItems"
        source="proposed agent.configuration.v1"
        proposed
      />
    </div>

    <IxNotExposed
      label="Edits"
      reason="edits happen in the control plane; this view shows the effective configuration"
      source="operator.agents"
    />
  </div>
</template>
