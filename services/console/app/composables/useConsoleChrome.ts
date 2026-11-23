import { computed } from "vue"

import {
  DEFAULT_TIME_RANGE,
  liveTailView,
  nextLiveTail,
  type LiveTailState,
} from "@/lib/shell-state"

/**
 * Console chrome state: the time range and the live tail.
 *
 * Shared through `useState`, so the header control and any page read the same
 * value. Nothing here fetches: a page decides what "live" means for its surface
 * and calls `registerLiveTail` when a stream is attached. Until then the tail is
 * off and the control says so instead of showing a pulse that means nothing.
 */
export function useConsoleChrome() {
  const range = useState<string>("console.chrome.range", () => DEFAULT_TIME_RANGE)
  const liveTail = useState<LiveTailState>("console.chrome.liveTail", () => "off")
  const liveTailSupported = useState<boolean>("console.chrome.liveTailSupported", () => false)

  const view = computed(() => liveTailView(liveTail.value, liveTailSupported.value))

  function setRange(value: string): void {
    range.value = value
  }

  /** Called by a page when it attaches a stream, so the control becomes real. */
  function registerLiveTail(supported: boolean): void {
    liveTailSupported.value = supported
    if (!supported) liveTail.value = "off"
  }

  function cycleLiveTail(): void {
    if (!liveTailSupported.value) return
    liveTail.value = nextLiveTail(liveTail.value)
  }

  function resetLiveTail(): void {
    liveTail.value = "off"
  }

  return {
    range: computed(() => range.value),
    setRange,
    liveTail: computed(() => liveTail.value),
    liveTailSupported: computed(() => liveTailSupported.value),
    liveTailView: view,
    cycleLiveTail,
    registerLiveTail,
    resetLiveTail,
  }
}
