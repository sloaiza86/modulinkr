import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import test from 'node:test'
import ts from 'typescript'
import { localizedCatalog } from '../src/lib/locale.ts'
import { newPasswordIssue } from '../src/lib/account-password.ts'

const root = fileURLToPath(new URL('../src/', import.meta.url))
const read = file => readFileSync(path.join(root, file), 'utf8')
const json = file => JSON.parse(read(file))

test('la contraseña de cuenta se cuenta por puntos de código y se confirma sin recortar espacios', () => {
  for (const [size, issue] of [[0, 'required'], [11, 'passwordTooShort'], [12, null], [256, null], [257, 'passwordTooLong']]) {
    const value = '🔐'.repeat(size)
    assert.equal(newPasswordIssue(value, value), issue)
  }
  const generated = crypto.randomUUID()
  assert.equal(newPasswordIssue(generated, generated + ' '), 'mismatch')
  for (const control of ['\t', '\n', '\u001f']) {
    assert.equal(newPasswordIssue(generated + control, generated + control), 'passwordCharacters')
  }
  const help = json('locales/setup.es.json').demo.passwordHelp
  assert.equal(json('locales/es.json').access.passwordRequirements, help)
  assert.equal(json('review/users-copy.es.json').errors.passwordRequirements, help)
  for (const file of readdirSync(path.join(root, 'locales')).filter(name => /^setup\..+\.json$/.test(name))) {
    const labels = json('locales/' + file)
    const {passwordTooShort, passwordTooLong, passwordCharacters} = labels.flowReview.errors
    assert.match(labels.demo.passwordHelp, /12/, file)
    assert.doesNotMatch(labels.demo.passwordHelp, /256/, file)
    assert.match(passwordTooShort, /12/, file)
    assert.match(passwordTooLong, /256/, file)
    assert.equal(new Set([labels.demo.passwordHelp, passwordTooShort, passwordTooLong, passwordCharacters]).size, 4)
    if (file === 'setup.es.json') for (const key of ['passwordTooShort', 'passwordTooLong', 'passwordCharacters']) {
      assert.equal(labels.flowReview.errors[key], json('locales/es.json').access[key])
      assert.equal(labels.flowReview.errors[key], json('review/users-copy.es.json').errors[key])
    }
  }
})

test('un catálogo parcial hereda las claves ausentes sin alterar el original ni mezclar listas', () => {
  const es = { actions: { accept: 'Aceptar', cancel: 'Cancelar' }, items: ['a', 'b'] }
  const en = { actions: { accept: 'Accept' }, items: ['c'] }
  assert.deepEqual(localizedCatalog({ es, en }, 'en'), { actions: { accept: 'Accept', cancel: 'Cancelar' }, items: ['c'] })
  assert.equal(localizedCatalog({ es, en }, 'eu'), es)
  assert.equal(es.actions.accept, 'Aceptar')
})

test('las traducciones conservan las variables y solo sustituyen claves que existen en el idioma base', () => {
  const variables = text => (text.match(/\{\w+\}/g) ?? []).sort()
  function compare(base, translation, key) {
    if (typeof translation === 'string') {
      assert.equal(typeof base, 'string', key)
      assert.deepEqual(variables(translation), variables(base), key)
      if (base.trim()) assert.ok(translation.trim(), key)
      return
    }
    if (!translation || typeof translation !== 'object') return
    assert.ok(base && typeof base === 'object', key)
    if (Array.isArray(translation)) assert.equal(translation.length, base.length, key)
    for (const [part, value] of Object.entries(translation)) {
      assert.ok(Object.hasOwn(base, part), key + '.' + part)
      compare(base[part], value, key + '.' + part)
    }
  }
  for (const file of readdirSync(root, { recursive: true })) {
    const base = file.replace(/\.(en|ca|ca-valencia|gl|eu|oc-aranes)\.json$/, '.es.json')
    if (file !== base) compare(json(base), json(file), file)
  }
})

test('el texto y los nombres accesibles de la aplicación se declaran en catálogos', () => {
  const literals = []
  for (const file of readdirSync(root, { recursive: true }).filter(name => name.endsWith('.tsx'))) {
    const source = ts.createSourceFile(file, read(file), ts.ScriptTarget.Latest, true)
    function inspect(node) {
      if (ts.isJsxText(node) && /\p{L}/u.test(node.text) && node.text.trim() !== 'h') literals.push([file, node.text.trim()])
      if (ts.isJsxAttribute(node) && ['aria-label', 'title', 'placeholder', 'alt'].includes(node.name.getText()) &&
          node.initializer && ts.isStringLiteral(node.initializer) && /\p{L}/u.test(node.initializer.text)) {
        literals.push([file, node.initializer.text])
      }
      ts.forEachChild(node, inspect)
    }
    inspect(source)
  }
  assert.deepEqual(literals, [])
})
