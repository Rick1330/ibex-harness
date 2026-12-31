<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue"
import { Archive, CirclePause, Play } from "@lucide/vue"
import {
  AGENT_ACTION_META,
  agentLifecycleActions,
  agentMutationSuccessMessage,
  describeAgentMutationError,
  isSessionNotVerified,
  isValidStepUpCode,
  newIdempotencyKey,
  type AgentMutationAction,
  type AgentMutationErrorView,
} from "@/lib/agent-mutation"
import { useOperatorContext } from "@/composables/useOperatorData"
import type { OperatorAgent } from "~~/shared/operator/contracts"

/**
 * Agent lifecycle actions (P0-05): Activate, Pause, Archive.
 *
 * Buttons exist only for transitions the API accepts from the current status;
 * an unexpected status offers no action at all. Every action opens the native
 * `<dialog>` with the consequence copy and a 6-digit TOTP field. The code is
 * held only in component memory, cleared on close, success and failure, and is
 * never put in the URL or storage. The UI never changes status optimistically:
 * the returned `OperatorAgent` is emitted to the shared detail state.
 */
const props = defineProps<{ agent: OperatorAgent }>()
const emit = defineEmits<{ updated: [agent: OperatorAgent] }>()

const context = useOperatorContext()
const role = computed(() => context.data.value?.role ?? null)

const actions = computed(() => agentLifecycleActions(props.agent.status))

const ACTION_ICONS: Record<AgentMutationAction, unknown> = {
  activate: Play,
  pause: CirclePause,
  archive: Archive,
}

const root = ref<HTMLDivElement | null>(null)
const dialog = ref<HTMLDialogElement | null>(null)
const codeInput = ref<HTMLInputElement | null>(null)
const trigger = ref<HTMLElement | null>(null)

const selected = ref<AgentMutationAction | null>(null)
const code = ref("")
const submitting = ref(false)
const error = ref<AgentMutationErrorView | null>(null)
const notice = ref("")
const idempotencyKey = ref<string | null>(null)

const meta = computed(() => (selected.value ? AGENT_ACTION_META[selected.value] : null))
const dialogTitle = computed(() =>
  meta.value ? `${meta.value.label} ${props.agent.name}` : "Agent action",
)

function openAction(action: AgentMutationAction, event: MouseEvent): void {
  trigger.value = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
  selected.value = action
  code.value = ""
  error.value = null
  notice.value = ""
  idempotencyKey.value = newIdempotencyKey()
  const element = dialog.value
  if (element && !element.open) element.showModal()
  void nextTick(() => codeInput.value?.focus())
}

function closeDialog(): void {
  if (submitting.value) return
  const element = dialog.value
  if (element?.open) element.close()
  const previous = trigger.value
  trigger.value = null
  selected.value = null
  code.value = ""
  error.value = null
  idempotencyKey.value = null
  void nextTick(() => {
    if (previous?.isConnected) {
      previous.focus()
      return
    }
    root.value?.querySelector<HTMLButtonElement>("button")?.focus()
  })
}

function onBackdrop(event: MouseEvent): void {
  if (event.target === dialog.value) closeDialog()
}

function onCodeInput(event: Event): void {
  const target = event.target as HTMLInputElement
  code.value = target.value.replace(/\D/g, "").slice(0, 6)
  target.value = code.value
}

async function csrfHeader(): Promise<string | null> {
  try {
    const bootstrap = await $fetch<{ csrf_token?: string | null }>(
      "/api/operator/session/bootstrap",
    )
    return bootstrap?.csrf_token ?? null
  } catch (caught) {
    // Only an explicit 401/403 means the session could not be verified. A
    // network failure or 5xx is a real bootstrap failure: rethrow so the outer
    // catch maps its actual cause instead of inviting a pointless re-sign-in.
    if (isSessionNotVerified(caught)) return null
    throw caught
  }
}

