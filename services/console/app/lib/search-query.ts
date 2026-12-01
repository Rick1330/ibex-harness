import {
  parseQuery,
  serialiseClause,
  type IxQueryTokenView,
  type QueryError,
  type QueryState,
} from "@/lib/query"

/**
 * The palette's editor over the console query language (board 06 + board 03).
 *
 * There is one parser (`app/lib/query/parse.ts`): this module splits the raw
 * text into the part that is already committed and the fragment being typed,
 * hands **all** semantics to `parseQuery`, and asks `serialiseClause` to write a
 * completed token back. It never re-implements the grammar.
 *
 * The split is an editor concern, not a second parser. It recognises quotes and
 * parentheses only so a space inside `agent:("Support Concierge" OR …)` does not
 * become a new fragment; the meaning of the text is decided by `parseQuery`.
 */

export type PaletteQuery = {
  /** Exactly what the field holds. */
  raw: string
  /** Clauses before the fragment, trimmed. Rendered as `IxQueryToken`s. */
  committed: string
  /** The clause being typed; what Tab completes and what suggestions describe. */
  fragment: string
  /** Parse output for the committed clauses: what the tokens render. */
  tokens: IxQueryTokenView[]
  /** Parse errors in the committed text; the fragment's half-typed clause is not an error. */
  errors: QueryError[]
  /** The whole raw text parsed, or the committed clauses while a `field:` is half-typed. */
  state: QueryState
  /**
   * `state` without its free-text clauses. The Agents read applies the text
   * server-side, so re-testing it against `label`/`detail`/`id` would hide a row
   * the API matched on a field this palette does not carry.
   */
  structured: QueryState
  /**
   * One entry per clause value, in query order: the free text and the filter
   * values. Used to rank rows and to highlight the match. Not what the Agents
   * read sends: `searchTextFor` keeps free text apart from filter values.
   */
  terms: string[]
}

export type PaletteSuggestion = {
  id: string
  field: string
  /** `null` for a field-name suggestion (`agent:`). */
  value: string | null
  /** What the chip shows. */
  label: string
  /** The editable text a completion leaves behind. */
  replaceWith: string
}

export type SuggestionOptions = {
  /** Known values per query field, derived from the rows that are loaded. */
  values: Record<string, string[]>
  /** Field names to offer, in order. Defaults to the palette's declared fields. */
  fields?: string[]
  limit?: number
}

const DEFAULT_FIELDS = ["agent", "status", "provider", "model", "tag", "scope", "has"]

/** Fields whose values are a fixed vocabulary rather than a row value. */
const STATIC_VALUES: Record<string, string[]> = {
  scope: ["sessions", "memories", "agents", "runs", "pages", "directives", "tools"],
  has: ["status", "provider", "model", "tag", "scope", "agent"],
}

export function splitEditableTail(raw: string): { committed: string; fragment: string } {
  let quote = false
  let depth = 0
  let boundary = -1

  for (let index = 0; index < raw.length; index += 1) {
    const character = raw[index]
    if (character === '"') {
      quote = !quote
      continue
    }
    if (quote) continue
    if (character === "(") depth += 1
    else if (character === ")") depth = Math.max(0, depth - 1)
    else if (depth === 0 && character !== undefined && /\s/.test(character)) boundary = index
  }

  if (boundary === -1) return { committed: "", fragment: raw }
  return { committed: raw.slice(0, boundary).trimEnd(), fragment: raw.slice(boundary + 1) }
}

function termsOf(state: QueryState): string[] {
  const terms: string[] = []
  for (const clause of state.clauses) {
    if (clause.type === "text") terms.push(clause.value)
    else if (clause.type === "filter") terms.push(clause.value)
    else if (clause.type === "any") terms.push(...clause.values)
  }
  return terms.filter((term) => term.length > 0)
}

/** `agent:` with no value yet: a field name being typed, not a clause. */
export function isAwaitingValue(fragment: string): boolean {
  return /^[A-Za-z_][\w.-]*:$/.test(fragment)
}

export function readPaletteQuery(raw: string): PaletteQuery {
  const { committed, fragment } = splitEditableTail(raw)
  // A half-typed `field:` must not clear the list: it is not a clause yet, and
  // `parseQuery` would read it as an invalid one kept as free text. Evaluate the
  // committed clauses until a value exists.
  const effective = isAwaitingValue(fragment) ? committed : raw
  const parsed = parseQuery(effective)
  const committedParse = parseQuery(committed)

  return {
    raw,
    committed,
    fragment,
    tokens: committedParse.tokens,
    errors: committedParse.errors,
    state: parsed.state,
    structured: { ...parsed.state, clauses: parsed.state.clauses.filter((clause) => clause.type !== "text") },
    terms: termsOf(parsed.state),
  }
}

/** Suggested values for a field: the static vocabulary first, then what is loaded. */
export function valuesFor(field: string, options: SuggestionOptions): string[] {
  const statics = STATIC_VALUES[field] ?? []
  const loaded = options.values[field] ?? []
  return [...new Set([...statics, ...loaded])]
}

/**
 * Complete the fragment into a field name (`agent:`) or a field and value
 * (`status:active `). Values are written with `serialiseClause`, so a value that
 * needs quoting is quoted exactly the way the parser expects to read it back.
 */
export function suggestionsFor(query: PaletteQuery, options: SuggestionOptions): PaletteSuggestion[] {
  const fields = options.fields ?? DEFAULT_FIELDS
  const limit = options.limit ?? 5
  const fragment = query.fragment
  if (fragment === "") return []
  const colon = fragment.indexOf(":")

  if (colon === -1) {
    const prefix = fragment.toLowerCase()
    return fields
      .filter((field) => field.startsWith(prefix))
      .slice(0, limit)
      .map((field) => ({
        id: `field:${field}`,
        field,
        value: null,
        label: `${field}:`,
        replaceWith: `${field}:`,
      }))
  }

  const field = fragment.slice(0, colon)
  const prefix = fragment.slice(colon + 1).toLowerCase()
  if (!fields.includes(field)) return []

  return valuesFor(field, options)
    .filter((value) => value.toLowerCase().startsWith(prefix))
    .slice(0, limit)
    .map((value) => ({
      id: `value:${field}:${value}`,
      field,
      value,
      label: serialiseClause({ type: "filter", field, value, wildcard: false, negated: false }),
      replaceWith: `${serialiseClause({ type: "filter", field, value, wildcard: false, negated: false })} `,
    }))
}

/** The raw text after completing `suggestion`, keeping every committed clause. */
export function applyCompletion(query: PaletteQuery, suggestion: PaletteSuggestion): string {
  return query.committed ? `${query.committed} ${suggestion.replaceWith}` : suggestion.replaceWith
}

/** Drop the last committed clause (Backspace on an empty fragment). */
export function removeLastClause(committed: string): string {
  return splitEditableTail(committed).committed
}

/**
 * The trimmed free text the Agents read sends as `search`.
 *
 * Free text only: a clause such as `status:active` is a filter, and sending its
 * value to the contract's `search` would ask the server to match the word
 * "active" in an agent's name or description. The read carries `status` and
 * `tags` as their own parameters instead (`search-read.ts`), and the remaining
 * structured clauses are applied by `createPredicate`.
 */
export function searchTextFor(query: PaletteQuery): string | null {
  const words: string[] = []
  for (const clause of query.state.clauses) {
    if (clause.type === "text" && !clause.negated) words.push(clause.value)
  }
  const text = words.join(" ").trim()
  return text.length > 0 ? text : null
}
