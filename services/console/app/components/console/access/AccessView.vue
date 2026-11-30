<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue"
import { ChevronRight, KeyRound, Laptop, Lock, RotateCw, ShieldCheck, UserPlus } from "@lucide/vue"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import GovernFilterBar from "@/components/console/govern/primitives/GovernFilterBar.vue"
import GovernFilterSelect from "@/components/console/govern/primitives/GovernFilterSelect.vue"
import GovernLockedAction from "@/components/console/govern/primitives/GovernLockedAction.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import { useAccessSurface, ACCESS_CONTRACT } from "@/lib/access-content"
import {
  accessRevealFor,
  accessResultLabel,
  accessSummary,
  filterKeys,
  filterMembers,
  filterSessions,
  keyRotationLabel,
  keyStateTone,
  memberStateTone,
  sessionStateTone,
  tabCounts,
} from "@/lib/access-detail"
import { accessNotes } from "@/lib/access-preview"
import type { AccessKeyStateFilter, AccessMemberStateFilter, AccessState, AccessTab } from "@/lib/access-query"
import { formatGovernStamp, GOVERN_NOW } from "@/lib/govern-format"
import type { PreviewState } from "@/lib/preview-state"
import RelativeTime from "@/components/console/RelativeTime.vue"

/**
 * The Access page (board 47 + frozen e2e).
 *
 * Board 47 draws one combined "Members and keys" table. The frozen access e2e pins
 * a tab per entity (`role="tab"`, `tab=`, `Search members`, `1 member`), so the page
 * keeps four tabs and gives each the board's columns: Member or key, Role, Content
 * reveal, Last active, State. Keys keep their own columns because the fixture gives
 * a key scopes and a rotation window, not a role, and inventing a role for a key
 * would be a permission claim.
 *
 * Read-only throughout: no rotate, revoke, invite, sign-out or role change is
 * possible. Every such control is a disabled locked action with the reason.
 */
const props = defineProps<{ state: AccessState; previewState: PreviewState }>()
const emit = defineEmits<{ update: [state: AccessState] }>()

const surfaceData = useAccessSurface()
const searchRef = ref<InstanceType<typeof GovernFilterBar> | null>(null)
const activeIndex = ref(-1)

const surface = computed(() => surfaceData.data)
const counts = computed(() => (surface.value ? accessSummary(surface.value) : null))
const badges = computed(() => (surface.value ? tabCounts(surface.value) : { keys: 0, members: 0, sessions: 0, roles: 0 }))

const filteredKeys = computed(() =>
  surface.value ? filterKeys(surface.value.keys, props.state) : [],
)
const filteredMembers = computed(() =>
  surface.value ? filterMembers(surface.value.members, props.state) : [],
)
const filteredSessions = computed(() =>
  surface.value ? filterSessions(surface.value.sessions, props.state) : [],
)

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
  { value: "keys", label: "Keys", count: badges.value.keys },
  { value: "members", label: "Members", count: badges.value.members },
  { value: "sessions", label: "Sessions", count: badges.value.sessions },
  { value: "roles", label: "Roles", count: badges.value.roles },
]

const emptyBecauseFilter = computed(
  () => Boolean(props.state.q) || props.state.keyState !== "all" || props.state.memberState !== "all",
)
const effectiveState = computed<PreviewState>(() => {
  if (props.previewState !== "fixture") return props.previewState
  if (props.state.tab !== "roles" && resultCount.value === 0 && emptyBecauseFilter.value) return "empty"
  return "fixture"
})

const keyStateOptions = [
  { value: "all", label: "All keys" },
  { value: "active", label: "Active" },
  { value: "overdue", label: "Due rotation" },
  { value: "revoked", label: "Revoked" },
]
const memberStateOptions = [
  { value: "all", label: "All members" },
  { value: "active", label: "Active" },
  { value: "invited", label: "Invited" },
]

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
  counts.value ? accessNotes(counts.value.overdueKeys) : accessNotes(0),
)

const headerVerdict = computed(() =>
  counts.value
    ? `Preview renders ${counts.value.keys} keys by prefix, ${counts.value.members} members, ${counts.value.sessions} sessions and a static role matrix. The access contracts are not served, so no credential or authorization result is claimed.`
    : "Preview renders keys, members, sessions and a static role matrix. The access contracts are not served.",
)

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

