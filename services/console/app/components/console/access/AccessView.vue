<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue"
import { Filter, Flag, KeyRound, UserPlus } from "@lucide/vue"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import GovernFilterBar from "@/components/console/govern/primitives/GovernFilterBar.vue"
import GovernLockedAction from "@/components/console/govern/primitives/GovernLockedAction.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import RelativeTime from "@/components/console/RelativeTime.vue"
import { useAccessSurface, ACCESS_CONTRACT } from "@/lib/access-content"
import {
  accessRevealFor,
  accessResultLabel,
  filterKeys,
  filterMembers,
  filterSessions,
  keyStateTone,
  memberStateTone,
  sessionStateTone,
  tabCounts,
} from "@/lib/access-detail"
import { accessNotes } from "@/lib/access-preview"
import type { AccessState, AccessTab } from "@/lib/access-query"
import { formatGovernStamp, GOVERN_NOW } from "@/lib/govern-format"
import type { PreviewState } from "@/lib/preview-state"

/**
 * The Access page (board 47 + frozen e2e).
 *
 * Board 47 draws one "Members and keys" table with five columns, then the Roles
 * panel with its "Change roles" row. The frozen suite pins a tab per record kind
 * (`role="tab"`, `tab=`), the `Search members` box and `[data-access-row]`, so the
 * tabs stay; each record tab renders the board's five columns, and keys — which
 * carry scopes, not a role — leave Role and Content reveal unrecorded rather than
 * inventing a permission.
 */
const props = defineProps<{ state: AccessState; previewState: PreviewState }>()
const emit = defineEmits<{ update: [state: AccessState] }>()

const surfaceData = useAccessSurface()
const searchRef = ref<InstanceType<typeof GovernFilterBar> | null>(null)
const activeIndex = ref(-1)

const surface = computed(() => surfaceData.data)
const counts = computed(() => (surface.value ? tabCounts(surface.value) : { keys: 0, members: 0, sessions: 0, roles: 0 }))

const filteredKeys = computed(() => (surface.value ? filterKeys(surface.value.keys, props.state) : []))
const filteredMembers = computed(() => (surface.value ? filterMembers(surface.value.members, props.state) : []))
const filteredSessions = computed(() => (surface.value ? filterSessions(surface.value.sessions, props.state) : []))

const resultCount = computed(() => {
  switch (props.state.tab) {
    case "keys":
      return filteredKeys.value.length
    case "members":
      return filteredMembers.value.length
    case "sessions":
      return filteredSessions.value.length
    default:
      return surface.value?.roles.length ?? 0
  }
})
const resultLabel = computed(() => accessResultLabel(props.state.tab, resultCount.value))

const tabs = [
  { value: "keys", label: "Keys" },
  { value: "members", label: "Members" },
  { value: "sessions", label: "Sessions" },
  { value: "roles", label: "Roles" },
]

const emptyBecauseFilter = computed(
  () => Boolean(props.state.q) || props.state.keyState !== "all" || props.state.memberState !== "all",
)
const effectiveState = computed<PreviewState>(() => {
  if (props.previewState !== "fixture") return props.previewState
  if (props.state.tab !== "roles" && resultCount.value === 0 && emptyBecauseFilter.value) return "empty"
  return "fixture"
})

const selectedKey = computed(() => surface.value?.keys.find((key) => key.id === props.state.item) ?? null)
const selectedMember = computed(() => surface.value?.members.find((member) => member.id === props.state.item) ?? null)
const selectedSession = computed(() => surface.value?.sessions.find((session) => session.id === props.state.item) ?? null)
const drawerOpen = computed(() => Boolean(selectedKey.value || selectedMember.value || selectedSession.value))

const primaryAction = computed(() => {
  if (props.state.tab === "members") return { label: "Invite member", icon: UserPlus }
  if (props.state.tab === "keys") return { label: "Create key", icon: KeyRound }
  return null
})

const notes = computed(() =>
  accessNotes((surface.value?.keys ?? []).filter((key) => key.state === "overdue").length),
)

const headerVerdict = computed(() =>
  counts.value
    ? `Preview renders ${counts.value.keys} keys by prefix, ${counts.value.members} members, ${counts.value.sessions} sessions and a static role matrix. The access contracts are not served, so no credential or authorization result is claimed.`
    : "Preview renders keys, members, sessions and a static role matrix. The access contracts are not served.",
)

const filterFields = computed(() => [
  ...(surface.value?.members ?? []).map((member) => ({
    group: "Member",
    field: `member:${member.name}`,
    label: member.name,
  })),
  ...(surface.value?.keys ?? []).map((key) => ({
    group: "Key",
    field: `key:${key.prefix}`,
    label: key.prefix,
  })),
])

