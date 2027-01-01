<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted } from "vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import GovernCaveat from "@/components/console/govern/primitives/GovernCaveat.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import SettingsGroup from "@/components/console/SettingsGroup.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import SettingsDisplay from "./SettingsDisplay.vue"
import SettingsRows from "./SettingsRows.vue"
import SettingsSectionNav from "./SettingsSectionNav.vue"
import type { PreviewState } from "@/lib/preview-state"
import { SETTINGS_READ_CONTRACT, settingsGroupsById, useSettingsSurface } from "@/lib/settings-content"
import {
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
 * effective-state readout — there is no editor anywhere.
 *
 * The URL contract is unchanged: `?section=` names one of the existing sections,
 * the category is derived from it, and `[` / `]` move between categories the way
 * they always have. A design state can be requested with `?state=` on top of that
 * (board 05), and it renders through the shared `PreviewStatePanel`.
 *
 * The Display panel's `Compact display` checkbox is browser-local presentation
 * (`useCompactDisplay`): it applies a density class and stores `ibex-density`
 * in this browser, writing no server state. The data rows stay illustrative and
 * the write-boundary copy stays true: data routes remain read-only.
 */
const props = defineProps<{ section: SettingsSection; previewState: PreviewState }>()
const emit = defineEmits<{ update: [section: SettingsSection] }>()

const colorMode = useColorMode()
const surfaceData = useSettingsSurface()
const { compact: compactDisplay, setCompact: setCompactDisplay } = useCompactDisplay()

const groups = computed(() => (surfaceData.data ? settingsGroupsById(surfaceData.data) : new Map()))
const category = computed<SettingsCategory>(() => settingsCategoryFor(props.section))
const links = computed(() => settingsSectionLinks(category.value))
const activeSections = computed<SettingsSection[]>(() => links.value.map((link) => link.id))
const effectiveTheme = computed<"light" | "dark" | "system">(() =>
  colorMode.preference === "light" ? "light" : colorMode.preference === "system" ? "system" : "dark",
)

const tabs = SETTINGS_CATEGORIES.map((entry) => ({ value: entry.id, label: entry.label }))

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
  <div class="flex w-full min-w-0 flex-1 flex-col gap-4 pb-8">
    <ConsolePageHeader
      title="Settings"
      state="illustrative"
      verdict="operator.settings.read has no served route."
      :contract="`${SETTINGS_READ_CONTRACT} · design only`"
      scope="org_demo_42 · organization"
      range="Current configuration"
      coverage="illustrative only"
    >
      <div class="text-sm text-fg-3">How is this organization configured? Local preferences are saved in this browser.</div>
    </ConsolePageHeader>

    <IxTabs :tabs="tabs" :model-value="category" label="Settings categories" @update:model-value="CATEGORY_SELECT" />

    <PreviewStatePanel
      :state="previewState"
      surface="Settings"
      :contract="SETTINGS_READ_CONTRACT"
      empty-title="No settings section"
    >
      <template #skeleton>
        <div class="grid min-w-0 gap-4 xl:grid-cols-[260px_minmax(0,1fr)]" aria-busy="true">
          <div class="flex flex-col gap-1">
            <span v-for="index in 5" :key="index" class="h-[34px] rounded-md bg-raised motion-safe:animate-pulse" />
          </div>
          <div class="flex flex-col gap-4">
            <span v-for="index in 3" :key="index" class="h-40 rounded-[10px] border border-line bg-surface motion-safe:animate-pulse" />
          </div>
        </div>
      </template>

      <div class="grid min-w-0 gap-4 xl:grid-cols-[260px_minmax(0,1fr)]">
        <SettingsSectionNav :links="links" :active="section" @select="selectSection" />

        <div class="grid min-w-0 items-start gap-4 xl:grid-cols-2">
          <SettingsGroup
            v-for="entry in activeSections"
            :id="`settings-${entry}`"
            :key="entry"
            :title="SETTINGS_SECTION_LABELS[entry]"
          >
            <div class="flex flex-col gap-3 px-4 py-3">
              <GovernCaveat v-if="groups.get(entry)?.constraint" tone="info">
                {{ groups.get(entry)?.constraint }}
              </GovernCaveat>

              <SettingsDisplay
                v-if="entry === 'display'"
                :rows="settingsDisplayRows(effectiveTheme)"
                :compact="compactDisplay"
                @update:compact="setCompactDisplay"
              />
              <SettingsRows v-else :rows="groups.get(entry)?.rows ?? []" />

              <IxNotExposed
                v-for="gap in groups.get(entry)?.gaps ?? []"
                :key="gap.label"
                :label="gap.label"
                :reason="gap.reason"
                :source="gap.source"
              />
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
