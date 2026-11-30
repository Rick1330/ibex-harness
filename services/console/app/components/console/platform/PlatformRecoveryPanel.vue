<script setup lang="ts">
import { LifeBuoy } from "@lucide/vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import { formatLiveRelative } from "@/lib/live-format"
import type { PlatformKvItem } from "@/lib/platform-view"

/**
 * Recovery evidence (board 38's Recovery panel).
 *
 * Four facts, each one a field the snapshot returned: last backup, retention
 * horizon, restore-drill status, and the deployed digest. A null is "Not
 * recorded" — a backup that has never been restored is not proven restorable,
 * and the panel says so in its note rather than by inventing a drill.
 */
const props = defineProps<{ items: PlatformKvItem[]; lastBackupAt: string | null; nowMs: number | null; resolved: boolean }>()
</script>

<template>
  <IxPanel title="Recovery">
    <template #icon>
      <LifeBuoy :size="14" :stroke-width="1.75" class="text-fg-3" aria-hidden="true" />
    </template>

    <IxKv :items="items" label="Recovery readout" />

    <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
      <template v-if="props.lastBackupAt">
        Backup age {{ formatLiveRelative(props.lastBackupAt, props.nowMs) }} · reported
        {{ formatGovernStamp(props.lastBackupAt) }}.
      </template>
      <template v-else>No backup time was reported by this snapshot.</template>
      A drill is the only evidence a backup can be restored; without one, restorability is unproven.
    </p>

    <div class="mt-3">
      <IxNotExposed
        label="Recovery time objective"
        :reason="
          resolved
            ? 'the snapshot reports a drill record, not a target, an achieved time, or a compliance verdict'
            : 'no snapshot resolved, so no recovery claim is made'
        "
        source="operator.platform.recovery.v1"
      />
    </div>
  </IxPanel>
</template>