const roleRows = computed(() =>
  (surface.value?.roles ?? []).map((role, index) => ({
    label: role,
    value: (surface.value?.capabilities ?? []).filter((_, position) => surface.value?.matrix[index]?.[position]).join(" · ") || "no capability",
    mono: true,
  })),
)

const emptyTitle = computed(() => {
  if (props.state.tab === "keys") return "0 keys match"
  if (props.state.tab === "sessions") return "0 sessions match"
  return "0 members match"
})

function update(patch: Partial<AccessState>): void {
  emit("update", { ...props.state, ...patch })
}

function setTab(tab: string): void {
  update({ tab: tab as AccessTab, item: "" })
  activeIndex.value = -1
}

function openItem(id: string): void {
  update({ item: id })
}

function closeDrawer(): void {
  update({ item: "" })
}

function onFilterField(field: string): void {
  const [, ...rest] = field.split(":")
  const value = rest.join(":")
  if (value) update({ q: value })
}

function rowIds(): string[] {
  if (!surface.value) return []
  if (props.state.tab === "keys") return filteredKeys.value.map((key) => key.id)
  if (props.state.tab === "members") return filteredMembers.value.map((member) => member.id)
  if (props.state.tab === "sessions") return filteredSessions.value.map((session) => session.id)
  return []
}

function moveSelection(delta: number): void {
  const ids = rowIds()
  if (!ids.length) return
  const current = ids.indexOf(props.state.item)
  const next = current < 0 ? (delta > 0 ? 0 : ids.length - 1) : (current + delta + ids.length) % ids.length
  activeIndex.value = next
  const id = ids[next]
  if (id) update({ item: id })
  void nextTick(() => document.querySelector<HTMLElement>(`[data-access-row="${id}"]`)?.focus())
}

function onGlobalKeydown(event: KeyboardEvent): void {
  const target = event.target as HTMLElement | null
  const inField =
    target instanceof HTMLElement &&
    (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable)

  if (event.key === "/" && !inField && !event.metaKey && !event.ctrlKey) {
    event.preventDefault()
    searchRef.value?.focus()
    return
  }
  if (event.key === "Escape" && drawerOpen.value) {
    event.preventDefault()
    closeDrawer()
    return
  }
  if (inField) return
  if (event.key === "j") {
    event.preventDefault()
    moveSelection(1)
  } else if (event.key === "k") {
    event.preventDefault()
    moveSelection(-1)
  }
}

