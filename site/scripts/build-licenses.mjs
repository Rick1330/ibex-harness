// SPDX-License-Identifier: Apache-2.0

// Ship the license material with the deployed site.
//
// The site deployment uploads `site/.output/public` only, so a license file that lives at the
// repository root is never published. EPL-2.0 section 3.1(a) requires a recipient of the
// bundled ELK layout engine to be told how to obtain its source, and section 3.2(b) requires
// the agreement itself to travel with the copy; OFL-1.1 requires the same for the fonts.
// Both are shipped assets, so both texts have to land in `public/`.
//
// Missing input is a build failure, not a warning: a deployment that silently drops a required
// notice is worse than one that refuses to build.

import { access, copyFile, mkdir, readFile, writeFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const root = resolve(here, '../..')
const outDir = resolve(here, '../public/licenses')

const files = [
  { from: resolve(root, 'LICENSE'), to: 'LICENSE', label: 'Apache License 2.0 (this project)' },
  { from: resolve(root, 'NOTICE'), to: 'NOTICE', label: 'Attribution and relicensing record' },
  {
    from: resolve(root, 'engineering/THIRD-PARTY-NOTICES.md'),
    to: 'third-party-notices.md',
    label: 'Third-party inventory and required notices',
  },
  {
    from: resolve(root, 'engineering/licenses/mit.txt'),
    to: 'mit.txt',
    label: 'MIT — retained for contributor-authored portions',
  },
  { from: resolve(root, 'engineering/licenses/epl-2.0.txt'), to: 'epl-2.0.txt', label: 'Eclipse Public License 2.0' },
  { from: resolve(root, 'engineering/licenses/ofl-1.1.txt'), to: 'ofl-1.1.txt', label: 'SIL Open Font License 1.1' },
]

const missing = []
for (const file of files) {
  try {
    await access(file.from)
  } catch {
    missing.push(file.from.slice(root.length + 1))
  }
}

if (missing.length > 0) {
  throw new Error(
    `site license bundle is incomplete; missing: ${missing.join(', ')}. ` +
      'A required notice must not be dropped from the deployment.',
  )
}

await mkdir(outDir, { recursive: true })
for (const file of files) {
  await copyFile(file.from, resolve(outDir, file.to))
}

const rows = files
  .map((file) => `      <li><a href="/licenses/${file.to}">${file.to}</a> — ${file.label}</li>`)
  .join('\n')

const elkStatement = `The deployed site bundles the Eclipse ELK layout engine (elkjs 0.9.3) to
arrange Mermaid diagrams. ELK is licensed under the Eclipse Public License 2.0, which is
included here as <a href="/licenses/epl-2.0.txt">epl-2.0.txt</a>. The corresponding source is
available at <a href="https://github.com/eclipse/elk">github.com/eclipse/elk</a> and
<a href="https://github.com/kieler/elkjs">github.com/kieler/elkjs</a> at the released version.`

const html = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Licenses — IBEX Harness</title>
  </head>
  <body>
    <h1>Licenses</h1>
    <p>
      IBEX Harness is licensed under the Apache License 2.0. Contributor-authored portions
      remain under the MIT License, reproduced in <a href="/licenses/mit.txt">mit.txt</a> and
      recorded in <a href="/licenses/NOTICE">NOTICE</a>. Third-party components keep their own
      terms; the shipped inventory is in
      <a href="/licenses/third-party-notices.md">third-party-notices.md</a>.
    </p>
    <ul>
${rows}
    </ul>
    <h2>Eclipse ELK</h2>
    <p>${elkStatement}</p>
  </body>
</html>
`

await writeFile(resolve(outDir, 'index.html'), html)
