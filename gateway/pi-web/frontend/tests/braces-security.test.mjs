import assert from 'node:assert/strict'
import test from 'node:test'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const braces = require('braces')
const micromatch = require('micromatch')
const fg = require('fast-glob')
const nested = (depth, left = '{', right = '}') => left.repeat(depth) + 'a,b' + right.repeat(depth)
const controlledError = (error) => error instanceof SyntaxError && /braces:/.test(error.message)

for (const method of ['parse', 'compile', 'expand', 'stringify']) {
  test(`${method}: se admiten 100 niveles y se rechaza el exceso sin agotar la pila`, () => {
    assert.doesNotThrow(() => braces[method](nested(100)))
    for (const depth of [101, 3500, 4998]) assert.throws(() => braces[method](nested(depth)), controlledError)
    assert.doesNotThrow(() => braces[method](nested(100, '(', ')')))
    assert.throws(() => braces[method](nested(101, '(', ')')), controlledError)
  })
}

for (const method of ['compile', 'expand', 'stringify']) {
  test(`${method}: se protegen también los árboles suministrados directamente`, () => {
    let tree = { type: 'text', value: 'a' }
    for (let i = 0; i < 5000; i++) tree = { type: 'brace', nodes: [tree] }
    assert.throws(() => braces[method](tree), controlledError)
    const cyclic = { type: 'root', nodes: [] }; cyclic.nodes.push(cyclic)
    assert.throws(() => braces[method](cyclic), controlledError)
    const parentCycle = { type: 'text', value: 'x' }; parentCycle.parent = parentCycle
    assert.throws(() => braces[method](parentCycle), controlledError)
  })
}

test('se conservan expansión, rangos, llaves escapadas y stringify', () => {
  assert.deepEqual(braces.expand('src/{a,b}/{1..3}.tsx'), ['src/a/1.tsx', 'src/a/2.tsx', 'src/a/3.tsx', 'src/b/1.tsx', 'src/b/2.tsx', 'src/b/3.tsx'])
  assert.deepEqual(braces.expand('src/\\{a,b\\}.tsx'), ['src/{a,b}.tsx'])
  for (const pattern of ['{{a}}', '{a,{b}}', '{{x}y}', '{a,{b,{c}}', '{}{a}']) assert.equal(braces.stringify(braces.parse(pattern), { escapeInvalid: true }), pattern)
  assert.throws(() => braces.expand('{1..100000}'), /range limit/)
})

test('los consumidores conservan patrones normales y bloquean los patrones hostiles', () => {
  assert.deepEqual(micromatch(['src/a.tsx', 'src/b.ts', 'src/c.js'], ['src/*.{ts,tsx}']), ['src/a.tsx', 'src/b.ts'])
  assert.deepEqual(fg.sync('src/lib/{utils,control-api}.ts').sort(), ['src/lib/control-api.ts', 'src/lib/utils.ts'])
  assert.throws(() => fg.sync(nested(3500)), controlledError)
  assert.throws(() => micromatch.braceExpand(nested(3500)), controlledError)
})
