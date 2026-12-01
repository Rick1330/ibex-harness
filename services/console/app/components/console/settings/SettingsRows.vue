<script setup lang="ts">
import IxKv, { type IxKvItem } from "@/components/ix/IxKv.vue"
import type { SettingsValue } from "@/lib/settings-content"

/**
 * A section's rows (board 40 `.kv`): label in `fg-3`, value in mono on the right,
 * 32px each. Every row is a readout — the console does not change it — so no row
 * carries a control.
 */
defineProps<{ rows: SettingsValue[] }>()

const TONE: Record<NonNullable<SettingsValue["tone"]>, NonNullable<IxKvItem["tone"]>> = {
  default: "default",
  ok: "ok",
  warn: "warn",
  crit: "crit",
  muted: "muted",
  neutral: "muted",
}

function itemsOf(rows: SettingsValue[]): IxKvItem[] {
  return rows.map((row) => ({
    label: row.label,
    value: row.value,
    mono: true,
    tone: TONE[row.tone ?? "default"],
  }))
}
</script>

<template>
  <IxKv :items="itemsOf(rows)" />
</template>
