<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from '#imports'
import { tokenizeCodeLine } from '~/utils/code'

const commands = [
  'git clone https://github.com/Rick1330/ibex-harness.git',
  'cd ibex-harness',
  'export IBEX_ENV=development',
  'export POSTGRES_DSN=postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable',
  'export REDIS_URL=redis://localhost:6379/0',
  'export IBEX_AUTH_GRPC_ADDR=127.0.0.1:9091',
  'export IBEX_AUTH_VALIDATE_TIMEOUT=2s',
  'export IBEX_LLM_MODE=mock',
  'make compose-dev-up',
  'make db-migrate',
  'make db-seed',
].join('\n')

const copied = ref(false)
const copyFailed = ref(false)
const lines = computed(() => commands.split('\n').map(line => ({
  tokens: tokenizeCodeLine(line, 'shell'),
})))
let copiedTimer: ReturnType<typeof setTimeout> | undefined
let copyAttempt = 0

async function copyCommands() {
  const attempt = ++copyAttempt
  try {
    await navigator.clipboard.writeText(commands)
  } catch {
    if (attempt !== copyAttempt) return
    copied.value = false
    copyFailed.value = true
    clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => {
      copyFailed.value = false
    }, 4000)
    return
  }

  // A slower earlier attempt must not overwrite the status of the latest one.
  if (attempt !== copyAttempt) return
  copyFailed.value = false
  copied.value = true
  clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => {
    copied.value = false
  }, 1600)
}

onBeforeUnmount(() => clearTimeout(copiedTimer))

const feedback = computed(() => {
  if (copyFailed.value) return ['Copy failed', 'Copy failed; select commands manually', 'Could not copy commands. Select them manually.']
  if (copied.value) return ['Copied', 'Copied quickstart commands', 'Commands copied']
  return ['Copy all', 'Copy all quickstart commands', '']
})
</script>
<template>
  <section id="quickstart" class="feature" aria-labelledby="local-title">
    <div>
      <small>Local development</small>
      <h2 id="local-title">Try a mock completion.</h2>
      <p>Use a disposable development database. These commands start the infrastructure and workers, apply migrations and seed test credentials.</p>
      <p>Start auth and proxy in separate terminals with the same environment. The guide includes the test token and agent ID for your first request.</p>
      <NuxtLink to="/docs/getting-started/quickstart">Follow the local setup →</NuxtLink>
    </div>
        <div class="landing-code quickstart-code">
          <div class="landing-code-bar">
            <span class="landing-code-label">
              <LandingGlyph name="terminal" class="size-3" />
              quickstart.sh
            </span>
            <button
              type="button"
              class="landing-code-copy"
              :class="{ 'is-copied': copied }"
              :aria-label="feedback[1]"
              title="Copy quickstart commands"
              @click="copyCommands"
            >
              <LandingGlyph :name="copied ? 'check' : 'copy'" class="size-3.5" />
              {{ feedback[0] }}
            </button>
          </div>

          <pre class="landing-code-body"><code><span
            v-for="(line, index) in lines"
            :key="index"
            class="landing-code-line"
          ><span class="landing-code-ln" aria-hidden="true">{{ String(index + 1).padStart(2, '0') }}</span><span class="landing-code-text"><span
              v-for="(token, tokenIndex) in line.tokens"
              :key="tokenIndex"
              class="landing-code-token"
              :class="`landing-code-token--${token.kind}`"
            >{{ token.text }}</span></span></span></code></pre>

      <span class="landing-code-sr" aria-live="polite">{{ feedback[2] }}</span>
    </div>
  </section>
</template>
<style scoped>
.quickstart-code { min-width: 0; }
</style>
