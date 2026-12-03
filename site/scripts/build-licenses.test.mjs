// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile, mkdir } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'

import { build, FILES } from './build-licenses.mjs'

async function workspace() {
  const dir = await mkdtemp(join(tmpdir(), 'licence-bundle-'))
  for (const file of FILES) {
    const target = join(dir, 'root', file.from)
    await mkdir(join(target, '..'), { recursive: true })
    await writeFile(target, `content of ${file.from}\n`)
  }
  return dir
}

test('copies every required licence text into the bundle', async () => {
  const dir = await workspace()
  try {
    const outDir = join(dir, 'public', 'licenses')
    const result = await build({ root: join(dir, 'root'), outDir })

    assert.deepEqual(result.written.sort(), FILES.map((f) => f.to).sort())
    for (const file of FILES) {
      const body = await readFile(join(outDir, file.to), 'utf8')
      assert.equal(body, `content of ${file.from}\n`, `${file.to} should be copied verbatim`)
    }
  } finally {
    await rm(dir, { recursive: true, force: true })
  }
})

test('writes an index that links every shipped text', async () => {
  const dir = await workspace()
  try {
    const outDir = join(dir, 'public', 'licenses')
    await build({ root: join(dir, 'root'), outDir })
    const html = await readFile(join(outDir, 'index.html'), 'utf8')
    for (const file of FILES) {
      assert.match(html, new RegExp(`href="/licenses/${file.to.replace('.', '\\.')}"`))
    }
  } finally {
    await rm(dir, { recursive: true, force: true })
  }
})

test('fails closed when a required text is missing', async () => {
  const dir = await workspace()
  try {
    await rm(join(dir, 'root', 'engineering/licenses/mit.txt'))
    await assert.rejects(
      () => build({ root: join(dir, 'root'), outDir: join(dir, 'public', 'licenses') }),
      /missing: engineering\/licenses\/mit\.txt/,
    )
  } finally {
    await rm(dir, { recursive: true, force: true })
  }
})

test('names every missing text, not just the first', async () => {
  const dir = await workspace()
  try {
    await rm(join(dir, 'root', 'NOTICE'))
    await rm(join(dir, 'root', 'engineering/licenses/epl-2.0.txt'))
    await assert.rejects(
      () => build({ root: join(dir, 'root'), outDir: join(dir, 'public', 'licenses') }),
      (err) => /NOTICE/.test(err.message) && /epl-2\.0\.txt/.test(err.message),
    )
  } finally {
    await rm(dir, { recursive: true, force: true })
  }
})
