<script setup lang="ts">
import { computed, nextTick, ref } from "vue"
import { useRoute, useRouter } from "vue-router"
import { AlertTriangle, CheckCircle2, LockKeyhole } from "@lucide/vue"
import {
  LOGIN_FOOTER_LEFT,
  LOGIN_FOOTER_RIGHT,
  LOGIN_HELP,
  failureFeedback,
  nextTargetLabel,
  parseLoginPreviewState,
  previewChrome,
  previewFeedback,
  previewNotice,
  type LoginFeedback,
} from "@/lib/login-view"
import { footerNavigation, safeLoginNext } from "@/lib/navigation"

/**
 * The sign-in page (boards 07/08), outside the console shell.
 *
 * Security boundary notes:
 * - The PAT is posted once, in the body, to the same-origin BFF route. It is
 *   never placed in a URL, storage, or a log, and it is cleared on success.
 * - `next` is sanitised only by `safeLoginNext`; this page adds no second path
 *   that trusts the query value.
 * - `?state=` is the dev-only board-08 switch. Accepted values:
 *   `empty`, `invalid`, `forbidden`, `expired`, `rate-limited`, `unavailable`,
 *   `not-connected`, `submitting`; `?state=console` opens the board-10 gallery.
 *   It changes presentation only and is rejected by `parseLoginPreviewState`
 *   when `import.meta.dev` is false. It cannot skip the empty check, the
 *   request, or the BFF's validation. "Exit preview" returns to `/login`.
 * - A preview that shows a filled field draws a decorative dot overlay; the
 *   input holds no value, so no token is invented or pre-filled.
 */
definePageMeta({ layout: false })
useHead({ title: "Sign in · IBEX Console" })

const route = useRoute()
const router = useRouter()

const dev = import.meta.dev
const pat = ref("")
const submitting = ref(false)
const emptyError = ref(false)
const requestError = ref<unknown>(null)
const previewDismissed = ref(false)
const inputRef = ref<HTMLInputElement | null>(null)

const nextTarget = computed(() => safeLoginNext(route.query.next))
const nextLabel = computed(() => nextTargetLabel(nextTarget.value))

const previewState = computed(() => parseLoginPreviewState(route.query.state, dev))
const chrome = computed(() => {
  const state = previewState.value
  if (!state || previewDismissed.value) return null
  return previewChrome(state)
})

const feedback = computed<LoginFeedback | null>(() => {
  if (emptyError.value) return previewFeedback("empty")
  if (requestError.value) return failureFeedback(requestError.value)
  if (!previewDismissed.value) {
    const state = previewState.value
    if (state) return previewFeedback(state)
  }
  return null
})

// The above-field notice (board 08 "Session ended"). It is not a field error:
// nothing in the token is wrong, so the input keeps its normal border.
const notice = computed(() => {
  if (previewDismissed.value) return null
  const state = previewState.value
  return state ? previewNotice(state) : null
})

const fieldInvalid = computed(() => feedback.value?.invalidField ?? false)
const fieldMasked = computed(() => chrome.value?.masked ?? false)
const fieldDimmed = computed(() => chrome.value?.dimmed ?? false)
const fieldDisabled = computed(() => submitting.value || (chrome.value?.disabled ?? false))
const buttonLabel = computed(() =>
  submitting.value ? "Signing in…" : (chrome.value?.submitLabel ?? "Sign in"),
)
// Board 08 draws the submit control disabled for the in-flight state and for
// the not-connected deployment state. Every other preview leaves it enabled:
// pressing it runs the real empty check, never a fake success.
const buttonDisabled = computed(
  () => submitting.value || (!previewDismissed.value && (chrome.value?.submitDisabled ?? false)),
)
const describedBy = computed(() =>
  feedback.value ? "operator-pat-help operator-pat-error" : "operator-pat-help",
)
const feedbackIcon = computed(() => {
  const icon = feedback.value?.icon
  if (icon === "alert") return AlertTriangle
  if (icon === "check") return CheckCircle2
  return null
})
// The only notice with an icon is the signed-out check; the return-target
// notice holds its own lock mark because it renders a mono target beside it.
const noticeIcon = computed(() => (notice.value ? CheckCircle2 : null))

