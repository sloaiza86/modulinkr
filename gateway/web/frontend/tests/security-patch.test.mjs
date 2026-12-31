import assert from 'node:assert/strict'
import test from 'node:test'
import { execFileSync, spawnSync } from 'node:child_process'
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const manifest = JSON.parse(readFileSync(path.join(root, 'scripts/security/braces-3.0.3-patch.json'), 'utf8'))

function fixture() {
  const directory = mkdtempSync(path.join(os.tmpdir(), 'modulinkr-security-test-'))
  mkdirSync(path.join(directory, 'scripts/security'), { recursive: true })
  cpSync(path.join(root, 'scripts/security'), path.join(directory, 'scripts/security'), { recursive: true })
  cpSync(path.join(root, 'scripts/apply-security-patches.mjs'), path.join(directory, 'scripts/apply-security-patches.mjs'))
  mkdirSync(path.join(directory, 'node_modules/braces/lib'), { recursive: true })
  writeFileSync(path.join(directory, 'node_modules/braces/package.json'), JSON.stringify({ version: '3.0.3' }))
  writeFileSync(path.join(directory, 'package-lock.json'), JSON.stringify({ packages: { 'node_modules/braces': { version: '3.0.3' } } }))
  for (const change of manifest.files) {
    let original = readFileSync(path.join(root, 'node_modules/braces', change.file), 'utf8')
    for (const { search, replace } of [...change.replacements].reverse()) original = original.replace(replace, search)
    writeFileSync(path.join(directory, 'node_modules/braces', change.file), original)
  }
  return directory
}
const run = (directory, ...args) => spawnSync(process.execPath, ['scripts/apply-security-patches.mjs', ...args], { cwd: directory, encoding: 'utf8', timeout: 10000 })

test('una instalación sin protección bloquea las comprobaciones y la aplicación es reproducible', () => {
  const directory = fixture()
  try {
    assert.equal(run(directory, '--check').status, 1)
    assert.equal(run(directory).status, 0)
    assert.equal(run(directory, '--check').status, 0)
    assert.match(run(directory).stdout, /archivos=0/)
    const target = path.join(directory, 'node_modules/braces/lib/compile.js')
    writeFileSync(target, readFileSync(target, 'utf8') + '\n')
    assert.equal(run(directory, '--check').status, 1)
    assert.equal(run(directory).status, 1)
  } finally { rmSync(directory, { recursive: true, force: true }) }
})

test('un cambio no revisado de versión se detiene antes de aplicar el parche', () => {
  const directory = fixture()
  try {
    writeFileSync(path.join(directory, 'node_modules/braces/package.json'), JSON.stringify({ version: '3.0.4' }))
    const result = run(directory)
    assert.equal(result.status, 1)
    assert.match(result.stderr, /Versión de braces no revisada/)
  } finally { rmSync(directory, { recursive: true, force: true }) }
})

test('se reproduce el agotamiento con pila limitada y se bloquea con la protección', () => {
  const directory = fixture()
  try {
    cpSync(path.join(root, 'node_modules/braces/index.js'), path.join(directory, 'node_modules/braces/index.js'))
    for (const file of ['constants.js', 'utils.js']) cpSync(path.join(root, 'node_modules/braces/lib', file), path.join(directory, 'node_modules/braces/lib', file))
    const source = 'const b=require("./node_modules/braces");try{b.compile("{".repeat(4998)+"a,b"+"}".repeat(4998));console.log("accepted")}catch(e){console.log(e.name+":"+e.message)}'
    const options = { cwd: directory, encoding: 'utf8', timeout: 10000, env: { ...process.env, NODE_PATH: path.join(root, 'node_modules') } }
    const before = execFileSync(process.execPath, ['--stack-size=512', '-e', source], options)
    assert.match(before, /RangeError:Maximum call stack size exceeded/)
    assert.equal(run(directory).status, 0)
    const after = execFileSync(process.execPath, ['--stack-size=512', '-e', source], options)
    assert.match(after, /SyntaxError:braces: maximum nesting depth exceeded/)
  } finally { rmSync(directory, { recursive: true, force: true }) }
})
