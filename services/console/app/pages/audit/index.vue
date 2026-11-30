<script setup lang="ts">
import { onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import AuditListView from "@/components/console/audit/list/AuditListView.vue"
import {
  auditLogViewQueryString,
  parseAuditLogView,
  serializeAuditLogView,
  type AuditLogViewState,
} from "@/lib/audit-view"

/**
 * Audit log: the URL is the state.
 *
 * The board's five filters — actor, action, target object, outcome and window —
 * are explicit parameters, so a copied link reproduces the view. A URL the page
 * cannot reproduce is rewritten to the state it was read as; nothing lingers in
 * the address bar that the table is not applying.
 */
const route = useRoute()
const router = useRouter()

const state = ref<AuditLogViewState>(stateFromQuery(route.query))

useHead({ title: "Audit log · IBEX Console" })

function strictStateFromQuery(query: Record<string, unknown>): AuditLogViewState | null {
  try {
    return parseAuditLogView(query, true)
  } catch {
    return null
  }
}

function stateFromQuery(query: Record<string, unknown>): AuditLogViewState {
  return strictStateFromQuery(query) ?? parseAuditLogView(query, false)
}

function serialized(value: AuditLogViewState): string {
  return auditLogViewQueryString(value)
}

function rewrite(value: AuditLogViewState): void {
  void router.replace({ query: Object.fromEntries(serializeAuditLogView(value)) }).catch(() => undefined)
}

onMounted(() => {
  if (!strictStateFromQuery(route.query)) rewrite(state.value)
})

watch(
  state,
  (next) => {
    if (!import.meta.client) return
    const current = strictStateFromQuery(route.query)
    if (current && serialized(next) === serialized(current)) return
    rewrite(next)
  },
  { deep: true },
)

watch(
  () => route.query,
  () => {
    if (route.path !== "/audit") return
    const strict = strictStateFromQuery(route.query)
    const parsed = strict ?? parseAuditLogView(route.query, false)
    if (strict && serialized(parsed) === serialized(state.value)) return
    state.value = parsed
  },
)
</script>

<template>
  <AuditListView :state="state" @update="state = $event" />
</template>