function roleCapabilities(roleIndex: number): string {
  if (!surface.value) return ""
  return surface.value.capabilities.filter((_, index) => surface.value?.matrix[roleIndex]?.[index]).join(" · ")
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

    <div class="flex flex-wrap items-center justify-between gap-2">
      <IxTabs :tabs="tabs" :model-value="state.tab" label="Access views" @update:model-value="setTab" />
      <IxPreviewChip />
    </div>

    <GovernFilterBar
      v-if="state.tab !== 'roles'"
      ref="searchRef"
      :model-value="state.q"
      :label="`Search ${state.tab}`"
      :placeholder="
        state.tab === 'keys'
          ? 'Search prefix, scope, or creator'
          : state.tab === 'members'
            ? 'Search name, email, role, or scope'
            : 'Search actor, device, origin, or MFA state'
      "
      :result-text="resultLabel"
      :active="emptyBecauseFilter"
      @update:model-value="update({ q: $event })"
      @clear="update({ q: '', keyState: 'all', memberState: 'all' })"
      @submit="update({ q: state.q })"
    >
      <template #filters>
        <GovernFilterSelect
          v-if="state.tab === 'keys'"
          label="State"
          :model-value="state.keyState"
          :options="keyStateOptions"
          default-value="all"
          @update:model-value="update({ keyState: $event as AccessKeyStateFilter })"
        />
        <GovernFilterSelect
          v-if="state.tab === 'members'"
          label="Status"
          :model-value="state.memberState"
          :options="memberStateOptions"
          default-value="all"
          @update:model-value="update({ memberState: $event as AccessMemberStateFilter })"
        />
      </template>
    </GovernFilterBar>

    <PreviewStatePanel
      :state="effectiveState"
      surface="Access"
      :contract="ACCESS_CONTRACT"
      empty-title="Nothing matches this view"
      empty-body="Clear the search or reset the state filter to widen the result."
    >
      <template #skeleton>
        <div class="ix-panel" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading access records</p>
          <div class="flex flex-col gap-3 p-4">
            <span v-for="index in 6" :key="index" class="h-8 animate-pulse rounded bg-raised" />
          </div>
        </div>
      </template>

      <div v-if="surface" class="flex min-w-0 flex-col gap-4">
        <IxPanel v-if="state.tab === 'members'" title="Members" flush>
          <div class="ix-scroll overflow-x-auto" tabindex="0" role="region" aria-label="Access members, scrollable">
            <table class="ix-table min-w-[52rem]">
              <caption class="sr-only">
                Members of this organization with their role, whether they may reveal content, when they were
                last active, and their status. Fixture only.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Member</th>
                  <th scope="col">Role</th>
                  <th scope="col">Content reveal</th>
                  <th scope="col">Last active</th>
                  <th scope="col">State</th>
                  <th scope="col"><span class="sr-only">Open</span></th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="member in filteredMembers"
                  :key="member.id"
                  :data-access-row="member.id"
                  :data-selected="state.item === member.id"
                  tabindex="0"
                  class="cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent"
                  @click="openItem(member.id)"
                  @keydown.enter.prevent="openItem(member.id)"
                >
                  <td>
                    <div class="min-w-0">
                      <p class="truncate text-xs font-medium text-fg-1">{{ member.name }}</p>
                      <p class="mt-0.5 truncate font-mono text-[0.6875rem] text-fg-3">{{ member.email }}</p>
                    </div>
                  </td>
                  <td class="text-xs">{{ member.role }}</td>
                  <td class="font-mono text-[0.75rem]">{{ accessRevealFor(surface, member.role) }}</td>
                  <td>
                    <RelativeTime v-if="member.lastActiveAt" :value="member.lastActiveAt" :now="GOVERN_NOW" />
                    <span v-else class="text-fg-3">never</span>
                  </td>
                  <td>
                    <IxBadge :tone="memberStateTone(member.status)">{{ member.status }}</IxBadge>
                  </td>
                  <td class="text-right">
                    <ChevronRight :size="14" :stroke-width="1.8" class="text-fg-3" aria-hidden="true" />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
            <IxSourceLabel source="operator.access.members.v1 · design only" />
            <span class="text-[0.6875rem] leading-4 text-fg-3">
              Role checks are server-side. This matrix is not an authorization result.
            </span>
          </div>
        </IxPanel>

        <IxPanel v-if="state.tab === 'keys'" title="Keys" flush>
          <div class="ix-scroll overflow-x-auto" tabindex="0" role="region" aria-label="Access keys, scrollable">
            <table class="ix-table min-w-[52rem]">
              <caption class="sr-only">
                API keys by prefix, with scopes, creator, last use and rotation window. The console never renders
                a secret. Fixture only.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Prefix</th>
                  <th scope="col">Scopes</th>
                  <th scope="col">Created by</th>
                  <th scope="col">Last used</th>
                  <th scope="col">Rotation</th>
                  <th scope="col"><span class="sr-only">Open</span></th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="key in filteredKeys"
                  :key="key.id"
                  :data-access-row="key.id"
                  :data-selected="state.item === key.id"
                  tabindex="0"
                  class="cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent"
                  @click="openItem(key.id)"
                  @keydown.enter.prevent="openItem(key.id)"
                >
                  <td>
                    <div class="min-w-0">
                      <p class="flex items-center gap-2 font-mono text-xs text-fg-1">
                        {{ key.prefix }}
                        <IxBadge :tone="key.environment === 'live' ? 'info' : 'neutral'">{{ key.environment }}</IxBadge>
                      </p>
                      <p class="mt-0.5 font-mono text-[0.6875rem] text-fg-3">created {{ formatGovernStamp(key.createdAt) }}</p>
                    </div>
                  </td>
                  <td class="truncate font-mono text-[0.75rem]">{{ key.scopes.join(" · ") }}</td>
                  <td class="truncate text-xs">{{ key.createdBy }}</td>
                  <td>
                    <RelativeTime v-if="key.lastUsedAt" :value="key.lastUsedAt" :now="GOVERN_NOW" />
                    <span v-else class="text-fg-3">never</span>
                  </td>
                  <td>
                    <IxBadge :tone="keyStateTone(key.state)">{{ keyRotationLabel(key) }}</IxBadge>
                  </td>
                  <td class="text-right">
                    <ChevronRight :size="14" :stroke-width="1.8" class="text-fg-3" aria-hidden="true" />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
            <IxSourceLabel source="operator.access.keys.v1 · design only" />
            <span class="font-mono text-[0.6875rem] text-fg-3">
              {{ counts?.activeKeys }} active · {{ counts?.overdueKeys }} overdue · {{ counts?.revokedKeys }} revoked
            </span>
          </div>
        </IxPanel>

        <IxPanel v-if="state.tab === 'sessions'" title="Sessions and devices" flush>
          <div class="ix-scroll overflow-x-auto" tabindex="0" role="region" aria-label="Access sessions, scrollable">
            <table class="ix-table min-w-[52rem]">
              <caption class="sr-only">
                Active sessions with device, origin, MFA state and last activity. Fixture only.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Actor</th>
                  <th scope="col">Device</th>
                  <th scope="col">Origin</th>
                  <th scope="col">MFA</th>
                  <th scope="col">Last seen</th>
                  <th scope="col">State</th>
                  <th scope="col"><span class="sr-only">Open</span></th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="session in filteredSessions"
                  :key="session.id"
                  :data-access-row="session.id"
                  :data-selected="state.item === session.id"
                  tabindex="0"
                  class="cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent"
                  @click="openItem(session.id)"
                  @keydown.enter.prevent="openItem(session.id)"
                >
                  <td class="text-xs font-medium text-fg-1">{{ session.actor }}</td>
                  <td class="text-xs">{{ session.device }}</td>
                  <td class="font-mono text-[0.75rem]">{{ session.origin ?? "not recorded" }}</td>
                  <td>
                    <IxBadge :tone="sessionStateTone(session)">{{ session.mfa }}</IxBadge>
                  </td>
                  <td>
                    <RelativeTime v-if="session.lastSeenAt" :value="session.lastSeenAt" :now="GOVERN_NOW" />
                    <span v-else class="text-fg-3">never</span>
                  </td>
                  <td><IxBadge tone="neutral">{{ session.state }}</IxBadge></td>
                  <td class="text-right">
                    <ChevronRight :size="14" :stroke-width="1.8" class="text-fg-3" aria-hidden="true" />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
            <IxSourceLabel source="operator.access.sessions.v1 · design only" />
            <span class="text-[0.6875rem] leading-4 text-fg-3">
              Sign-out and MFA reset need a privileged write contract.
            </span>
          </div>
        </IxPanel>

        <template v-if="state.tab === 'roles'">
          <IxPanel title="Roles" :sub="`${surface.roles.length} roles · ${surface.capabilities.length} capabilities`" flush>
            <div class="ix-scroll overflow-x-auto" tabindex="0" role="region" aria-label="Role capability matrix, scrollable">
              <table class="ix-table min-w-[56rem]">
                <caption class="sr-only">
                  Static role capability matrix. Reading metadata is separate from reading content. Fixture only.
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Role</th>
                    <th v-for="capability in surface.capabilities" :key="capability" scope="col">{{ capability }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(role, roleIndex) in surface.roles" :key="role">
                    <th scope="row" class="text-left font-medium text-fg-1">{{ role }}</th>
                    <td v-for="(capability, capabilityIndex) in surface.capabilities" :key="capability">
                      <span v-if="surface.matrix[roleIndex]?.[capabilityIndex]" class="ix-status-pill ix-status-pill-ok">allow</span>
                      <span v-else class="font-mono text-[0.75rem] text-fg-3">—</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <ul class="border-t border-line-subtle px-4 py-2 text-[0.6875rem] leading-5 text-fg-3">
              <li v-for="(role, roleIndex) in surface.roles" :key="`grant-${role}`">
                <span class="text-fg-2">{{ role }}</span> · {{ roleCapabilities(roleIndex) || "no capability" }}
              </li>
            </ul>
            <div class="border-t border-line-subtle px-4 py-2">
              <IxSourceLabel source="operator.access.roles.v1 · design only" />
            </div>
          </IxPanel>

          <IxPanel title="Change roles">
            <div class="flex flex-col gap-2">
              <p class="text-xs leading-5 text-fg-2">console is read-only; manage in the control plane</p>
              <p class="flex flex-wrap items-center gap-2 text-[0.6875rem] leading-4 text-fg-3">
                <Lock :size="12" :stroke-width="1.75" aria-hidden="true" />
                Inviting, removing or re-roling a member needs a privileged write contract this console does not hold.
              </p>
              <IxSourceLabel source="operator.access" />
              <IxNotExposed
                label="Access-change audit"
                reason="not modelled in this fixture"
                source="operator.audit.read.v1"
              />
            </div>
          </IxPanel>
        </template>

        <div class="flex flex-wrap items-center justify-between gap-2">
          <IxNotExposed
            label="Illustrative fixtures"
            reason="no operator route is served for this surface yet"
            source="design only"
          />
          <span v-if="counts?.pendingMfa" class="text-[0.6875rem] text-fg-3">
            {{ counts.pendingMfa }} session awaiting MFA · {{ counts.pendingInvites }} invitation pending
          </span>
        </div>
      </div>
    </PreviewStatePanel>

    <Sheet :open="drawerOpen" @update:open="(open) => { if (!open) closeDrawer() }">
      <SheetContent class="w-full sm:max-w-md">
        <SheetHeader class="gap-1">
          <SheetTitle class="text-base">
            <template v-if="selectedKey">Key {{ selectedKey.prefix }}</template>
            <template v-else-if="selectedMember">{{ selectedMember.name }}</template>
            <template v-else-if="selectedSession">{{ selectedSession.actor }} session</template>
          </SheetTitle>
          <SheetDescription class="text-xs">
            <template v-if="selectedKey">Prefix, scopes, rotation, and provenance.</template>
            <template v-else-if="selectedMember">Role, reveal rule, MFA, and last activity.</template>
            <template v-else>Device, origin, MFA, and last activity.</template>
          </SheetDescription>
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
              <dd class="max-w-[60%] text-right font-mono text-[0.6875rem] leading-4">{{ selectedKey.scopes.join(" · ") }}</dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Created</dt>
              <dd class="text-right"><span>{{ formatGovernStamp(selectedKey.createdAt) }}</span><span class="block text-fg-3">by {{ selectedKey.createdBy }}</span></dd>
            </div>
            <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
              <dt class="text-fg-3">Last used</dt>
              <dd><span>{{ formatGovernStamp(selectedKey.lastUsedAt) }}</span></dd>
            </div>
            <div class="flex items-start justify-between gap-3">
              <dt class="text-fg-3">Rotation</dt>
              <dd>{{ keyRotationLabel(selectedKey) }}</dd>
            </div>
          </dl>
          <div class="flex flex-wrap gap-2 border-t border-line-subtle pt-3">
            <GovernLockedAction label="Rotate key" :icon="RotateCw" />
            <GovernLockedAction label="Revoke key" :icon="Lock" variant="destructive" />
          </div>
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
          <div class="flex flex-wrap gap-2 border-t border-line-subtle pt-3">
            <GovernLockedAction label="Change role" :icon="ShieldCheck" />
            <GovernLockedAction label="Remove member" :icon="Lock" variant="destructive" />
          </div>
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
          <div class="flex flex-wrap gap-2 border-t border-line-subtle pt-3">
            <GovernLockedAction label="Sign out session" :icon="Laptop" variant="destructive" />
          </div>
        </div>
      </SheetContent>
    </Sheet>
  </div>
</template>
