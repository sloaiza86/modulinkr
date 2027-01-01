import { createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = fileURLToPath(new URL('../', import.meta.url))
const checkOnly = process.argv.includes('--check')
const hash = value => createHash('sha256').update(value).digest('hex')
const readJson = async file => JSON.parse(await readFile(file, 'utf8'))

export async function applyAccessibilityPatch(directory, manifest, checkOnly = false) {
  const metadata = await readJson(path.join(directory, 'package.json'))
  if (metadata.version !== manifest.version) throw new Error(`Unreviewed Base UI version: ${metadata.version}`)
  const operations = []
  for (const change of manifest.files) {
    const file = path.resolve(directory, change.file)
    if (!file.startsWith(directory + path.sep)) throw new Error('Dependency path is not allowed.')
    const content = await readFile(file, 'utf8')
    const actual = hash(content)
    if (actual === change.patchedSha256) continue
    if (actual !== change.originalSha256) throw new Error(`Unrecognized Base UI content: ${change.file}`)
    if (checkOnly) throw new Error(`Accessibility patch is missing: ${change.file}`)
    let patched = content
    for (const { search, replace } of change.replacements) {
      if (patched.split(search).length !== 2) throw new Error(`Unrecognized patch fragment: ${change.file}`)
      patched = patched.replace(search, replace)
    }
    if (hash(patched) !== change.patchedSha256) throw new Error(`Patch hash does not match: ${change.file}`)
    operations.push([file, patched])
  }
  for (const [file, content] of operations) await writeFile(file, content)
  return operations.length
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const manifest = await readJson(path.join(root, 'scripts/accessibility/base-ui-1.9.0-dismiss-label.json'))
    const changed = await applyAccessibilityPatch(path.join(root, 'node_modules/@base-ui/react'), manifest, checkOnly)
    console.log(`Base UI accessibility patch: ${checkOnly ? 'verified' : 'applied'}; version=${manifest.version}; files=${changed}`)
  } catch (error) {
    console.error(`Dependency accessibility patch failed: ${error.message}`)
    process.exitCode = 1
  }
}
