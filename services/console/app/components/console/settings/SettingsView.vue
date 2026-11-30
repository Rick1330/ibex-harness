<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted } from "vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import GovernCaveat from "@/components/console/govern/primitives/GovernCaveat.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import SettingsGroup from "@/components/console/SettingsGroup.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import SettingsRows from "./SettingsRows.vue"
import SettingsSectionNav from "./SettingsSectionNav.vue"
import type { PreviewState } from "@/lib/preview-state"
import { SETTINGS_READ_CONTRACT, settingsGroupsById, useSettingsSurface } from "@/lib/settings-content"
import {
  CONTROL_PLANE_MARKER,
  SETTINGS_CATEGORIES,
  SETTINGS_SECTION_LABELS,
  firstSectionForCategory,
  nextSettingsCategory,
  settingsCategoryFor,
  settingsDisplayRows,
  settingsSectionLinks,
  type SettingsCategory,
  type SettingsSection,
} from "@/lib/settings-detail"

/**
 * Settings (board 40).
 *
 * The surface is preview: `useSurfaceData` hands back the labelled fixture and
 * never issues a request. The page renders the board's sections as an
 * effective-state readout — there is no editor anywhere, and every control the
 * board draws is a value with a lock beside it.
 *
 * The URL contract is unchanged: `?section=` names one of the existing sections,
 * the category is derived from it, and `[` / `]` move between categories the way
 * they always have. A design state can be requested with `?state=` on top of that
 * (board 05), and it renders through the shared `PreviewStatePanel`.
 */
const props = defineProps<{ section: SettingsSection; previewState: PreviewState }>()
const emit = defineEmits<{ update: [section: SettingsSection] }>()

const colorMode = useColorMode()
const surfaceData = useSettingsSurface()

const groups = computed(() => (surfaceData.data ? settingsGroupsById(surfaceData.data) : new Map()))
const category = computed<SettingsCategory>(() => settingsCategoryFor(props.section))
const links = computed(() => settingsSectionLinks(category.value))
const activeSections = computed<SettingsSection[]>(() => links.value.map((link) => link.id))
const effectiveTheme = computed<"light" | "dark">(() => (colorMode.value === "light" ? "light" : "dark"))

const tabs = SETTINGS_CATEGORIES.map((entry) => ({ value: entry.id, label: entry.label }))

const headerNotes = [
  {
    lead: "Configuration is evidence.",
    body: "Where the fixture records an owner, the row names it, the time it changed, and the audit event that recorded it. A value without that trail is not treated as authoritative.",
  },
  {
    lead: "Read-only is enforced, not decorative.",
    body: "There is no mutation path in this console. The lock beside a value is a statement about the console, not a disabled checkbox that someone could enable.",
  },
  {
    lead: "Display never grants authority.",
    body: "Theme, density, time zone and range are presentation preferences. They never change tenant scope and never expand what an operator may read.",
  },
  {
    lead: "Nothing here is live.",
    body: "operator.settings.read has no served route. Every value is a labelled fixture in the design's own vocabulary, and this page issues no request.",
  },
]

const CATEGORY_SELECT = (next: string): void => {
  const entry = SETTINGS_CATEGORIES.find((candidate) => candidate.id === next)
  const first = entry?.sections[0] as SettingsSection | undefined
  if (first && first !== props.section) emit("update", first)
}

function onKeydown(event: KeyboardEvent): void {
  const target = event.target as HTMLElement | null
  const inField =
    target instanceof HTMLElement &&
    (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable)
  if (inField || event.metaKey || event.ctrlKey || event.altKey) return
  if (event.key === "[") {
    event.preventDefault()
    emit("update", firstSectionForCategory(nextSettingsCategory(category.value, -1)))
  } else if (event.key === "]") {
    event.preventDefault()
    emit("update", firstSectionForCategory(nextSettingsCategory(category.value, 1)))
  }
}

onMounted(() => window.addEventListener("keydown", onKeydown))
onBeforeUnmount(() => window.removeEventListener("keydown", onKeydown))

/**
 * The panel group is rendered for every section in the category, so selecting a
 * section has to move the reader to it. The URL is the state; the scroll is the
 * affordance.
 */
function selectSection(next: SettingsSection): void {
  emit("update", next)
  void nextTick(() => {
    if (!import.meta.client) return
    document.getElementById(`settings-${next}`)?.scrollIntoView({ block: "start" })
  })
}

