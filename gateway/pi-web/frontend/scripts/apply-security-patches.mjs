import { createHash } from 'node:crypto'
import { readFile, writeFile, access } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = fileURLToPath(new URL('../', import.meta.url))
const checkOnly = process.argv.includes('--check')
const hash = (value) => createHash('sha256').update(value).digest('hex')
const readJson = async (file) => JSON.parse(await readFile(file, 'utf8'))

try {
  const manifest = await readJson(path.join(root, 'scripts/security/braces-3.0.3-patch.json'))
  const lock = await readJson(path.join(root, 'package-lock.json'))
  const packages = Object.keys(lock.packages).filter((entry) => entry === 'node_modules/braces' || entry.endsWith('/node_modules/braces'))
  if (!packages.length) throw new Error('El árbol de dependencias cambió. Revisar si el parche sigue siendo necesario.')
  const guard = await readFile(path.join(root, 'scripts/security/braces-depth-guard.cjs'))
  const operations = []
  for (const entry of packages) {
    const directory = path.resolve(root, entry)
    if (!directory.startsWith(path.join(root, 'node_modules') + path.sep)) throw new Error('Ruta de dependencia no permitida.')
    const metadata = await readJson(path.join(directory, 'package.json'))
    if (metadata.version !== manifest.version) throw new Error(`Versión de braces no revisada: ${metadata.version}`)
    for (const change of manifest.files) {
      const file = path.join(directory, change.file)
      const content = await readFile(file, 'utf8')
      const actual = hash(content)
      if (actual === change.patchedSha256) continue
      if (checkOnly) throw new Error(`Protección ausente o alterada: ${entry}/${change.file}`)
      if (actual !== change.originalSha256) throw new Error(`Contenido de braces no reconocido: ${entry}/${change.file}`)
      let patched = content
      for (const { search, replace } of change.replacements) {
        if (patched.split(search).length !== 2) throw new Error(`Fragmento no reconocido: ${change.file}`)
        patched = patched.replace(search, replace)
      }
      if (hash(patched) !== change.patchedSha256) throw new Error(`Hash del parche incorrecto: ${change.file}`)
      operations.push([file, patched])
    }
    const guardFile = path.join(directory, 'lib/modulinkr-depth-guard.js')
    let existing
    try { await access(guardFile); existing = await readFile(guardFile) } catch (error) { if (error.code !== 'ENOENT') throw error }
    if (existing && hash(existing) !== hash(guard)) throw new Error(`Protección modificada: ${entry}`)
    if (!existing) {
      if (checkOnly) throw new Error(`Protección ausente: ${entry}`)
      operations.push([guardFile, guard])
    }
  }
  for (const [file, content] of operations) await writeFile(file, content)
  console.log(`${manifest.advisory}: ${checkOnly ? 'verificado' : 'aplicado'}; paquetes=${packages.length}; archivos=${operations.length}`)
} catch (error) {
  console.error(`Protección de dependencias: ${error.message}`)
  process.exitCode = 1
}
