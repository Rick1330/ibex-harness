<script setup lang="ts">
import { computed } from "vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import {
  MEMORY_AUDIT_MISSING,
  MEMORY_RETENTION_MISSING,
  MEMORY_WRITE_MISSING,
  memoryAudit,
  memoryEvidenceVerdict,
  memoryRetention,
  memoryWriteEvidence,
  useMemoryDetail,
} from "@/lib/memory-detail"
import { memorySessionHref } from "@/lib/memory-list"

/**
 * `/memories/:id/evidence` — the Evidence tab (board 24).
 *
 * The verdict is a statement about the record, not a delivery guarantee. The
 * live read carries classification, lifecycle and counters; it does not carry the
 * write outbox, the projection stores, the vector, the subject, erasure requests
 * or the audit trail. Every one of those renders the dashed not-exposed marker
 * with the contract it would need, rather than a plausible value.
 */
const read = useMemoryDetail()

const memory = computed(() => read.memory)
const verdict = computed(() => (memory.value ? memoryEvidenceVerdict(memory.value) : null))
const write = computed(() => (memory.value ? memoryWriteEvidence(memory.value) : []))
const retention = computed(() => (memory.value ? memoryRetention(memory.value) : []))
const audit = computed(() => (memory.value ? memoryAudit(memory.value) : []))
const sessionHref = computed(() => memorySessionHref(memory.value?.session_id ?? null))
</script>

<template>
  <div v-if="memory && verdict" class="flex min-w-0 flex-col gap-4">
    <IxVerdict :tone="verdict.tone" :title="verdict.title" :body="verdict.body" :meta="verdict.meta" />

    <div class="grid min-w-0 gap-4 lg:grid-cols-2 2xl:grid-cols-3">
      <IxPanel title="Write evidence">
        <IxKv :items="write" label="Write evidence">
          <template #value="{ item }">
            <NuxtLink
              v-if="item.label === 'Source session' && sessionHref"
              :to="sessionHref"
              class="underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              {{ item.value }}
            </NuxtLink>
            <template v-else>{{ item.value ?? "—" }}</template>
          </template>
        </IxKv>
        <div class="mt-3 flex flex-col gap-1.5">
          <IxNotExposed
            v-for="item in MEMORY_WRITE_MISSING"
            :key="item.label"
            :label="item.label"
            reason="not in this contract"
            :source="item.source"
          />
        </div>
      </IxPanel>

      <IxPanel title="Retention and erasure">
        <IxKv :items="retention" label="Retention and erasure" />
        <div class="mt-3 flex flex-col gap-1.5">
          <IxNotExposed
            v-for="item in MEMORY_RETENTION_MISSING"
            :key="item.label"
            :label="item.label"
            reason="not in this contract"
            :source="item.source"
          />
        </div>
      </IxPanel>

      <IxPanel title="Audit">
        <IxKv :items="audit" label="Audit" />
        <div class="mt-3 flex flex-col gap-1.5">
          <IxNotExposed
            v-for="item in MEMORY_AUDIT_MISSING"
            :key="item.label"
            :label="item.label"
            reason="not in this contract"
            :source="item.source"
          />
        </div>
        <div class="mt-3">
          <NuxtLink
            to="/audit"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          >
            Open in Audit log
          </NuxtLink>
        </div>
      </IxPanel>
    </div>

  </div>
</template>