onMounted(() => {
  if (!import.meta.client) return
  if (props.section !== activeSections.value[0]) {
    void nextTick(() => document.getElementById(`settings-${props.section}`)?.scrollIntoView({ block: "start" }))
  }
})
</script>

<template>
  <div class="mx-auto flex w-full max-w-[100rem] min-w-0 flex-1 flex-col gap-4 pb-8">
    <ConsolePageHeader
      title="Settings"
      state="illustrative"
      verdict="Every value on this page is a recorded preview fixture. The settings, identity, and audit contracts are not connected, so no configuration here is live organization state."
      :contract="`${SETTINGS_READ_CONTRACT} · design only`"
      scope="org_demo_42 · organization"
      range="Current configuration · fixture clock"
      coverage="0% live · illustrative only"
      :notes="headerNotes"
    >
      <div class="text-sm text-fg-3">How is this organization configured? Local preferences are saved in this browser.</div>
    </ConsolePageHeader>

    <IxTabs :tabs="tabs" :model-value="category" label="Settings categories" @update:model-value="CATEGORY_SELECT" />

    <PreviewStatePanel
      :state="previewState"
      surface="Settings"
      :contract="SETTINGS_READ_CONTRACT"
      empty-title="No settings section matches this view"
      empty-body="The fixture carries every section; an empty section here would mean the registry and the fixture disagree."
    >
      <template #skeleton>
        <div class="grid min-w-0 gap-4 xl:grid-cols-[260px_minmax(0,1fr)]" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading settings</p>
          <div class="flex flex-col gap-1">
            <span v-for="index in 5" :key="index" class="h-[34px] rounded-md bg-raised motion-safe:animate-pulse" />
          </div>
          <div class="flex flex-col gap-4">
            <span v-for="index in 3" :key="index" class="h-40 rounded-[10px] border border-line bg-surface motion-safe:animate-pulse" />
          </div>
        </div>
      </template>

      <div class="grid min-w-0 gap-4 xl:grid-cols-[260px_minmax(0,1fr)]">
        <div class="flex min-w-0 flex-col gap-3">
          <SettingsSectionNav :links="links" :active="section" @select="selectSection" />
          <p class="px-3 text-[0.6875rem] leading-4 text-fg-3">
            {{ category }} category · {{ activeSections.length }} sections · `[` and `]` move between categories.
          </p>
        </div>

        <div class="flex min-w-0 flex-col gap-4">
          <div class="flex flex-wrap items-center gap-2">
            <IxPreviewChip />
            <span class="text-[0.6875rem] leading-4 text-fg-3">
              No operator route serves this surface. Every value is an illustrative fixture in the design's own
              vocabulary; nothing here is live organization state.
            </span>
          </div>

          <SettingsGroup
            v-for="entry in activeSections"
            :id="`settings-${entry}`"
            :key="entry"
            :title="SETTINGS_SECTION_LABELS[entry]"
          >
            <template #actions>
              <IxChip dashed mono>read-only</IxChip>
            </template>

            <div class="flex flex-col gap-3 px-4 py-3">
              <GovernCaveat v-if="groups.get(entry)?.constraint" tone="info">
                {{ groups.get(entry)?.constraint }}
              </GovernCaveat>

              <SettingsRows
                v-if="entry === 'display'"
                :rows="settingsDisplayRows(effectiveTheme)"
                :show-lock="false"
              />
              <SettingsRows
                v-else
                :rows="groups.get(entry)?.rows ?? []"
                :show-lock="entry !== 'danger-zone'"
              />

              <IxNotExposed
                v-for="gap in groups.get(entry)?.gaps ?? []"
                :key="gap.label"
                :label="gap.label"
                :reason="gap.reason"
                :source="gap.source"
              />

              <p
                v-if="entry === 'privacy'"
                class="text-[0.6875rem] leading-4 text-fg-3"
              >
                <span class="font-medium text-fg-2">Read-only here; change in the control plane.</span>
                {{ CONTROL_PLANE_MARKER }}. The console renders the effective values and cannot mutate them.
              </p>

              <div
                v-if="entry === 'danger-zone'"
                class="flex items-start gap-2 rounded-lg border border-crit/25 bg-crit-tint/40 px-3 py-2.5 text-[0.6875rem] leading-4 text-fg-3"
              >
                No destructive control is enabled without confirmation, approval, rollback, and audit.
              </div>
            </div>
          </SettingsGroup>
        </div>
      </div>

      <IxNotExposed
        label="Illustrative fixtures"
        reason="no operator route is served for this surface yet"
        source="design only"
      />
    </PreviewStatePanel>
  </div>
</template>