onMounted(() => window.addEventListener("keydown", onGlobalKeydown))
onBeforeUnmount(() => window.removeEventListener("keydown", onGlobalKeydown))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Access"
      state="illustrative"
      :verdict="headerVerdict"
      :contract="`${ACCESS_CONTRACT} · design only`"
      scope="org_demo_42 · organization"
      range="Current access state · fixture clock"
      coverage="0% live · illustrative only"
      :notes="notes"
    >
      <div class="text-sm text-fg-3">Which keys and members can do what?</div>
      <template #actions>
        <GovernLockedAction
          v-if="primaryAction"
          :label="primaryAction.label"
          :icon="primaryAction.icon"
          variant="primary"
        />
      </template>
    </ConsolePageHeader>

    <IxTabs :tabs="tabs" :model-value="state.tab" label="Access views" @update:model-value="setTab" />

    <GovernFilterBar
      v-if="state.tab !== 'roles'"
      ref="searchRef"
      :model-value="state.q"
      :label="`Search ${state.tab}`"
      placeholder="Filter by name, role, key…"
      :result-text="resultLabel"
      :active="emptyBecauseFilter"
      @update:model-value="update({ q: $event })"
      @clear="update({ q: '', keyState: 'all', memberState: 'all' })"
      @submit="update({ q: state.q })"
    >
      <template #filters>
        <IxFilterPopover :fields="filterFields" label="Filter access records" @select="onFilterField">
          <template #trigger>
            <button
              type="button"
              class="inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <Filter :size="13" :stroke-width="1.75" aria-hidden="true" />
              Filters
            </button>
          </template>
        </IxFilterPopover>
      </template>
      <template #right>
        <button
          type="button"
          disabled
          aria-disabled="true"
          title="No write contract for this surface"
          class="inline-flex h-8 cursor-not-allowed items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-3 opacity-60"
        >
          <Flag :size="13" :stroke-width="1.75" aria-hidden="true" />
          Save view
        </button>
      </template>
    </GovernFilterBar>

    <PreviewStatePanel
      :state="effectiveState"
      surface="Access"
      :contract="ACCESS_CONTRACT"
      :empty-title="emptyTitle"
      empty-body="Clear the search."
    >
      <template #skeleton>
        <div class="ix-panel" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading access records</p>
          <div class="flex flex-col gap-3 p-4">
            <span v-for="index in 6" :key="index" class="h-8 animate-pulse rounded bg-raised" />
          </div>
        </div>
      </template>

      <template v-if="surface">
        <IxPanel
          v-if="state.tab === 'members' || state.tab === 'keys'"
          title="Members and keys"
          :sub="String(state.tab === 'members' ? filteredMembers.length : filteredKeys.length)"
          flush
        >
          <template #actions>
            <IxPreviewChip />
          </template>
          <div class="ix-scroll overflow-x-auto" tabindex="0" role="region" aria-label="Members and keys, scrollable">
            <table class="ix-table min-w-[56rem]">
              <caption class="sr-only">
                Members and keys with role, content-reveal rule, last activity and state. A key carries scopes, not a
                role; its Role and Content reveal cells stay unrecorded. Fixture only.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Member or key</th>
                  <th scope="col" style="width: 12.5rem">Role</th>
                  <th scope="col" style="width: 10rem">Content reveal</th>
                  <th scope="col" style="width: 9.375rem">Last active</th>
                  <th scope="col" style="width: 6.875rem">State</th>
                </tr>
              </thead>
              <tbody v-if="state.tab === 'members'">
                <tr
                  v-for="member in filteredMembers"
                  :key="member.id"
                  :data-access-row="member.id"
                  :data-selected="state.item === member.id"
                  tabindex="0"
                  class="h-14 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent"
                  @click="openItem(member.id)"
                  @keydown.enter.prevent="openItem(member.id)"
                >
                  <td>
                    <div class="min-w-0">
                      <p class="truncate text-[0.8125rem] font-medium text-fg-1">{{ member.name }}</p>
                      <p class="mt-0.5 truncate font-mono text-[0.78125rem] leading-4 text-fg-3">{{ member.email }}</p>
                    </div>
                  </td>
                  <td class="font-mono text-xs">{{ member.role.toLowerCase() }}</td>
                  <td class="font-mono text-xs">{{ accessRevealFor(surface, member.role) }}</td>
                  <td>
                    <RelativeTime v-if="member.lastActiveAt" :value="member.lastActiveAt" :now="GOVERN_NOW" />
                    <span v-else class="text-fg-3">never</span>
                  </td>
                  <td>
                    <IxBadge :tone="memberStateTone(member.status)">{{ member.status }}</IxBadge>
                  </td>
                </tr>
              </tbody>
              <tbody v-else>
                <tr
                  v-for="key in filteredKeys"
                  :key="key.id"
                  :data-access-row="key.id"
                  :data-selected="state.item === key.id"
                  tabindex="0"
                  class="h-14 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent"
                  @click="openItem(key.id)"
                  @keydown.enter.prevent="openItem(key.id)"
                >
                  <td>
                    <div class="min-w-0">
                      <p class="truncate font-mono text-[0.8125rem] text-fg-1">{{ key.prefix }}</p>
                      <p class="mt-0.5 truncate font-mono text-[0.78125rem] leading-4 text-fg-3">{{ key.id }}</p>
                    </div>
                  </td>
                  <td class="text-xs text-fg-3" title="A key carries scopes, not a role">—</td>
                  <td class="text-xs text-fg-3" title="No reveal rule is recorded for a key">—</td>
                  <td>
                    <RelativeTime v-if="key.lastUsedAt" :value="key.lastUsedAt" :now="GOVERN_NOW" />
                    <span v-else class="text-fg-3">never</span>
                  </td>
                  <td>
                    <IxBadge :tone="keyStateTone(key.state)">{{ key.state }}</IxBadge>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </IxPanel>

        <IxPanel v-if="state.tab === 'sessions'" title="Sessions and devices" :sub="String(filteredSessions.length)" flush>
          <template #actions>
            <IxPreviewChip />
          </template>
          <div class="ix-scroll overflow-x-auto" tabindex="0" role="region" aria-label="Access sessions, scrollable">
            <table class="ix-table min-w-[56rem]">
              <caption class="sr-only">
                Active sessions with device, origin, MFA state, last activity and state. Fixture only.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Actor</th>
                  <th scope="col">Device</th>
                  <th scope="col">Origin</th>
                  <th scope="col">MFA</th>
                  <th scope="col">Last seen</th>
                  <th scope="col">State</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="session in filteredSessions"
                  :key="session.id"
                  :data-access-row="session.id"
                  :data-selected="state.item === session.id"
                  tabindex="0"
                  class="h-14 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent"
                  @click="openItem(session.id)"
                  @keydown.enter.prevent="openItem(session.id)"
                >
                  <td class="text-[0.8125rem] font-medium text-fg-1">{{ session.actor }}</td>
                  <td class="text-xs">{{ session.device }}</td>
                  <td class="font-mono text-xs">{{ session.origin ?? "not recorded" }}</td>
                  <td>
                    <IxBadge :tone="sessionStateTone(session)">{{ session.mfa }}</IxBadge>
                  </td>
                  <td>
                    <RelativeTime v-if="session.lastSeenAt" :value="session.lastSeenAt" :now="GOVERN_NOW" />
                    <span v-else class="text-fg-3">never</span>
                  </td>
                  <td><IxBadge tone="neutral">{{ session.state }}</IxBadge></td>
                </tr>
              </tbody>
            </table>
          </div>
        </IxPanel>

        <IxPanel v-if="state.tab === 'roles'" title="Roles">
          <IxKv :items="roleRows" label="Role capabilities" />
          <div class="mt-3">
            <IxNotExposed
              label="Change roles"
              reason="no write contract for this surface; manage in the control plane"
              source="operator.access"
            />
          </div>
        </IxPanel>

        <IxNotExposed
          label="Illustrative fixtures"
          reason="no operator route is served for this surface yet"
          source="design only"
        />
      </template>
    </PreviewStatePanel>

    <Sheet :open="drawerOpen" @update:open="(open) => { if (!open) closeDrawer() }">
      <SheetContent class="w-full sm:max-w-md">
        <SheetHeader class="gap-1">
          <SheetTitle class="text-base">
            <template v-if="selectedKey">Key {{ selectedKey.prefix }}</template>
            <template v-else-if="selectedMember">{{ selectedMember.name }}</template>
            <template v-else-if="selectedSession">{{ selectedSession.actor }} session</template>
          </SheetTitle>
          <SheetDescription class="sr-only">Access record</SheetDescription>
        </SheetHeader>

        <div v-if="selectedKey" class="space-y-4 px-4">
          <dl class="space-y-2 text-xs">
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">State</dt>
              <dd><IxBadge :tone="keyStateTone(selectedKey.state)">{{ selectedKey.state }}</IxBadge></dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Environment</dt>
              <dd class="font-mono">{{ selectedKey.environment }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Scopes</dt>
              <dd class="max-w-[60%] text-right font-mono text-[0.78125rem] leading-4">{{ selectedKey.scopes.join(" · ") }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Created</dt>
              <dd class="text-right"><span>{{ formatGovernStamp(selectedKey.createdAt) }}</span><span class="block text-fg-3">by {{ selectedKey.createdBy }}</span></dd>
            </div>
            <div class="flex items-start justify-between gap-3">
              <dt class="text-fg-3">Last used</dt>
              <dd><span>{{ formatGovernStamp(selectedKey.lastUsedAt) }}</span></dd>
            </div>
          </dl>
        </div>

        <div v-else-if="selectedMember" class="space-y-4 px-4">
          <dl class="space-y-2 text-xs">
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Email</dt>
              <dd class="font-mono">{{ selectedMember.email }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Role</dt>
              <dd>{{ selectedMember.role }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Content reveal</dt>
              <dd class="font-mono">{{ surface ? accessRevealFor(surface, selectedMember.role) : "metadata only" }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Scope</dt>
              <dd class="font-mono">{{ selectedMember.scope }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Status</dt>
              <dd><IxBadge :tone="memberStateTone(selectedMember.status)">{{ selectedMember.status }}</IxBadge></dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">MFA</dt>
              <dd>
                <span v-if="selectedMember.mfaVerifiedAt">{{ formatGovernStamp(selectedMember.mfaVerifiedAt) }}</span>
                <span v-else class="text-warn">pending</span>
              </dd>
            </div>
            <div class="flex items-start justify-between gap-3">
              <dt class="text-fg-3">Last active</dt>
              <dd>
                <RelativeTime v-if="selectedMember.lastActiveAt" :value="selectedMember.lastActiveAt" :now="GOVERN_NOW" />
                <span v-else class="text-fg-3">never</span>
              </dd>
            </div>
          </dl>
        </div>

        <div v-else-if="selectedSession" class="space-y-4 px-4">
          <dl class="space-y-2 text-xs">
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Device</dt>
              <dd>{{ selectedSession.device }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Origin</dt>
              <dd class="font-mono">{{ selectedSession.origin ?? "not recorded" }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">MFA</dt>
              <dd><IxBadge :tone="sessionStateTone(selectedSession)">{{ selectedSession.mfa }}</IxBadge></dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Last seen</dt>
              <dd>
                <RelativeTime v-if="selectedSession.lastSeenAt" :value="selectedSession.lastSeenAt" :now="GOVERN_NOW" />
                <span v-else class="text-fg-3">never</span>
              </dd>
            </div>
            <div class="flex items-start justify-between gap-3">
              <dt class="text-fg-3">State</dt>
              <dd>{{ selectedSession.state }}</dd>
            </div>
          </dl>
        </div>
      </SheetContent>
    </Sheet>
  </div>
</template>
