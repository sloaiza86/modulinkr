import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { buildLibrary } from '../scripts/library.mjs'
import { languages } from '../src/languages.mjs'

function example(t) {
  const root = mkdtempSync(join(realpathSync(tmpdir()), 'portal-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  function write(name, text) {
    const file = join(root, name)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, text)
  }
  const labels = {}, sources = {}
  for (const { lang } of Object.values(languages)) {
    labels[lang] = 'Planta Norte ' + lang
    sources[lang] = 'shared/protocol/frame.' + lang + '.md'
    write(sources[lang], '# Planta Norte\n\n<!-- anchor:example -->\n## ' + lang + '\n\n[Gateway](../../docs/help/install/' + lang + '.md#check-device)')
    write('docs/help/install/' + lang + '.md', '# Gateway ' + lang + '\n\n<!-- anchor:check-device -->\n## Planta Norte\n\n' +
      '[LoRa](../../../' + sources[lang] + '#example)\n\n![Gateway](diagram.svg)\n\n```text\n# ModuLinkr\n```')
  }
  write('docs/help/install/diagram.svg', '<svg xmlns="http://www.w3.org/2000/svg"><title>Gateway</title></svg>')
  const navigation = {
    help: [{ id: 'installation', labels, articles: [{ id: 'install-linux', source: 'docs/help/install/{locale}.md' }] }],
    technical: [{ id: 'protocols', labels, articles: [{ id: 'frame-format', sources }] }],
  }
  const build = () => {
    write('docs/navigation.json', JSON.stringify(navigation))
    return buildLibrary(root)
  }
  return { write, navigation, build }
}

test('la página, su índice y los enlaces cruzados mantienen los siete idiomas y los apartados comunes', async t => {
  const { build } = example(t)
  const { pages, media } = await build()
  assert.equal(pages.length, 21)
  assert.equal(media.size, 1)
  for (const [key, { lang }] of Object.entries(languages)) {
    const help = pages.find(p => p.id === key + '/help/install-linux')
    assert.equal(help.data.title, 'Gateway ' + lang)
    assert.deepEqual(help.rendered.metadata.headings.map(h => h.slug), ['check-device'])
    assert.ok(help.rendered.html.includes('/docs/' + key + '/technical/frame-format/#example'))
    assert.ok(help.rendered.html.includes('<a href="/docs/media/docs/help/install/diagram.svg"><img'))
    assert.ok(help.rendered.html.includes('# ModuLinkr'))
    const tech = pages.find(p => p.id === key + '/technical/frame-format')
    assert.ok(tech.rendered.html.includes('/docs/' + key + '/help/install-linux/#check-device'))
    assert.ok(pages.find(p => p.id === key).rendered.html.includes('/docs/reference/http/?lang=' + key))
  }
})

test('una traducción ausente no se sustituye por una página en otro idioma', async t => {
  const { navigation, build } = example(t)
  delete navigation.technical[0].articles[0].sources['oc-aranes']
  await assert.rejects(build(), /Missing translation/)
})

test('se rechazan claves duplicadas y fuentes fuera del repositorio', async t => {
  const { navigation, build } = example(t)
  const articles = navigation.help[0].articles
  articles.push(articles[0])
  await assert.rejects(build(), /Invalid article/)
  articles.pop()
  articles[0].source = '../{locale}.md'
  await assert.rejects(build(), /Invalid source/)
})

test('una traducción con un apartado distinto o un enlace sin destino impide generar la edición', async t => {
  const { write, build } = example(t)
  write('docs/help/install/gl.md', '# Gateway\n\n<!-- anchor:other -->\n## Planta Norte')
  await assert.rejects(build(), /Inconsistent anchors/)
  write('docs/help/install/gl.md', '# Gateway\n\n[LoRa](missing.md)')
  const log = t.mock.method(console, 'error', () => {})
  await assert.rejects(build(), /Unknown link/)
  assert.match(String(log.mock.calls[0].arguments[0]), /Unknown link/)
})
