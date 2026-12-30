import test from 'node:test'
import assert from 'node:assert/strict'
import { memories, packForBudget } from '../app/data/packing.ts'
import { blank, matches, saveView, toggleFacet } from '../app/data/filters.ts'
import { activity, retrievals } from '../app/data/context.ts'
import { exchanges } from '../app/data/conversations.ts'
import { tables } from '../app/data/console.ts'
import snapshot from '../app/data/tables.json' with { type: 'json' }
import { coverDiagram, sortSections, workloadHash, sectionIds } from '../app/data/presentation.ts'

Object.assign(tables, snapshot)

test('the best possible pack fits at every slider position', () => {
  const scores = Array.from({ length: 897 }, () => 0)
  for (const item of memories) {
    for (let i = 896; i >= item.tokens; i--) {
      scores[i] = Math.max(scores[i], scores[i - item.tokens] + item.score)
    }
  }
  for (let budget = 96; budget <= 896; budget += 16) {
    const pack = packForBudget(budget)
    assert.ok(pack.tokens <= budget)
    assert.equal(pack.score, scores[budget])
  }
  assert.deepEqual(packForBudget(512).items.map(item => item.tokens), [256, 160, 96])
})

test('words, preset and facets intersect and saved filters are independent', () => {
  const view = blank()
  const row = { id: 'ABC', fields: { Status: 'errored', Agent: 'Support' } }
  view.query = '  SUPPORT  abc '
  view.preset = 'Errored'
  view.facet = toggleFacet(view.facet, 'Status', 'active')
  assert.equal(matches(row, view, 'sessions'), false)
  view.facet = toggleFacet(view.facet, 'Status', 'errored')
  assert.equal(matches(row, view, 'sessions'), true)
  assert.equal(matches(row, view, 'agents'), false)
  const saved = []
  saveView(saved, view)
  saveView(saved, view)
  view.facet.Status.pop()
  assert.equal(saved.length, 1)
  assert.deepEqual(saved[0].facet.Status, ['active', 'errored'])
  assert.deepEqual(toggleFacet(view.facet, 'Status', 'active'), { Status: [] })
})

test('retrievals resolve and memory history follows turn then descending score', () => {
  const history = tables.sessions.rows.flatMap(activity)
  const extracted = history.filter(event => event.action === 'Extracted')
  for (const memory of tables.memories.rows) {
    const source = memory.fields['Extracted from']
    const origins = extracted.filter(event => event.memory === memory)
    if (source === 'import' || source === '—') assert.deepEqual(origins, [])
    else assert.deepEqual(origins.map(event => event.turn), [Number(source.split('· T')[1])])
    for (const event of retrievals(memory)) {
      assert.ok(tables.sessions.rows.includes(event.session))
      assert.ok(event.turn > 0 && event.turn <= Number(event.session.fields.Turns))
    }
  }
  const session = tables.sessions.rows.find(row => row.id === '7c3f9e21')
  const events = activity(session)
  assert.deepEqual(events.filter(e => e.turn === 2 && e.action !== 'Extracted')
    .map(e => [e.score, e.action]), [
    ['0.91', 'Recalled'], ['0.77', 'Recalled'], ['0.71', 'Recalled'],
    ['0.58', 'Excluded'], ['0.41', 'Excluded'],
  ])
  assert.deepEqual(events.map(e => e.turn), events.map(e => e.turn).sort((a, b) => a - b))
})

test('consequential calls wait for the confirmation turn', () => {
  for (const [id, tool] of [['90d4c1b8', 'issue_refund'], ['41ba97c0', 'issue_label']]) {
    const turns = exchanges(tables.sessions.rows.find(row => row.id === id))
    assert.equal(turns.at(-1)[2], tool)
    assert.ok(turns.slice(0, -1).every(turn => turn[2] !== tool))
  }
})

test('release notes preserve ties and the original input', () => {
  const rows = ['Fixes', 'Features', 'Security', 'Migration', 'Upgrade', 'Docs'].map(title => ({ title }))
  assert.deepEqual(sortSections(rows).map(row => row.title), ['Migration', 'Upgrade', 'Security', 'Features', 'Fixes', 'Docs'])
  assert.equal(rows[0].title, 'Fixes')
})

test('covers use one-based positions and workload links stay on known sections', () => {
  assert.equal(coverDiagram(2)[0], 'Candidate')
  for (const index of [0, -1, 5, 1.5]) assert.deepEqual(coverDiagram(index), coverDiagram(1))
  for (const id of sectionIds) assert.equal(workloadHash('#' + id), '#' + id)
  for (const value of ['proxy', '#missing', '']) assert.equal(workloadHash(value), '')
})

test('packed customer memories follow the same customer across sessions', () => {
  for (const memory of tables.memories.rows) {
    const origin = tables.sessions.rows.find(row => memory.fields['Extracted from'].includes(row.id))
    if (!origin) continue
    for (const event of retrievals(memory).filter(item => item.packed)) {
      assert.equal(event.session.fields.User, origin.fields.User, memory.id)
    }
  }
})

test('the sample refund session follows the source and asks before issuing the refund', () => {
  const source = tables.sessions.rows.find(row => row.id === '7c3f9e21')
  const preference = tables.memories.rows.find(row => row.id === '8e2c4a1f')
  const uses = retrievals(preference)
  assert.ok(uses.length > 0)
  for (const { session } of uses) assert.ok(session.fields.When > source.fields.When)
  const refund = uses.find(event => event.session.id === '90d4c1b8')
  assert.equal(refund.score, '0.82')
  const turns = exchanges(refund.session)
  assert.match(turns[1][1], /original card\. Proceed\?/)
  assert.equal(turns[2][0], 'Yes, refund the original card.')
  assert.equal(turns[2][2], 'issue_refund')
})