async function submit(): Promise<void> {
  const action = selected.value
  if (!action || submitting.value) return

  const value = code.value.trim()
  if (!isValidStepUpCode(value)) {
    error.value = {
      kind: "invalid-code",
      message: "Enter the 6-digit authentication code.",
      code: null,
    }
    await nextTick()
    codeInput.value?.focus()
    return
  }

  submitting.value = true
  error.value = null
  let applied = false
  try {
    const csrf = await csrfHeader()
    if (!csrf) {
      error.value = {
        kind: "sign-in",
        message: "Your session could not be verified. Sign in again to change this agent.",
        code: null,
      }
      code.value = ""
    } else {
      const headers: Record<string, string> = { "X-CSRF-Token": csrf }
      if (idempotencyKey.value) headers["Idempotency-Key"] = idempotencyKey.value
      const updated = await $fetch<OperatorAgent>(
        `/api/operator/agents/${encodeURIComponent(props.agent.id)}/${action}`,
        {
          method: "POST",
          headers,
          body: { code: value },
        },
      )
      notice.value = agentMutationSuccessMessage(updated)
      emit("updated", updated)
      applied = true
    }
  } catch (caught) {
    error.value = describeAgentMutationError(caught)
    code.value = ""
  } finally {
    submitting.value = false
  }

  if (applied) {
    closeDialog()
    return
  }
  if (error.value) {
    await nextTick()
    codeInput.value?.focus()
  }
}

watch(
  () => props.agent.status,
  () => {
    if (selected.value && !actions.value.includes(selected.value)) {
      if (!submitting.value) closeDialog()
    }
  },
)
</script>

<template>
  <div ref="root" class="contents">
    <template v-if="actions.length">
      <button
        v-for="action in actions"
        :key="action"
        type="button"
        class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
        :class="AGENT_ACTION_META[action].destructive ? '!border-crit/40 !text-crit' : ''"
        :aria-label="`${AGENT_ACTION_META[action].label} ${agent.name}`"
        @click="openAction(action, $event)"
      >
        <component
          :is="ACTION_ICONS[action]"
          :size="13"
          :stroke-width="1.9"
          aria-hidden="true"
        />
        {{ AGENT_ACTION_META[action].label }}
      </button>
    </template>
    <span class="sr-only" role="status" aria-live="polite">{{ notice }}</span>

    <dialog
      ref="dialog"
      class="fixed inset-0 z-50 m-auto w-[min(30rem,calc(100vw-2rem))] rounded-lg border border-line bg-overlay p-0 text-fg-1 shadow-2xl backdrop:bg-black/55"
      aria-labelledby="agent-lifecycle-title"
      :aria-busy="submitting ? 'true' : 'false'"
      @click="onBackdrop"
      @cancel.prevent="closeDialog"
    >
      <form v-if="meta" class="flex flex-col" @submit.prevent="submit">
        <div class="flex flex-col gap-1 border-b border-line-subtle px-4 py-3">
          <h2 id="agent-lifecycle-title" class="text-sm font-semibold">{{ dialogTitle }}</h2>
          <p class="text-xs leading-5 text-fg-2">{{ meta.consequence }}</p>
        </div>

        <div class="flex flex-col gap-2 px-4 py-3">
          <p v-if="role" class="text-[0.6875rem] leading-4 text-fg-3">
            Signed in as {{ role }}. Organization owner or admin with settings-write permission is
            required; the server is authoritative.
          </p>
          <label for="agent-lifecycle-code" class="text-xs font-medium text-fg-2">
            6-digit authentication code
          </label>
          <input
            id="agent-lifecycle-code"
            ref="codeInput"
            :value="code"
            class="ix-input font-mono tracking-[0.2em]"
            type="text"
            inputmode="numeric"
            pattern="[0-9]{6}"
            maxlength="6"
            autocomplete="one-time-code"
            :disabled="submitting"
            :aria-invalid="error ? 'true' : 'false'"
            :aria-describedby="error ? 'agent-lifecycle-error' : undefined"
            @input="onCodeInput"
          >
          <p
            v-if="error"
            id="agent-lifecycle-error"
            role="alert"
            class="rounded-md border border-crit/40 bg-crit-tint/40 px-2.5 py-2 text-xs leading-5 text-crit"
          >
            {{ error.message }}
          </p>
        </div>

        <div class="flex justify-end gap-2 border-t border-line-subtle px-4 py-3">
          <button
            type="button"
            class="ix-button-secondary"
            :disabled="submitting"
            @click="closeDialog"
          >
            Cancel
          </button>
          <button
            type="submit"
            class="ix-button-primary"
            :class="meta.destructive ? '!border-crit !bg-crit !text-canvas' : ''"
            :disabled="submitting"
            :aria-busy="submitting ? 'true' : 'false'"
          >
            {{ submitting ? `${meta.label}…` : meta.confirmLabel }}
          </button>
        </div>
      </form>
    </dialog>
  </div>
</template>
