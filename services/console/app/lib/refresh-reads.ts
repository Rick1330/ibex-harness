/**
 * Re-read helpers shared by the pages that own several live reads.
 *
 * A page's "Re-read" control is a promise about every source on the page. When
 * a chart's read was added without being added here, a refresh only re-read the
 * rows and Retry could not recover a failed chart. Each page therefore passes
 * its reads as a required object, so a read added to the page is a type error at
 * the call site until it is included.
 */

export type ReadRefresher = { refresh: () => Promise<unknown> }

/** Re-read every source; one refusal does not stop the others. */
export function refreshReads(reads: readonly ReadRefresher[]): Promise<void> {
  return Promise.allSettled(reads.map((read) => read.refresh())).then(() => undefined)
}
