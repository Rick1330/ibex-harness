import type { QueryClause } from "./types"

/**
 * Clause construction shared by the indexes built on the query language.
 *
 * A facet picks one value, several, or none; that is the same three-way choice
 * in every index, so it lives here instead of in three copies of the same
 * expression. The result preserves the order the caller passed after removing
 * duplicates, because the URL the operator sees is built from these clauses.
 */
export function clausesForValues(field: string, values: string[]): QueryClause[] {
  const unique = [...new Set(values)]
  if (unique.length > 1) {
    return [{ type: "any", field, values: unique, negated: false }]
  }

  const single = unique[0]
  if (single === undefined) return []
  return [{ type: "filter", field, value: single, wildcard: single.includes("*"), negated: false }]
}
