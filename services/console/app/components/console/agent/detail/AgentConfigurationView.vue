<script setup lang="ts">
import { computed } from "vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import AgentKvPanel from "./AgentKvPanel.vue"
import CapturePolicyReadout from "./CapturePolicyReadout.vue"
import { useCapturePolicy } from "@/composables/useCapturePolicy"
import { proposedConfigurationForRecord, useProposedAgentConfiguration } from "@/lib/agent-content"
import { effectiveCaptureMode, useAgentDetail } from "@/lib/agent-detail"

/**
 * `/agents/:id/configuration` — the Configuration tab (board 30).
 *
 * Every panel is read-only. Provider and model are live; temperature, limits,
 * memory behaviour, redaction and the tool allowlist are the proposed
 * configuration contract; the capture policy is the same proposed content-mode
 * contract the top bar reads. Each panel names its source, and the page ends with
 * the board's `.una` row: edits happen in the control plane.
 *
 * The proposed contract names one agent. When it is not the agent on screen its
 * values are withheld rather than shown as this agent's configuration, and each
 * panel says the field is not in the contract.
 */
const read = useAgentDetail()
const agent = computed(() => read.agent)
const proposed = useProposedAgentConfiguration()
const configuration = computed(() => proposedConfigurationForRecord(proposed.data, agent.value?.slug ?? null))
const capture = useCapturePolicy()
const effective = computed(() =>
  agent.value ? effectiveCaptureMode(capture.state.value, agent.value) : null,
)

const modelItems = computed(() => {
  const value = agent.value
  const config = configuration.value
  const items = [
    { label: "Provider", value: value?.default_provider ?? "Not set" },
    { label: "Model", value: value?.default_model ?? "Not set", mono: true },
  ]
  if (!config) return items
  return [
    ...items,
    { label: "Temperature", value: config.temperature, mono: true },
    { label: "Max output tokens", value: config.max_output_tokens, mono: true },
    { label: "Fallback", value: config.fallback_model, mono: true },
  ]
})

const memoryItems = computed(() => {
  const config = configuration.value
  if (!config) return []
  return [
    { label: "Extraction", value: config.extraction },
    { label: "Categories", value: config.categories },
    { label: "Recall budget", value: config.recall_budget, mono: true },
    { label: "Rerank threshold", value: config.rerank_threshold, mono: true },
    { label: "Dedup merge threshold", value: config.dedup_threshold, mono: true },
    { label: "Max memories per turn", value: config.max_memories_per_turn, mono: true },
  ]
})

const toolItems = computed(() => {
  const config = configuration.value
  if (!config) return []
  return [
    { label: "Tool allowlist", value: config.tool_allowlist },
    { label: "Max turns per session", value: config.max_turns, mono: true },
    { label: "Session idle timeout", value: config.idle_timeout, mono: true },
    { label: "Retention", value: config.retention },
  ]
})
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <div class="grid min-w-0 items-start gap-4 xl:grid-cols-2">
      <AgentKvPanel
        title="Model and provider"
        :items="modelItems"
        source="operator.agents.read.v1 · proposed agent.configuration.v1"
      />

      <AgentKvPanel
        v-if="configuration"
        title="Memory behaviour"
        :items="memoryItems"
        source="proposed agent.configuration.v1"
        proposed
      />
      <IxNotExposed
        v-else
        label="Memory behaviour"
        reason="not in this contract"
        source="agent.configuration.v1"
      />

      <IxPanel title="Capture policy">
        <CapturePolicyReadout v-if="effective" :capture="effective" />
        <p v-else class="text-xs text-fg-3">Capture policy unavailable.</p>
        <p class="mt-2 border-t border-line-subtle pt-2">
          <IxSourceLabel source="proposed content-mode contract · settings surface" />
        </p>
      </IxPanel>

      <AgentKvPanel
        v-if="configuration"
        title="Tools and limits"
        :items="toolItems"
        source="proposed agent.configuration.v1"
        proposed
      />
      <IxNotExposed
        v-else
        label="Tools and limits"
        reason="not in this contract"
        source="agent.configuration.v1"
      />
    </div>

    <IxNotExposed
      label="Edits"
      reason="edits happen in the control plane; this view shows the effective configuration"
      source="operator.agents"
    />
  </div>
</template>
