<script setup lang="ts">
import { computed } from "vue"
import { Terminal } from "@lucide/vue"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import type { McpTool } from "@/lib/mcp-content"
import { TOOL_APPROVAL_LABELS, TOOL_EFFECT_LABELS, TOOL_IDEMPOTENCY_LABELS, TOOL_EFFECT_TONES } from "@/lib/mcp-detail"

/**
 * The per-tool detail (board 46, selected row).
 *
 * The board's table carries name, purpose, server, calls, callers and errors. A
 * tool is an API, so its schema, approval rule, idempotency and bounds are the
 * contract a reader needs before calling it; the board has no column for them, so
 * they live here, behind a "Proposed contract" chip.
 *
 * Read-only: there is no invoke control. Calling a tool from the console would be a
 * write action against a live system.
 */
const props = defineProps<{ open: boolean; tool: McpTool | null }>()
const emit = defineEmits<{ "update:open": [open: boolean] }>()

const kvItems = computed(() =>
  props.tool
    ? [
        { label: "Server", value: props.tool.server, mono: true },
        { label: "Scope", value: props.tool.scope, mono: true },
        { label: "Effect", value: TOOL_EFFECT_LABELS[props.tool.effect] },
        { label: "Approval", value: TOOL_APPROVAL_LABELS[props.tool.approval] },
        { label: "Idempotency", value: TOOL_IDEMPOTENCY_LABELS[props.tool.idempotency] },
        { label: "Schema", value: props.tool.schemaVersion, mono: true },
        { label: "Input bound", value: props.tool.bounds.input, mono: true },
        { label: "Output bound", value: props.tool.bounds.output, mono: true },
        { label: "Timeout", value: `${props.tool.bounds.timeoutMs} ms`, mono: true },
        {
          label: "Last used",
          value: props.tool.lastUsedAt ? formatGovernStamp(props.tool.lastUsedAt) : "never called",
        },
      ]
    : [],
)
</script>

<template>
  <Sheet :open="open" @update:open="(value) => emit('update:open', value)">
    <SheetContent class="w-full sm:max-w-md">
      <SheetHeader class="gap-1">
        <SheetTitle class="font-mono text-base">{{ tool?.name ?? "Tool" }}</SheetTitle>
        <SheetDescription class="text-xs">{{ tool?.description ?? "Tool contract" }}</SheetDescription>
      </SheetHeader>

      <div v-if="tool" class="flex flex-col gap-4 px-4 pb-6">
        <div class="flex flex-wrap items-center gap-2">
          <IxBadge :tone="TOOL_EFFECT_TONES[tool.effect]">{{ TOOL_EFFECT_LABELS[tool.effect] }}</IxBadge>
          <IxProposedChip subject="tool schema" />
        </div>

        <IxKv :items="kvItems" label="Tool contract" />

        <div>
          <p class="ix-label mb-2">Parameters</p>
          <ul class="flex flex-col gap-1.5">
            <li
              v-for="param in tool.params"
              :key="param.name"
              class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-b border-line-subtle pb-1.5 last:border-b-0"
            >
              <span class="font-mono text-xs text-fg-1">{{ param.name }}</span>
              <span class="font-mono text-[0.6875rem] text-fg-3">{{ param.type }}{{ param.required ? " · required" : "" }}</span>
              <span v-if="param.note" class="w-full text-[0.6875rem] leading-4 text-fg-3">{{ param.note }}</span>
            </li>
          </ul>
        </div>

        <div>
          <p class="ix-label mb-2">Who may call</p>
          <ul class="flex flex-wrap gap-1.5">
            <li v-for="caller in tool.callers" :key="caller">
              <IxBadge tone="neutral">{{ caller }}</IxBadge>
            </li>
          </ul>
        </div>

        <p class="flex items-start gap-2 border-t border-line-subtle pt-3 text-[0.6875rem] leading-4 text-fg-3">
          <Terminal :size="13" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
          The console cannot invoke a tool. Calling one is a write action against a live system and needs a
          contract this read-only console does not hold.
        </p>
      </div>
    </SheetContent>
  </Sheet>
</template>
