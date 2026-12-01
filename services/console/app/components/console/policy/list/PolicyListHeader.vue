<script setup lang="ts">
import { ref } from "vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import type { PolicySnapshot } from "@/lib/policy-preview"

defineProps<{
  snapshot: PolicySnapshot
  ruleCount: number
}>()

const about = ref<InstanceType<typeof ConsolePageHeader> | null>(null)

function openAbout(): void {
  about.value?.openAbout()
}

defineExpose({ openAbout })
</script>

<template>
  <ConsolePageHeader
    ref="about"
    title="Policies"
    state="illustrative"
    verdict="Every value on this page is an illustrative fixture."
    contract="operator.policies.snapshots.v1 [NEEDS-BACKEND]"
    scope="org_demo_42 · workspace ws_42"
    range="Four illustrative snapshots, 11–27 Oct 2026"
    coverage="Preview fixtures · no policy read model connected"
  >
    <!-- Board 33: the one-line question this surface answers. The board's header
         has no actions, so none render here. -->
    <div class="text-sm text-fg-3">Which rules were in force when this ran?</div>
  </ConsolePageHeader>
</template>