/**
 * The board gallery (`?state=console`) is a developer-only review surface: it
 * renders the shared in-console components, which no route below them owns yet.
 * It is not one of the state previews, and it is unreachable in a built app.
 */
const gallery = computed(() => dev && route.query.state === "console")

async function submit(): Promise<void> {
  if (submitting.value) return
  previewDismissed.value = true
  requestError.value = null
  const token = pat.value.trim()
  if (!token) {
    emptyError.value = true
    await nextTick()
    inputRef.value?.focus()
    return
  }

  emptyError.value = false
  submitting.value = true
  try {
    // The PAT travels once, in the body, to the same-origin BFF route. It is
    // never placed in a URL, storage, or a log, and is cleared from the field.
    await $fetch("/api/operator/session/login", {
      method: "POST",
      body: { pat: token },
    })
    pat.value = ""
    await router.replace(nextTarget.value)
  } catch (error) {
    // The BFF returns a stable message for 401/403; never echo the token.
    requestError.value = error
    await nextTick()
    inputRef.value?.focus()
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="flex min-h-svh flex-col bg-canvas">
    <header class="flex h-14 flex-none items-center justify-between px-4 sm:px-7">
      <span class="flex items-center gap-2 font-mono text-[11.5px] tracking-[0.06em] text-fg-3">
        <IxDot tone="ok" />
        LOCAL · READ-ONLY
      </span>
      <nav class="flex items-center gap-4 text-[13px] text-fg-3" aria-label="Support">
        <a
          v-for="item in footerNavigation"
          :key="item.href"
          :href="item.href"
          target="_blank"
          rel="noreferrer"
          class="hover:text-fg-1"
        >
          {{ item.label }}
        </a>
      </nav>
    </header>

    <main class="flex flex-1 flex-col items-center justify-center px-4 py-10">
      <div v-if="chrome" class="mb-4 w-full max-w-[420px]">
        <div class="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <span class="text-[13px] font-medium text-fg-1">{{ chrome.meta.label }}</span>
          <span class="text-[12px] text-fg-3">{{ chrome.meta.note }}</span>
        </div>
        <div class="mt-1 flex flex-wrap items-baseline gap-x-3 font-mono text-[10.5px] uppercase tracking-[0.06em] text-fg-3">
          <span>State preview · ?state={{ previewState }}</span>
          <NuxtLink to="/login" class="normal-case tracking-normal underline underline-offset-2 hover:text-fg-1">
            Exit preview
          </NuxtLink>
        </div>
      </div>

      <section class="ix-login-card" aria-labelledby="login-title">
        <div class="mb-[22px] flex items-center gap-3">
          <span class="ix-login-mark" aria-hidden="true">
            <span class="ix-login-mark-letter">I</span>
          </span>
          <div class="flex min-w-0 flex-col">
            <h1 id="login-title" class="text-[17px] leading-6 font-semibold tracking-[-0.02em] text-fg-1">
              Sign in to IBEX Console
            </h1>
            <span class="text-[12px] text-fg-3">Operator workspace</span>
          </div>
        </div>

        <form class="flex flex-col gap-4" novalidate @submit.prevent="submit">
          <div v-if="nextLabel" class="ix-login-notice" role="status">
            <LockKeyhole :size="14" :stroke-width="1.75" aria-hidden="true" />
            <span>Sign in to continue to</span>
            <span class="truncate font-mono text-fg-1">{{ nextLabel }}</span>
          </div>

          <div v-if="notice" class="ix-login-notice" role="status">
            <component
              :is="noticeIcon"
              v-if="noticeIcon"
              :size="14"
              :stroke-width="1.75"
              aria-hidden="true"
            />
            <span>{{ notice.message }}</span>
          </div>

          <div class="flex flex-col gap-1.5">
            <label for="operator-pat" class="text-[12.5px] font-medium text-fg-2">
              Personal access token
            </label>
            <div
              class="ix-login-field"
              :data-invalid="fieldInvalid ? 'true' : undefined"
              :data-tone="fieldInvalid ? feedback?.tone : undefined"
              :data-masked="fieldMasked ? 'true' : undefined"
              :data-dimmed="fieldDimmed ? 'true' : undefined"
            >
              <input
                id="operator-pat"
                ref="inputRef"
                v-model="pat"
                type="password"
                name="pat"
                autocomplete="off"
                autocapitalize="none"
                spellcheck="false"
                class="ix-login-input"
                :disabled="fieldDisabled"
                :aria-invalid="fieldInvalid"
                :aria-describedby="describedBy"
              >
              <span v-if="fieldMasked" class="ix-login-mask" aria-hidden="true">
                ••••••••••••••••••••••••••
              </span>
            </div>
            <p id="operator-pat-help" class="text-[12px] leading-[17px] text-fg-3">
              {{ LOGIN_HELP }}
            </p>
          </div>

          <p
            v-if="feedback"
            id="operator-pat-error"
            class="ix-login-feedback"
            :data-tone="feedback.tone"
            role="alert"
            aria-live="polite"
          >
            <component
              :is="feedbackIcon"
              v-if="feedbackIcon"
              :size="15"
              :stroke-width="1.75"
              aria-hidden="true"
            />
            <span>{{ feedback.message }}</span>
          </p>

          <button type="submit" class="ix-login-submit" :disabled="buttonDisabled">
            {{ buttonLabel }}
          </button>
        </form>
      </section>

      <section v-if="gallery" class="mt-10 w-full max-w-5xl" aria-labelledby="auth-gallery-title">
        <div class="mb-3 flex flex-wrap items-center gap-2">
          <h2 id="auth-gallery-title" class="text-sm font-semibold text-fg-1">
            In-console auth states
          </h2>
          <IxChip mono dashed>Preview · board 10</IxChip>
          <span class="text-[12px] text-fg-3">
            Rendered on the sign-in route for review only; production never reaches this section.
          </span>
        </div>
        <div class="grid gap-3 lg:grid-cols-2">
          <AuthVerdict :status="401" resource="sessions" contract="operator.sessions.read.v1" />
          <AuthVerdict :status="403" resource="evidence" contract="operator.evidence.summary.v1" />
          <div class="flex flex-col gap-2">
            <div class="flex items-center gap-2">
              <span class="text-[12.5px] text-fg-2">Session expiring</span>
              <IxProposedChip subject="session expiry" />
            </div>
            <AuthSessionBanner state="expiring" :minutes-remaining="14" provisional />
          </div>
          <div class="flex flex-col gap-2">
            <span class="text-[12.5px] text-fg-2">Session ended</span>
            <AuthSessionBanner state="ended" />
          </div>
          <div class="flex flex-col gap-2 lg:col-span-2">
            <span class="text-[12.5px] text-fg-2">Session expiry, no served contract</span>
            <AuthSessionBanner state="expiring" />
          </div>
          <div class="flex flex-col gap-2">
            <span class="text-[12.5px] text-fg-2">Read-only role chip</span>
            <div class="flex items-center gap-3 rounded-lg border border-line bg-surface px-3 py-2">
              <AuthRoleChip role="owner" />
              <AuthRoleChip :role="null" />
            </div>
          </div>
        </div>
      </section>
    </main>

    <footer
      class="flex h-9 flex-none items-center justify-between gap-4 border-t border-line-subtle px-4 font-mono text-[11.5px] tracking-[0.06em] text-fg-3 sm:px-7"
    >
      <span>{{ LOGIN_FOOTER_LEFT }}</span>
      <span class="hidden sm:inline">{{ LOGIN_FOOTER_RIGHT }}</span>
    </footer>
  </div>
</template>

<style scoped>
.ix-login-card {
  width: 100%;
  max-width: 420px;
  border: 1px solid var(--ix-line);
  border-radius: 14px;
  padding: 1.75rem;
  background: var(--ix-surface);
  box-shadow: 0 1px 0 color-mix(in srgb, var(--ix-fg-1) 4%, transparent);
}

.ix-login-mark {
  position: relative;
  display: inline-flex;
  width: 2rem;
  height: 2rem;
  flex: none;
  align-items: center;
  justify-content: center;
  border-radius: 7px;
  background: var(--ix-fg-1);
}

.ix-login-mark::after {
  content: "";
  position: absolute;
  top: -2px;
  right: -2px;
  width: 7px;
  height: 7px;
  border-radius: 9999px;
  background: var(--ix-signal);
}

.ix-login-mark-letter {
  font-size: 1rem;
  font-weight: 700;
  line-height: 1;
  color: var(--ix-canvas);
}

.ix-login-field {
  position: relative;
}

.ix-login-field[data-dimmed="true"] {
  opacity: 0.6;
}

.ix-login-input {
  width: 100%;
  height: 2.5rem;
  border: 1px solid var(--ix-line-strong);
  border-radius: 8px;
  padding: 0 0.75rem;
  background: var(--ix-canvas);
  font-family: var(--font-mono);
  font-size: 0.875rem;
  letter-spacing: 0.08em;
  color: var(--ix-fg-1);
}

.ix-login-input:focus-visible {
  border-color: var(--ix-accent);
}

.ix-login-input:disabled {
  cursor: not-allowed;
}

.ix-login-field[data-invalid="true"][data-tone="crit"] .ix-login-input {
  border-color: var(--ix-crit);
}

.ix-login-field[data-invalid="true"][data-tone="warn"] .ix-login-input {
  border-color: var(--ix-warn);
}

.ix-login-field[data-masked="true"] .ix-login-input {
  color: transparent;
  caret-color: transparent;
}

.ix-login-mask {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  overflow: hidden;
  padding: 0 0.75rem;
  font-family: var(--font-mono);
  font-size: 0.875rem;
  letter-spacing: 0.08em;
  color: var(--ix-fg-1);
  white-space: nowrap;
  pointer-events: none;
}

.ix-login-notice {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  border: 1px solid var(--ix-line);
  border-radius: 8px;
  padding: 0.5625rem 0.75rem;
  background: var(--ix-raised);
  font-size: 0.8125rem;
  color: var(--ix-fg-2);
}

.ix-login-notice svg {
  flex: none;
}

.ix-login-feedback {
  display: flex;
  align-items: flex-start;
  gap: 0.5rem;
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 0.5625rem 0.75rem;
  font-size: 0.8125rem;
  line-height: 1.1875rem;
}

.ix-login-feedback[data-tone="crit"] {
  border-color: color-mix(in srgb, var(--ix-crit) 40%, transparent);
  background: var(--ix-crit-tint);
  color: var(--ix-crit-ink);
}

.ix-login-feedback[data-tone="warn"] {
  border-color: color-mix(in srgb, var(--ix-warn) 40%, transparent);
  background: var(--ix-warn-tint);
  color: var(--ix-warn-ink);
}

.ix-login-feedback svg {
  flex: none;
  margin-top: 0.125rem;
}

.ix-login-submit {
  display: flex;
  height: 2.5rem;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  background: var(--ix-accent);
  color: var(--ix-accent-ink);
  font-size: 0.875rem;
  font-weight: 600;
  transition: opacity 120ms ease, background-color 120ms ease;
}

.ix-login-submit:hover:not(:disabled) {
  background: color-mix(in srgb, var(--ix-accent) 88%, var(--ix-fg-1));
}

.ix-login-submit:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

@media (max-width: 420px) {
  .ix-login-card {
    padding: 1.25rem;
  }
}
</style>
