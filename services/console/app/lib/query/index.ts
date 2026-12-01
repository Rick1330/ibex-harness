/**
 * Console query language (spec §7).
 *
 * `parseQuery` / `serialiseQuery` for the bar text, `createPredicate` for local
 * filtering, and `toQueryString` / `fromQueryString` for the URL. Pure: no DOM, no
 * Vue, no data access.
 */
export type {
  CompareOperator,
  IxQueryTokenView,
  ParseResult,
  QueryClause,
  QueryError,
  QueryRange,
  QuerySort,
  QueryState,
} from "./types"
export { EMPTY_QUERY_STATE } from "./types"
export { parseQuery, serialiseClause, serialiseQuery, toTokens } from "./parse"
export { clausesForValues } from "./clauses"
export {
  emptyRangeReason,
  groupingReason,
  rangePresetReason,
  sortReason,
  timestampReason,
} from "./url-checks"
export type { PredicateOptions, QueryFieldKind } from "./predicate"
export { createPredicate } from "./predicate"
export {
  emptyQueryState,
  fromQueryString,
  QUERY_PARAMS,
  queryStateFromSearchParams,
  queryStateToSearchParams,
  toQueryString,
} from "./url"
