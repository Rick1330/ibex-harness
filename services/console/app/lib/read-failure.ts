import type { Ref } from "vue"

/**
 * The failure a live read records in serialisable state.
 *
 * `useSurfaceData` reduces an error to its message, so a page keeps its own
 * classified failure beside the read result. The state has to describe the
 * **last read**, not the last failure it ever saw: a read that resolves clears
 * what an earlier one recorded. Without that, a 401 that a later read recovers
 * from leaves the page behind its own refusal verdict — the sign-in succeeds,
 * the retry succeeds, and the list stays locked behind the sign-in block.
 */
export type ReadFailureRecorder = {
  /** Store the classified failure. The caller still rethrows it to its surface. */
  record: (error: unknown) => void
  /** The read resolved: forget the failure it replaces. */
  clear: () => void
}

export function createReadFailureRecorder<T>(
  target: Ref<T | null>,
  describe: (error: unknown) => T,
): ReadFailureRecorder {
  return {
    record(error: unknown): void {
      target.value = describe(error)
    },
    clear(): void {
      target.value = null
    },
  }
}
