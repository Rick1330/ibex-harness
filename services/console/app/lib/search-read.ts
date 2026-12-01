import { computed, type ComputedRef } from "vue"
import {
  parseLiveAgentQuery,
  serializeLiveAgentQuery,
  type LiveAgentQuery,
  type LiveAgentStatus,
} from "~~/shared/operator/agent-query"
import type { PublicOperatorAgentPage } from "~~/shared/operator/public"
import { agentFailureMeta, describeAgentReadFailure, type AgentReadFailure } from "@/lib/agent-read"
import { searchTextFor, type PaletteQuery } from "@/lib/search-query"

/**
 * The palette's one live entity read: `operator.agents.read.v1`.
 *
 * The contract is the only entity list whose query model carries a text
 * `search` (`shared/operator/agent-query.ts`). Sessions, memories, directives,
 * runs and tools accept identifiers, enums and cursors only, so the palette
 * reports them as not searchable instead of fetching a first page and filtering
 * it locally — a local filter over the first 50 rows is not a search result, and
 * presenting it as one would overstate what was read.
 *
 * The request is built from the clauses the contract can actually carry: the
 * free text goes to `search`, and `status`/`tags` go to their own parameters.
 * Everything else (`provider`, `model`, `scope`, `agent`, negations) is applied
 * by `createPredicate` over the rows this read returned. A clause the contract
 * cannot express is therefore never sent as free text, where it would silently
 * change the meaning of the search. A query made only of such clauses issues no
 * read: the palette shows no Agents rows rather than a first page narrowed by a
 * local filter and presented as a search result.
 *
 * The read is lazy by design: the palette is mounted in the shell on every page,
 * so nothing is fetched until it is open **and** the query has a clause the
 * contract can express. The same `/api/operator/agents` route and the same
 * shared query codec are used as the Agents index, so there is one request
 * shape, not two.
 */

/** Enough to fill the Agents group without turning the palette into a list page. */
export const PALETTE_AGENT_LIMIT = 8

/**
 * One key for the palette's read. The request travels through the handler, not
 * through the key: a changing key would make `useAsyncData` re-execute on its
 * own as well as on the explicit `refresh`, and a read fired twice per keystroke
 * is a real request per keystroke.
 */
export const PALETTE_AGENT_KEY = "palette-agents"

/** The part of the contract's query the palette builds from the query language. */
export type PaletteAgentRequest = Pick<LiveAgentQuery, "search" | "status" | "tags">

/** `null` when nothing in the query is expressible to the contract. */
export function paletteAgentRequest(query: PaletteQuery): PaletteAgentRequest | null {
  const search = searchTextFor(query)
  const statuses: string[] = []
  const tags: string[] = []

  for (const clause of query.structured.clauses) {
    if (clause.negated) continue
    if (clause.type === "filter" && !clause.wildcard) {
      if (clause.field === "status") statuses.push(clause.value)
      else if (clause.field === "tag") tags.push(clause.value)
    } else if (clause.type === "any" && clause.field === "tag") {
      tags.push(...clause.values)
    }
  }

  // The contract takes one status; a disjunction or a negation is not expressible.
  const status = statuses.length === 1 ? validStatus(statuses[0]) : null
  const valid = validTags(tags)
  if (search === null && status === null && valid.length === 0) return null

  return { search, status, tags: valid }
}

/**
 * Validate through the contract's own codec rather than restating its enum: an
 * unsupported value is left to the local predicate instead of reaching a 400.
 */
function validStatus(value: string | undefined): LiveAgentStatus | null {
  if (!value) return null
  try {
    return parseLiveAgentQuery({ status: value }).status
  } catch {
    return null
  }
}

function validTags(values: string[]): string[] {
  if (values.length === 0) return []
  try {
    return parseLiveAgentQuery({ tags: values }).tags
  } catch {
    return []
  }
}

export function paletteAgentParams(request: PaletteAgentRequest): URLSearchParams {
  return serializeLiveAgentQuery({
    search: request.search,
    status: request.status,
    tags: request.tags,
    cursor: null,
    limit: PALETTE_AGENT_LIMIT,
  })
}

export function paletteAgentUrl(request: PaletteAgentRequest): string {
  return `/api/operator/agents?${paletteAgentParams(request).toString()}`
}

/**
 * A stable identity for a request. Two queries that produce the same parameters
 * (`support status:active` and `support status:active provider:openai`) reuse
 * the rows already read for the first instead of refetching them.
 */
export function paletteAgentKey(request: PaletteAgentRequest | null): string {
  return request ? paletteAgentParams(request).toString() : "idle"
}

export type PaletteAgentSearch = {
  page: ComputedRef<PublicOperatorAgentPage | null>
  status: ComputedRef<"idle" | "pending" | "success" | "error">
  failure: ComputedRef<AgentReadFailure | null>
  /** The mono line: contract · status · request id. */
  meta: ComputedRef<string>
  refresh: () => void
}

/**
 * @param request a getter for the current request, or `null` when the palette
 *   is closed or the query has nothing the contract can express. A `null` never
 *   issues a request.
 *
 * The read is executed by the caller, through `refresh`, after it has settled a
 * new request. `useAsyncData`'s own `watch` cannot do it here: with
 * `immediate: false` Nuxt skips the execute on a key change
 * (`(opts.immediate || hadData || wasRunning)` in `asyncData.js`), so a
 * watcher-driven key would never fetch the first time. Driving the call keeps
 * one path that behaves the same in every Nuxt version.
 */
export function usePaletteAgentSearch(request: () => PaletteAgentRequest | null): PaletteAgentSearch {
  const state = useAsyncData<PublicOperatorAgentPage | null>(
    PALETTE_AGENT_KEY,
    () => {
      const current = request()
      if (!current) return Promise.resolve(null)
      return useRequestFetch()<PublicOperatorAgentPage>(paletteAgentUrl(current))
    },
    { immediate: false, server: false, lazy: true },
  )

  const failure = computed(() => (state.error.value ? describeAgentReadFailure(state.error.value) : null))

  return {
    page: computed(() => state.data.value ?? null),
    status: computed(() => state.status.value ?? "idle"),
    failure,
    meta: computed(() => agentFailureMeta(failure.value)),
    refresh: () => void state.refresh(),
  }
}
