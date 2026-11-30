<script setup lang="ts">
import { computed } from "vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import LiveMemoryDetailView from "@/components/console/memory/live/LiveMemoryDetailView.vue"
import { operatorFailureDetail } from "@/lib/operator-error"
import { memoryFailureMeta } from "@/lib/memory-read"
import { readableMemoryText, useProposedMemory } from "@/lib/memory-content"
import {
  MEMORY_TABS,
  memoryDetailTitle,
  memoryEventRows,
  useMemoryDetail,
} from "@/lib/memory-detail"

/**
 * The memory detail shell (plan D6: `[memoryId].vue` is the parent).
 *
 * It owns the live read, the entity header and the tab row; each tab is a child
 * route rendered by `NuxtPage`. The shell resolves the proposed memory contract
 * too, because the header title and the `History` badge belong to it — the tabs
 * resolve the same cache keys, so nothing is fetched twice and the SSR payload
 * carries each resolution once.
 *
 * A failed read renders the verdict here and no `NuxtPage`: a tab cannot show a
 * record the shell could not read, and no fixture is substituted.
 */
const read = useMemoryDetail()
const proposed = useProposedMemory()

const readable = computed(() => readableMemoryText(proposed.content))

/**
 * The `h1`: the remembered text when the proposed contract covers this memory,
 * the served record id otherwise. A fixture sentence must never be printed as a
 * real record's name.
 */
const title = computed(() =>
  memoryDetailTitle({
    memoryId: read.memoryId,
    proposedMemoryId: proposed.content.memory_id,
    proposedText: readable.value.text,
  }),
)

const historyCount = computed(() => memoryEventRows(proposed.events, proposed.content.memory_id).length)


const tabLabel = computed(() => MEMORY_TABS.find((tab) => tab.id === read.tab)?.label ?? "Overview")
const failureDetail = computed(() => operatorFailureDetail(read.error))

useHead(() => ({
  title: `${tabLabel.value} · Memory ${read.memoryId.slice(0, 8)} · IBEX Console`,
}))
</script>

<template>
  <LiveMemoryDetailView
    v-if="read.memory || read.loading"
    :memory-id="read.memoryId"
    :memory="read.memory"
    :return-to="read.returnTo"
    :tab="read.tab"
    :title="title"
    :agent-name="read.agentName"
    :history-count="historyCount"
    :loading="read.loading"
  >
    <NuxtPage v-if="read.memory" />
  </LiveMemoryDetailView>

  <div v-else class="flex min-w-0 flex-col gap-4">
    <NuxtLink
      :to="read.returnTo"
      class="inline-flex w-fit rounded-sm text-xs text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
    >
      ← Back to memories
    </NuxtLink>

    <IxVerdict
      v-if="read.notFound"
      tone="unknown"
      eyebrow="Live operator read"
      title="Memory not found"
      body="This memory does not exist in the current organization, was logically deleted, or the operator session cannot see it."
      :meta="memoryFailureMeta(read.failure)"
    />
    <IxVerdict
      v-else-if="read.authStatus === 401"
      tone="unavailable"
      eyebrow="Live operator read"
      title="An operator session is required to read this memory"
      body="Sign in with a session that can read this organization. No fixture record is substituted."
      :meta="memoryFailureMeta(read.failure)"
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
      title="This session cannot read this memory record"
      body="The signed-in session lacks the operator.memories.read.v1 grant. Signing in again does not grant it; an owner has to change the role."
      :meta="memoryFailureMeta(read.failure)"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="read.retry">Retry</button>
      </template>
    </IxVerdict>
    <IxVerdict
      v-else
      tone="unavailable"
      eyebrow="Live operator read"
      title="Memory record unavailable"
      :body="failureDetail"
      :meta="memoryFailureMeta(read.failure)"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="read.retry">Retry</button>
      </template>
    </IxVerdict>
  </div>
</template>
