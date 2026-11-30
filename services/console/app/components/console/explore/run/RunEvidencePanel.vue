<script setup lang="ts">
import { computed, ref } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import ExploreRunAssemblyPanel from "./ExploreRunAssemblyPanel.vue"
import ExploreRunEvidencePanel from "./ExploreRunEvidencePanel.vue"
import ExploreRunToolsPanel from "./ExploreRunToolsPanel.vue"
import { COMPLETENESS_LABELS, EXPLORE_TRACE_DETAIL_CONTRACT, runEvidenceSections } from "@/lib/explore-view"
import type { PublicOperatorTraceDetail } from "~~/shared/operator/public"

/**
 * "Evidence by section" (board 13).
 *
 * The section states the run's record supports — assembly, model call, tool calls,
 * delivery, capture policy, and the sections the contract itself named as
 * unrecorded — then the full evidence record and the two detail sections that have
 * their own tables. Completion text is absent by policy, not by retention, and is
 * stated as such rather than left to look like a gap.
 */
const props = defineProps<{ detail: PublicOperatorTraceDetail }>()

const tab = ref("sections")
const sections = computed(() => runEvidenceSections(props.detail))

const TONE = { ok: "ok", warn: "warn", crit: "crit", muted: "neutral" } as const

/**
 * The subtitle carries the contract's own statement of what is missing, outside
 * the tabs: switching to a section's detail must not hide the count that says the
 * record is incomplete.
 */
const sub = computed(() => {
  const missing = props.detail.unavailable_sections.length
  const completeness = COMPLETENESS_LABELS[props.detail.evidence.completeness].toLowerCase()
  return missing === 0
    ? `${completeness} · no section is marked unrecorded`
    : `${completeness} · ${missing} section${missing === 1 ? " is" : "s are"} explicitly unrecorded`
})

const tabs = computed(() => [
  { value: "sections", label: "Sections" },
  { value: "evidence", label: "Evidence" },
  { value: "assembly", label: "Assembly", count: props.detail.assembly ? "1" : "0" },
  { value: "tools", label: "Tools", count: props.detail.tools.length },
])
</script>

<template>
  <IxPanel title="Evidence by section" :sub="sub" flush>
    <IxTabs v-model="tab" :tabs="tabs" label="Evidence sections" />

    <div v-if="tab === 'sections'" role="tabpanel" aria-label="Section states" class="flex flex-col gap-3 px-4 py-3">
      <dl class="flex flex-col">
        <div v-for="section in sections" :key="section.id" class="flex items-baseline justify-between gap-3 border-b border-line-subtle py-1.5 last:border-0">
          <dt class="text-xs text-fg-3" :title="section.note">{{ section.label }}</dt>
          <dd class="min-w-0 text-right">
            <IxBadge :tone="TONE[section.tone]" :title="section.note">{{ section.value }}</IxBadge>
          </dd>
        </div>
      </dl>
      <IxNotExposed
        label="Completion text"
        reason="prompt and completion content is outside this contract by policy"
        :source="EXPLORE_TRACE_DETAIL_CONTRACT"
      />
    </div>

    <div v-else-if="tab === 'evidence'" role="tabpanel" aria-label="Evidence record" class="px-4 py-3">
      <ExploreRunEvidencePanel :detail="detail" />
    </div>

    <div v-else-if="tab === 'assembly'" role="tabpanel" aria-label="Assembly timings" class="px-4 py-3">
      <ExploreRunAssemblyPanel :detail="detail" />
    </div>

    <div v-else role="tabpanel" aria-label="Tool calls" class="px-4 py-3">
      <ExploreRunToolsPanel :detail="detail" />
    </div>
  </IxPanel>
</template>
