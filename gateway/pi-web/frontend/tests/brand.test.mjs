import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = path => readFileSync(new URL('../' + path, import.meta.url))
const html = read('index.html').toString()
const links = [...html.matchAll(/<link\b[^>]+>/g)].map(([tag]) =>
  Object.fromEntries([...tag.matchAll(/([\w-]+)="([^"]*)"/g)].map(([, key, value]) => [key, value])))
const pieces = svg => [...svg.matchAll(/<path\b[^>]* d="([^"]+)"/g)].map(([, path]) => path)
const symbol = read('src/assets/welcome/Q0.svg').toString()

test('el icono local conserva Q0 y adapta al tema las tres piezas neutras', () => {
  const icon = links.find(link => link.rel === 'icon' && link.type === 'image/svg+xml')
  assert.equal(icon.sizes, 'any')
  assert.equal(icon.href, '/src/assets/favicon.svg?no-inline')
  const svg = read('src/assets/favicon.svg').toString()
  assert.equal(pieces(svg).length, 4)
  assert.deepEqual(pieces(svg), pieces(symbol))
  assert.doesNotMatch(svg, /<rect\b/)
  assert.match(svg, /@media \(prefers-color-scheme: dark\).*path\[fill="#0A171D"\].*fill:#FAF9F5/)
  assert.equal(svg.match(/<path fill="#0A171D"/g)?.length, 3)
  assert.equal(svg.match(/<path fill="#FBBD01"/g)?.length, 1)
})

test('la pestaña dispone de PNG locales para ambos temas y el acceso de inicio usa 180 px', () => {
  const icons = links.filter(link => link.rel === 'icon' && link.type === 'image/png')
  assert.equal(icons.length, 2)
  const touch = links.find(link => link.rel === 'apple-touch-icon')
  assert.equal(icons[1].media, '(prefers-color-scheme: dark)')
  assert.equal(icons[0].media, undefined)
  assert.notEqual(icons[0].href, icons[1].href)
  assert.equal(links.filter(link => link.rel === 'icon').at(-1).type, 'image/svg+xml')
  for (const link of [...icons, touch]) {
    const size = link === touch ? 180 : 32
    assert.equal(link.sizes, size + 'x' + size)
    assert.match(link.href, /^\/src\/assets\/[\w-]+\.png\?no-inline$/)
    const png = read(link.href.split('?')[0].slice(1))
    assert.equal(png.toString('ascii', 1, 4), 'PNG')
    assert.equal(png.readUInt32BE(16), size)
    assert.equal(png.readUInt32BE(20), size)
  }
})
