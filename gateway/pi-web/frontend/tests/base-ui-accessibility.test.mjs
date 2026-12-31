import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, readFile, writeFile, rm } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { applyAccessibilityPatch } from '../scripts/apply-accessibility-patches.mjs'

const manifest = JSON.parse(await readFile(new URL('../scripts/accessibility/base-ui-1.9.0-dismiss-label.json', import.meta.url), 'utf8'))
const hash = text => createHash('sha256').update(text).digest('hex')
async function fixture(t) {
  const directory = await mkdtemp(path.join(tmpdir(), 'modulinkr-base-ui-'))
  t.after(() => rm(directory, { recursive: true, force: true }))
  await writeFile(path.join(directory, 'package.json'), JSON.stringify({ version: manifest.version }))
  for (const change of manifest.files) {
    let original = await readFile(new URL('../node_modules/@base-ui/react/' + change.file, import.meta.url), 'utf8')
    for (const { search, replace } of [...change.replacements].reverse()) original = original.replace(replace, search)
    assert.equal(hash(original), change.originalSha256)
    const file = path.join(directory, change.file)
    await mkdir(path.dirname(file), { recursive: true })
    await writeFile(file, original)
  }
  return directory
}
const hashes = async directory => Promise.all(manifest.files.map(async change => hash(await readFile(path.join(directory, change.file)))))

test('a clean Base UI installation receives the complete patch exactly once', async t => {
  const directory = await fixture(t)
  assert.equal(await applyAccessibilityPatch(directory, manifest), 8)
  assert.deepEqual(await hashes(directory), manifest.files.map(change => change.patchedSha256))
  assert.equal(await applyAccessibilityPatch(directory, manifest), 0)
  assert.equal(await applyAccessibilityPatch(directory, manifest, true), 0)
})
test('unknown dependency content aborts before writing any pending file', async t => {
  const directory = await fixture(t)
  await writeFile(path.join(directory, manifest.files.at(-1).file), 'unexpected dependency content')
  const before = await hashes(directory)
  await assert.rejects(applyAccessibilityPatch(directory, manifest), /Unrecognized Base UI content/)
  assert.deepEqual(await hashes(directory), before)
})
test('an unreviewed Base UI version cannot receive the patch', async t => {
  const directory = await fixture(t)
  await writeFile(path.join(directory, 'package.json'), JSON.stringify({ version: '99.0.0' }))
  const before = await hashes(directory)
  await assert.rejects(applyAccessibilityPatch(directory, manifest), /Unreviewed Base UI version/)
  assert.deepEqual(await hashes(directory), before)
})
test('the verification mode reports a missing patch without installing it', async t => {
  const directory = await fixture(t)
  const before = await hashes(directory)
  await assert.rejects(applyAccessibilityPatch(directory, manifest, true), /Accessibility patch is missing/)
  assert.deepEqual(await hashes(directory), before)
})
