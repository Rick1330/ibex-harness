<script setup lang="ts">
import { computed } from "vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import LiveSessionDetailView from "@/components/console/session/live/LiveSessionDetailView.vue"
import { operatorFailureDetail } from "@/lib/operator-error"
import { failureMeta } from "@/lib/session-read"
import { conversationContent, useProposedConversation } from "@/lib/session-content"
import {
  SESSION_TABS,
  memoryActivity,
  sessionDetailTitle,
  useProposedSessionMemory,
  useSessionDetail,
} from "@/lib/session-detail"

/**
 * The session detail shell (plan D6: `[sessionId].vue` is the parent).
 *
 * It owns the live read, the entity header and the tab row; each tab is a child
 * route rendered by `NuxtPage`. The shell resolves the proposed conversation and
 * memory contracts too, because the header title and the `Memories` badge belong
 * to it — the tabs resolve the same cache keys, so nothing is fetched twice and
 * the SSR payload carries each resolution once.
 *
 * A failed read renders the verdict here and no `NuxtPage`: a tab cannot show a
 * record the shell could not read, and no fixture is substituted.
 */
const read = useSessionDetail()
const conversation = useProposedConversation()
const memory = useProposedSessionMemory()

const activity = computed(() =>
  memoryActivity(
    conversation.data,
    { content: memory.content, events: memory.events },
    memory.retrievals,
    conversation.data.session_id,
  ),
)

/**
 * The `h1`: the conversation title on four tabs, the served record id on Raw.
 *
 * The title is proposed contract text, so it is only used when that proposed
 * contract is this session's record; otherwise the header keeps the record's own
 * identity rather than printing a fixture title onto a live session.
 */
const title = computed(() =>
  sessionDetailTitle({
    tab: read.tab,
    sessionId: read.sessionId,
    conversationSessionId: conversation.data.session_id,
    proposedTitle: conversationContent(conversation.data).title,
  }),
)

const tabLabel = computed(() => SESSION_TABS.find((tab) => tab.id === read.tab)?.label ?? "Conversation")
const failureDetail = computed(() => operatorFailureDetail(read.error))

useHead(() => ({
  title: `${tabLabel.value} · Session ${read.sessionId.slice(0, 8)} · IBEX Console`,
}))
</script>

<template>
  <LiveSessionDetailView
    v-if="read.session || read.loading"
    :session-id="read.sessionId"
    :session="read.session"
    :return-to="read.returnTo"
    :tab="read.tab"
    :title="title"
    :agent-name="read.agentName"
    :memory-count="activity.distinct"
    :loading="read.loading"
  >
    <NuxtPage v-if="read.session" />
  </LiveSessionDetailView>

  <div v-else class="flex min-w-0 flex-col gap-4">
    <NuxtLink
      :to="read.returnTo"
      class="inline-flex w-fit rounded-sm text-xs text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
    >
      ← Back to sessions
    </NuxtLink>

    <IxVerdict
      v-if="read.notFound"
      tone="unknown"
      eyebrow="Live operator read"
      title="Session not found"
      body="This session does not exist in the current organization, was logically deleted, or the operator session cannot see it."
      :meta="failureMeta(read.failure)"
    />
    <IxVerdict
      v-else-if="read.authStatus === 401"
      tone="unavailable"
      eyebrow="Live operator read"
      title="An operator session is required to read this session"
      body="Sign in with a session that can read this organization. No fixture record is substituted."
      :meta="failureMeta(read.failure)"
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
      title="This session cannot read this session record"
      body="The signed-in session lacks the operator.sessions.read.v1 grant. Signing in again does not grant it; an owner has to change the role."
      :meta="failureMeta(read.failure)"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="read.retry">Retry</button>
      </template>
    </IxVerdict>
    <IxVerdict
      v-else
      tone="unavailable"
      eyebrow="Live operator read"
      title="Session record unavailable"
      :body="failureDetail"
      :meta="failureMeta(read.failure)"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="read.retry">Retry</button>
      </template>
    </IxVerdict>
  </div>
</template>
