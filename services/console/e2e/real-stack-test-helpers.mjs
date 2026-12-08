/**
 * Helpers shared by the real-stack unit proofs.
 *
 * Anything the modules under test already export belongs in an import, not
 * here. This file holds only the local conveniences that both
 * `real-stack.test.mjs` and `real-stack-ownership.test.mjs` need, so neither
 * file grows its own copy.
 */

/** Signal a pid and swallow ESRCH: the process already being gone is a pass. */
export function killQuietly(pid, signal) {
  try {
    process.kill(pid, signal)
  } catch {
    // already gone
  }
}
