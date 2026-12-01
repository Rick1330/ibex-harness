/**
 * A record's display name for the header breadcrumb.
 *
 * The top bar is rendered by the layout, above the page, so a page cannot pass a
 * prop to it. It publishes the label it has already resolved here instead:
 *
 * - **no second read** — the crumb only reuses a record the page loaded, which is
 *   why the middleware-free lookup is a `useState` and not a fetch;
 * - **no stale label** — an entry only labels the exact object id it was
 *   published for, so navigating from a named record to an unnamed one falls back
 *   to the address-bar id rather than labelling the new record with the old name;
 * - **no inferred identity** — publishing a null id or a blank name clears the
 *   entry, so a refused or not-found record keeps the id it was requested by.
 *
 * Ordering note: the layout renders the header before the page's setup publishes,
 * so the server-rendered crumb carries the id and the label replaces it once the
 * page has rendered. The crumb never waits on a read for that.
 */
export type BreadcrumbRecord = { objectId: string; label: string }

export function useBreadcrumbRecord(): {
  publish: (objectId: string | null, label: string | null) => void
  labelFor: (objectId: string | null) => string | null
} {
  const record = useState<BreadcrumbRecord | null>("console.breadcrumb.record", () => null)

  function publish(objectId: string | null, label: string | null): void {
    const name = label?.trim() ?? ""
    record.value = objectId && name ? { objectId, label: name } : null
  }

  function labelFor(objectId: string | null): string | null {
    if (!objectId) return null
    return record.value?.objectId === objectId ? record.value.label : null
  }

  return { publish, labelFor }
}
