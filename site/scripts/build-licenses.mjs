// SPDX-License-Identifier: Apache-2.0

// Ship the licence material with the deployed site.
//
// The site deployment uploads `site/.output/public` only, so a licence file that lives at the
// repository root is never published. EPL-2.0 section 3.1(a) requires a recipient of the
// bundled ELK layout engine to be told how to obtain its source, and section 3.2(b) requires
// the agreement itself to travel with the copy; OFL-1.1 requires the same for the fonts.
// Both are shipped assets, so both texts have to land in `public/`.
//
// Missing input is a build failure, not a warning: a deployment that silently drops a required
// notice is worse than one that refuses to build.

import { access, copyFile, mkdir, readFile, writeFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const defaultRoot = resolve(here, '../..')
const defaultOut = resolve(here, '../public/licenses')

export const FILES = [
  { from: 'LICENSE', to: 'LICENSE', label: 'Apache License 2.0 (this project)' },
  { from: 'NOTICE', to: 'NOTICE', label: 'Attribution and relicensing record' },
  {
    from: 'engineering/THIRD-PARTY-NOTICES.md',
    to: 'third-party-notices.md',
    label: 'Third-party inventory and required notices',
  },
  {
    from: 'engineering/licenses/mit.txt',
    to: 'mit.txt',
    label: 'MIT — retained for contributor-authored portions',
  },
  {
    from: 'engineering/licenses/epl-2.0.txt',
    to: 'epl-2.0.txt',
    label: 'Eclipse Public License 2.0',
  },
  {
    from: 'engineering/licenses/ofl-1.1.txt',
    to: 'ofl-1.1.txt',
    label: 'SIL Open Font License 1.1',
  },
]

export async function build({ root = defaultRoot, outDir = defaultOut } = {}) {
  const missing = []
  for (const file of FILES) {
    try {
      await access(resolve(root, file.from))
    } catch {
      missing.push(file.from)
    }
  }

  if (missing.length > 0) {
    throw new Error(
      `site licence bundle is incomplete; missing: ${missing.join(', ')}. ` +
        'A required notice must not be dropped from the deployment.',
    )
  }

  await mkdir(outDir, { recursive: true })
  for (const file of FILES) {
    await copyFile(resolve(root, file.from), resolve(outDir, file.to))
  }

  const rows = FILES.map(
    (file) => `      <li><a href="/licenses/${file.to}">${file.to}</a> — ${file.label}</li>`,
  ).join('\n')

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
  return { written: FILES.map((file) => file.to), missing }
}

// Run only when invoked directly, so tests can call build() with their own root.
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  await build()
}
