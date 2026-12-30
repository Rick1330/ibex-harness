import { spawnSync } from 'node:child_process'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(new URL('../../.github/scripts/site-smoke.sh', import.meta.url))
function check(input) {
  const result = spawnSync(script, ['--check-home'], { input, encoding: 'utf8' })
  if (result.error) throw result.error
  return result.status
}
test('home smoke check accepts inline emphasis and line breaks', () => {
  assert.equal(check('<h1 data-v-abc>Agent memory,<br>scoped to each <em>tenant</em>.</h1>'), 0)
})
test('home smoke check rejects stale or missing headings', () => {
  assert.equal(check('<h1>Memory for agents. Control for you.</h1>'), 1)
  assert.equal(check('<p>Agent memory, scoped to each tenant.</p>'), 1)
})
