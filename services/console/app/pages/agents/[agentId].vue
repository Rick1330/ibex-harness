<script setup lang="ts">
import { computed, watchEffect } from "vue"
import AgentDetailShell from "@/components/console/agent/detail/AgentDetailShell.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import { useAgentDetail } from "@/lib/agent-detail"
import { useBreadcrumbRecord } from "@/composables/useBreadcrumbRecord"
import { agentFailureMeta } from "@/lib/agent-read"
import { operatorFailureDetail } from "@/lib/operator-error"

/**
 * The agent detail shell (plan D6: `[agentId].vue` is the parent).
 *
 * It owns the live agent read, the entity header and the tab row; each tab is a
 * child route rendered by `NuxtPage`. A failed read renders the verdict here and
 * no `NuxtPage`: a tab cannot show a record the shell could not read, and no
 * fixture is substituted.
 */
const read = useAgentDetail()
const breadcrumb = useBreadcrumbRecord()

/**
 * The breadcrumb names this agent once the read has returned its name, and keeps
 * the address-bar id until then. Nothing extra is read for it: the label is the
 * one this shell already has, and a refused or not-found record republishes null
 * so the crumb keeps the id the request was made by.
 */
watchEffect(() => breadcrumb.publish(read.agentId, read.agent?.name ?? null))

const failureDetail = computed(() => operatorFailureDetail(read.error))

useHead(() => ({
  title: `${read.agent?.name ?? `Agent ${read.shortId}`} · Agents · IBEX Console`,
}))
</script>

<template>
  <AgentDetailShell
    v-if="read.agent || read.loading"
    :agent="read.agent"
    :return-to="read.returnTo"
    :tab="read.tab"
    :loading="read.loading"
  >
    <NuxtPage v-if="read.agent" />
  </AgentDetailShell>

  <div v-else class="flex min-w-0 flex-col gap-4">
    <NuxtLink
      :to="read.returnTo"
      class="inline-flex w-fit rounded-sm text-xs text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
    >
      ← Back to agents
    </NuxtLink>

    <IxVerdict
      v-if="read.notFound"
      tone="unknown"
      eyebrow="Live operator read"
      title="Agent not found"
      body="This agent does not exist in the current organization, or the operator session cannot see it."
      :meta="agentFailureMeta(read.failure)"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="read.retry">Retry</button>
      </template>
    </IxVerdict>
    <IxVerdict
      v-else-if="read.authStatus === 401"
      tone="unavailable"
      eyebrow="Live operator read"
      title="An operator session is required to read this agent"
      body="Sign in with a session that can read this organization. No fixture record is substituted."
      :meta="agentFailureMeta(read.failure)"
      sign-in
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="read.retry">Retry</button>
      </template>
    </IxVerdict>
    <IxVerdict
      v-else-if="read.authStatus === 403"
      tone="unavailable"
      eyebrow="Live operator read"
      title="This session cannot read this agent record"
      body="The signed-in session lacks the operator.agents.read.v1 grant. Signing in again does not grant it; an owner has to change the role."
      :meta="agentFailureMeta(read.failure)"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="read.retry">Retry</button>
      </template>
    </IxVerdict>
    <IxVerdict
      v-else
      tone="unavailable"
      eyebrow="Live operator read"
      title="Agent record unavailable"
      :body="failureDetail"
      :meta="agentFailureMeta(read.failure)"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="read.retry">Retry</button>
      </template>
    </IxVerdict>
  </div>
</template>
