type Shortcut = Pick<KeyboardEvent, 'ctrlKey' | 'metaKey' | 'key' | 'shiftKey' | 'altKey'>

export function searchShortcut(event: Shortcut) {
  return !event.shiftKey && !event.altKey && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k'
}

export function tourStep(progress: number, count: number) {
  return Math.min(count - 1, Math.max(0, Math.floor(progress * count)))
}

export async function copyExample(write: () => Promise<void>) {
  try {
    await write()
    return 'Copied'
  } catch {
    return 'Copy failed'
  }
}
