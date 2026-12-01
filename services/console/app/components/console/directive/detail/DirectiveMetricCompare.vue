<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import DirectiveNotExposedChip from "../DirectiveNotExposedChip.vue"

/**
 * "Metric compare" (board 32, right column; board 31 draws the same panel with
 * two more rows).
 *
 * Every row the board draws — error rate, p95 latency, escalations, tokens per
 * run, packed memories, complete capture — is a per-version outcome metric, and
 * no contract serves one. The panel keeps the board's rows and puts the dashed
 * marker where the value would be, rather than a dash or a plausible number.
 */
const props = withDefaults(
  defineProps<{
    fromLabel: string
    toLabel: string
    /** `rail` is board 31's five-row panel; the default is board 32's three. */
    variant?: "rail" | "detail"
  }>(),
  { variant: "detail" },
)

const rows = computed(() =>
  props.variant === "rail"
    ? [
        { label: "Error rate", source: "operator.directives.version-metrics" },
        { label: "p95 latency", source: "operator.directives.version-metrics" },
        { label: "Tokens / run", source: "operator.directives.version-metrics" },
        { label: "Packed memories", source: "operator.directives.context" },
        { label: "Complete capture", source: "operator.directives.outcomes" },
      ]
    : [
        { label: "Error rate", source: "operator.directives.version-metrics" },
        { label: "p95 latency", source: "operator.directives.version-metrics" },
        { label: "Escalations", source: "operator.directives.outcomes" },
      ],
)
</script>

<template>
  <IxPanel title="Metric compare" :sub="`${fromLabel} vs ${toLabel}`">
    <dl class="flex flex-col">
      <div
        v-for="row in rows"
        :key="row.label"
        class="flex h-8 items-center justify-between gap-3 border-b border-line-subtle last:border-b-0"
      >
        <dt class="text-[0.84375rem] text-fg-3">{{ row.label }}</dt>
        <dd>
          <DirectiveNotExposedChip label="no metric" reason="per-version outcomes are not served" :source="row.source" />
        </dd>
      </div>
    </dl>
  </IxPanel>
</template>
