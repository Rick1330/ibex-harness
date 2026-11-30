<script setup lang="ts">
import { Lock } from "@lucide/vue"
import SettingsRow from "./SettingsRow.vue"
import type { SettingsValue } from "@/lib/settings-content"

/**
 * A section's effective-state rows (board 40 `.kv`).
 *
 * Every row is a readout: the value sits on the right in mono, the reason it is
 * what it is sits underneath where the fixture records one, and the lock icon
 * says the console will not change it. Owner, change time and audit event are
 * printed when the fixture carries them, because configuration without that
 * trail is not authoritative.
 */
withDefaults(
  defineProps<{
    rows: SettingsValue[]
    /** `danger-zone` rows show no lock: the control is absent, not merely disabled. */
    showLock?: boolean
  }>(),
  { showLock: true },
)

const TONE: Record<NonNullable<SettingsValue["tone"]>, "default" | "ok" | "warn" | "crit" | "neutral"> = {
  default: "default",
  ok: "ok",
  warn: "warn",
  crit: "crit",
  muted: "neutral",
  neutral: "neutral",
}
</script>

<template>
  <div class="divide-y divide-line-subtle">
    <SettingsRow
      v-for="row in rows"
      :key="row.label"
      :label="row.label"
      :hint="row.hint"
      :value="row.value"
      :owner="row.owner"
      :changed-at="row.changedAt"
      :audit="row.audit"
      :tone="TONE[row.tone ?? 'default']"
      :show-lock="showLock"
    >
      <span class="rounded-md border border-line-subtle bg-raised px-2 py-1 font-mono text-[0.6875rem] text-fg-1">
        {{ row.value }}
      </span>
      <Lock v-if="showLock" :size="12" :stroke-width="1.8" class="text-fg-off" aria-hidden="true" />
    </SettingsRow>
  </div>
</template>
