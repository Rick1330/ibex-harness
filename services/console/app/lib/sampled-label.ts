/**
 * The header label for a downsampled timeseries read.
 *
 * `operator.timeseries.read.v1` carries both `sampled` and `sample_reason`. The
 * word alone says the window was widened; the reason says how wide, and that is
 * the part a reader needs to judge the bars. Every chart header renders this
 * label from the same helper so the wording cannot drift between boards.
 */

/** The two fields every timeseries fold carries about a sampled read. */
export type SampledRead = {
  sampled: boolean
  /** Why the API downsampled, exactly as the route sent it. */
  sampleReason: string | null
}

/**
 * `downsampled · <reason>` when the API explained the widening, `downsampled`
 * when it did not, and `null` when the read was not sampled (render nothing).
 *
 * The reason is passed through verbatim: the route owns that sentence, and a
 * paraphrase here would be a claim the API did not make.
 */
export function sampledLabel(read: SampledRead | null | undefined): string | null {
  if (!read?.sampled) return null
  return read.sampleReason ? `downsampled · ${read.sampleReason}` : "downsampled"
}
