<script setup lang="ts">
import { computed } from "vue"
import { useRoute } from "vue-router"
import ErasureReceiptView from "@/components/console/evidence/detail/ErasureReceiptView.vue"
import { useOperatorEvidenceDeletions } from "@/composables/useOperatorData"
import { evidenceDeletionsParams } from "~~/shared/operator/evidence-query"

/**
 * The erasure receipt (board 36).
 *
 * The route parameter is an erasure job id. The deletion contract is
 * window-scoped and returns at most the latest 20 jobs, so the receipt reads the
 * widest window the contract offers (30 days) and reports a job outside it as
 * "not in the recorded window" rather than reconstructing it.
 */
const route = useRoute()
const receiptId = computed(() => String(route.params.receiptId ?? ""))

/** The contract's widest window: a receipt a reader follows is rarely from today. */
const RANGE = "30d" as const

const deletionsState = useOperatorEvidenceDeletions(() => evidenceDeletionsParams(RANGE))

useHead(() => ({
  title: `Erasure receipt ${receiptId.value} · Evidence · IBEX Console`,
}))
</script>

<template>
  <ErasureReceiptView
    :receipt-id="receiptId"
    :deletions="deletionsState.data.value ?? null"
    :error="deletionsState.error.value ?? null"
    :pending="deletionsState.status.value === 'pending'"
    @refresh="deletionsState.refresh()"
  />
</template>
