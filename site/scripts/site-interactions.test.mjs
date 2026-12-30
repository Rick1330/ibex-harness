import assert from 'node:assert/strict'
import { test } from 'node:test'
import { copyExample, searchShortcut, tourStep } from '../app/utils/siteInteractions.ts'

test('search accepts either primary modifier without colliding with other commands', () => {
  const key = { key: 'k', ctrlKey: false, altKey: false, metaKey: false, shiftKey: false }
  assert.equal(searchShortcut(key), false)
  assert.equal(searchShortcut({ ...key, ctrlKey: true }), true)
  assert.equal(searchShortcut({ ...key, key: 'K', metaKey: true }), true)
  assert.equal(searchShortcut({ ...key, metaKey: true, altKey: true }), false)
  assert.equal(searchShortcut({ ...key, ctrlKey: true, shiftKey: true }), false)
  assert.equal(searchShortcut({ ...key, key: 'f', ctrlKey: true }), false)
})

test('scroll tour clamps both ends and reverses at the same boundaries', () => {
  assert.deepEqual([-1, 0, 0.17, 0.4, 0.5, 0.7, 0.9, 1, 2, 0.49].map(p => tourStep(p, 6)),
    [0, 0, 1, 2, 3, 4, 5, 5, 5, 2])
})

test('clipboard status reflects accepted, denied and missing clipboard writes', async () => {
  assert.equal(await copyExample(() => Promise.resolve()), 'Copied')
  assert.equal(await copyExample(() => Promise.reject(new Error('denied'))), 'Copy failed')
  assert.equal(await copyExample(() => { throw new Error('unavailable') }), 'Copy failed')
})
