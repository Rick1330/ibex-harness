import { onBeforeUnmount, onMounted, ref } from "vue"

type ShortcutHandlers = Record<string, (() => void) | undefined>

const GOVERN_ROUTES: Record<string, string> = {
  p: "/policies",
  d: "/drift",
  a: "/audit",
  e: "/evidence",
  b: "/budgets",
  n: "/analytics",
  x: "/explore",
}

function isTypingTarget(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && Boolean(target.closest("input, textarea, select, [contenteditable]"))
}

function isDialogEscape(event: KeyboardEvent): boolean {
  return (
    event.key === "Escape" &&
    event.target instanceof HTMLElement &&
    Boolean(event.target.closest('[role="dialog"], [data-reka-popper-content-wrapper]'))
  )
}

function isEnterOnControl(event: KeyboardEvent): boolean {
  return (
    event.key === "Enter" &&
    event.target instanceof HTMLElement &&
    Boolean(
      event.target.closest(
        "a, button, summary, input, select, textarea, [contenteditable], [role='button'], [role='switch']",
      ),
    )
  )
}

/**
 * Shared keyboard layer for the govern surfaces.
 *
 * Handles the global `?` sheet, the `g` chord (g then p/d/a/e/b/n/x), `/` focus and
 * per-page single-key handlers. Per-page handlers win over the chord.
 */
export function useGovernShortcuts(options: {
  /** Extra single-key handlers, e.g. { j: () => move(1) }. */
  keys?: ShortcutHandlers
  /** Focus target for `/`. */
  onSearch?: () => void
  /** Called for Escape when nothing else consumed it. */
  onEscape?: () => void
}) {
  const helpOpen = ref(false)
  let chord = false
  let chordTimer: ReturnType<typeof setTimeout> | null = null

  function cancelChord(): void {
    chord = false
    if (chordTimer) {
      clearTimeout(chordTimer)
      chordTimer = null
    }
  }

  function handleChord(event: KeyboardEvent): boolean {
    if (!chord) return false
    cancelChord()
    const path = GOVERN_ROUTES[event.key.toLowerCase()]
    if (!path) return false
    event.preventDefault()
    void navigateTo(path)
    return true
  }

  function handleEscape(event: KeyboardEvent): void {
    if (helpOpen.value) {
      helpOpen.value = false
      return
    }
    if (options.onEscape) {
      event.preventDefault()
      options.onEscape()
    }
  }

  function handleSingleKey(event: KeyboardEvent): void {
    const handler = options.keys?.[event.key.toLowerCase()]
    if (!handler || isEnterOnControl(event)) return
    if (event.key === " " && event.target !== document.body && event.target !== document.documentElement) return
    event.preventDefault()
    handler()
  }

  function onKeydown(event: KeyboardEvent): void {
    if (event.metaKey || event.ctrlKey || event.altKey) return
    // A component (e.g. the shared grid) already handled the key. Defer instead
    // of running the page shortcut a second time, and drop a pending `g` chord:
    // a grid-handled key must not leave the chord armed for the next key press.
    if (event.defaultPrevented) {
      cancelChord()
      return
    }

    /*
     * A dialog owns Escape. `reka-ui` closes the layer and restores focus, but
     * it listens on `window` too and ignores an event another handler has
     * already `preventDefault`ed — so swallowing Escape here (or clearing the
     * page selection with it) would leave the console's drawers, sheets and
     * popovers impossible to dismiss with the keyboard on exactly the pages
     * that use this shortcut layer.
     */
    if (isDialogEscape(event)) return

    if (isTypingTarget(event.target)) {
      if (event.key === "Escape" && options.onEscape) options.onEscape()
      return
    }

    if (handleChord(event)) return

    if (event.key === "g" || event.key === "G") {
      event.preventDefault()
      chord = true
      chordTimer = setTimeout(cancelChord, 1_200)
      return
    }

    if (event.key === "?") {
      event.preventDefault()
      helpOpen.value = true
      return
    }

    if (event.key === "/" && options.onSearch) {
      event.preventDefault()
      options.onSearch()
      return
    }

    if (event.key === "Escape") {
      handleEscape(event)
      return
    }

    handleSingleKey(event)
  }

  onMounted(() => window.addEventListener("keydown", onKeydown))
  onBeforeUnmount(() => {
    window.removeEventListener("keydown", onKeydown)
    cancelChord()
  })

  return { helpOpen }
}
