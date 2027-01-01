import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import test from 'node:test'
import { chapterTarget, findTopics, localGuide, manualImageSize, mediaPath, readGuide, readingGroups } from '../src/help/model.ts'
import { manualTopic, setupChapter, setupTopic, workspaceTab } from '../src/lib/help-destinations.ts'
import { languages } from '../src/lib/locale.ts'

const help = new URL('../../../../docs/help/', import.meta.url)
const source = (book, locale) => readFileSync(new URL(book + '/' + locale + '.md', help), 'utf8')
const hrefs = text => Array.from(text.matchAll(/\]\((\/[^)]+)\)/g), match => match[1])
const routes = hrefs(source('manual', 'es'))

test('la puesta en marcha selecciona un capítulo a partir del estado del asistente', () => {
  const state = { intent: 'new', stage: 'gateway', activation: 'services', failed: false,
    hasCode: false, checked: false, mode: 'native', hasAddress: false }
  const chapter = values => setupChapter({ ...state, ...values })
  assert.equal(chapter({ intent: null }), 1)
  assert.equal(chapter({ intent: 'restore', stage: 'server' }), 2)
  assert.equal(chapter({ intent: 'restore' }), 3)
  assert.equal(chapter({ hasCode: true }), 4)
  assert.equal(chapter({ stage: 'heltec' }), 4)
  assert.equal(chapter({ stage: 'heltec', intent: 'restore' }), 4)
  assert.equal(chapter({ stage: 'server' }), 5)
  assert.equal(chapter({ stage: 'server', mode: 'existing', hasAddress: true }), 6)
  assert.equal(chapter({ stage: 'server', mode: 'container', hasAddress: true }), 7)
  assert.equal(chapter({ stage: 'server', checked: true }), 8)
  assert.equal(chapter({ stage: 'account' }), 9)
  for (const activation of ['credentials', 'recovery', 'factor']) {
    assert.equal(chapter({ stage: 'activation', activation }), 10)
  }
  assert.equal(chapter({ stage: 'activation', activation: 'complete' }), 11)
  assert.equal(chapter({ intent: null, failed: true }), 12)
})

test('Lirki distingue las integraciones y las pantallas sin tema propio', () => {
  assert.equal(manualTopic('settings', 'home', null), undefined)
  assert.equal(manualTopic('settings', 'home', 'integrations'), '12.0')
  assert.equal(manualTopic('settings', 'bacnet', null), '12.1')
  assert.equal(manualTopic('settings', 'external-mqtt', null), '12.2')
  assert.equal(manualTopic('settings', 'external-database', null), '12.3')
  assert.equal(manualTopic('settings', 'external-mcp', null), '12.4')
  assert.equal(manualTopic('settings', 'mqtt', null), '5.0')
  assert.equal(manualTopic('overview', 'external-mcp', 'integrations'), '2.0')
  assert.equal(manualTopic('unknown', 'nodes', null), undefined)
  assert.equal(manualTopic('settings', 'unknown', null), undefined)
  const query = '?screen=settings&section=diagnostic&tab=usb'
  assert.equal(workspaceTab('diagnostic', query), 'usb')
  assert.equal(workspaceTab('backups', query), null)
  assert.equal(workspaceTab('modbus', '?screen=modbus&tab=manual'), 'manual')
  assert.equal(workspaceTab('nodes', '?screen=help&section=nodes&tab=edit'), null)
})

test('las ediciones de puesta en marcha se consultan sin acciones ni números visibles', () => {
  for (const locale of languages) {
    const text = source('setup', locale)
    const guide = readGuide(text)
    assert.doesNotMatch(text, /\]\((?!#chapter-\d+\)|\.\.\/(?:manual|installation)\/[\w-]+\.md#chapter-\d+\))|<a\s/i, locale)
    const chapters = findTopics(guide, '').map(({ item }) => item)
    assert.equal(chapters.length, 12, locale)
    const sections = guide.filter(item => item.parent)
    assert.deepEqual(sections.filter(item => item.chapter === 5).map(item => item.id), ['5.1', '5.2'], locale)
    for (const [stage, id] of [['heltec', '4.8'], ['radio', '4.9']]) {
      assert.equal(setupTopic({intent: 'new', stage}), id, locale)
      assert.match(guide.find(item => item.id === id).title, /LoRa/, locale)
      assert.equal(setupTopic({intent: 'new', stage, failed: true}), '12.0')
    }
    for (const section of sections) {
      assert.equal(section.parent, chapters[section.chapter - 1].title)
      assert.ok(findTopics(guide, section.title).some(({item}) => item.id === section.id))
    }
    assert.equal(findTopics(guide, 'ssh')[0].item.chapter, 7, locale)
    assert.equal(sections.filter(item => item.chapter === 4).flatMap(item => item.blocks).filter(b => b.kind === 'command').length, 2, locale)
    for (const [index, item] of chapters.entries()) {
      assert.equal(item.chapter, index + 1)
     assert.doesNotMatch(item.title, /^\d+\./, locale)
    }
  }
  assert.throws(() => readGuide('<html></html>'), /invalid_help_chapter/)
  assert.throws(() => readGuide('# Prueba\n\n## 2. Inicio'), /invalid_help_chapter/)
})

test('el lector local evita referencias sueltas a libros o acciones inaccesibles', () => {
 for (const locale of languages) {
   for (const book of ['setup', 'manual']) {
     const topics = localGuide(source(book, locale), book)
     assert.ok(topics.every(item => !item.parent || item.blocks.length))
     assert.doesNotMatch(JSON.stringify(topics), /"\[[^\]]+\]\(\.\.\//)
     if (book === 'setup') {
       assert.doesNotMatch(JSON.stringify(topics), /"\[[^\]]+\]\(#chapter-\d+\)"/)
       assert.match(topics.find(item => item.id === '4.8').title, /LoRa/)
       assert.match(topics.find(item => item.id === '4.9').title, /LoRa/)
     }
   }
 }
})

test('la búsqueda encuentra títulos y apartados del manual sin depender del idioma de la pantalla', () => {
  const queries = { MQTT: '12.2', BACnet: '12.1', MCP: '12.4', PostgreSQL: '12.3', LED: '6.3' }
  for (const locale of languages) {
    const guide = readGuide(source('manual', locale))
    assert.equal(findTopics(guide, '  ').length, 21, locale)
    for (const [query, id] of Object.entries(queries)) {
      assert.equal(findTopics(guide, query.toLowerCase())[0].item.id, id, locale + ' ' + query)
    }
    assert.equal(findTopics(guide, 'zzzzzzz').length, 0)
    const bus = guide.find(t => t.id === '8.1')
    assert.ok(bus.blocks.some(block => block.kind === 'ordered' &&
      block.steps.some(step => step.children.length === 2)), locale)
  }
  const setup = readGuide(source('setup', 'es'))
  assert.equal(findTopics(setup, 'CODIGO configuracion')[0].item.chapter, 4)
})

test('el manual de cada idioma explica el chat, los límites del umbral y el alcance de la red en MCP', () => {
  for (const locale of languages) {
    const guide = readGuide(source('manual', locale))
    const chapter = number => JSON.stringify(guide.find(t => t.id === number))
    assert.match(chapter('1.0'), /Lirki.*Wi.Fi/u,locale)
    assert.match(chapter('10.0'), /Lirki.*CSV/u,locale)
    assert.match(chapter('11.0'), /Lirki.*6 m\/s.*SMTP/u,locale)
    assert.match(chapter('12.4'), /get_network_status.*get_lora_signal/u,locale)
  }
})

test('Lirki identifica los apartados de la consola y del asistente Modbus en los siete idiomas', () => {
  assert.equal(manualTopic('settings', 'ai', null), '8.3')
  assert.equal(manualTopic('modbus', '', null), '8.2')
  for (const locale of languages) {
    const guide = readGuide(source('manual', locale))
    const section = id => guide.find(topic => topic.id === id).text
    const catalog = name => {
      const data = locale === 'es' ? '../src/review/' + name + '.es.json' : '../src/locales/workspace/' + locale + '.json'
      const labels = JSON.parse(readFileSync(new URL(data, import.meta.url), 'utf8'))
      return locale === 'es' ? labels : labels[name]
    }
    const copy = catalog('modbus-catalog')
    const options = catalog('admin-fields').fields['operation-kind'].options
    for (const { value, label } of options) {
      if (value !== 'auto') assert.equal(copy.styles[value], label, locale + ' ' + value)
    }
    assert.match(section('8.2'), /RAW/, locale)
    for (const label of [copy.model, copy.pdf, copy.requestReview, copy.sendReview, copy.adjust, copy.updateOnly,
      copy.addFeedback, copy.review, copy.apply, copy.applyChanges, catalog('admin-copy').actions.save,
      ...Object.values(copy.styles)]) {
      assert.ok(section('8.3').includes(label), locale + ' ' + label)
    }
    assert.match(section('6.0'), /A152-EU868.*A152-US915.*A152-CN470/, locale)
    assert.match(section('7.0'), /EU868.*US915.*CN470.*AS923/, locale)
  }
})

test('las referencias del manual mantienen los mismos destinos en todos los idiomas', () => {
  const destinations = new Set(routes)
  assert.ok(destinations.has('/?screen=settings&section=external-mcp'))
  assert.ok(destinations.has('/?screen=settings&section=backups&tab=restore'))
  for (const locale of languages) {
    const manual = source('manual', locale)
    const topics = readGuide(manual)
    assert.deepEqual(hrefs(manual), routes, locale)
    for (const path of destinations) {
      assert.match(path, /^\/(?:\?screen=|recover-server$)/)
      if (path === '/recover-server') continue
      const params = new URL(path, 'https://gateway.example.test').searchParams
      const page = params.get('section')
      const screen = params.get('screen')
      const topic = manualTopic(screen, page, params.get('group'))
      if (page === 'home' && !params.get('group')) continue
      assert.ok(topics.some(t => t.id === topic), locale + ' ' + path)
    }
  }
})

test('los controles de ampliación tienen nombres accesibles en cada idioma', () => {
  for (const locale of languages) {
    const path = new URL('../src/locales/help.' + locale + '.json', import.meta.url)
    const copy = JSON.parse(readFileSync(path, 'utf8'))
    const controls = ['enlarge', 'zoomIn', 'fitWidth', 'close'].map(key => copy[key]?.trim())
    assert.ok(controls.every(Boolean), locale)
    assert.equal(new Set(controls).size, controls.length, locale)
  }
})

test('las guías de instalación enlazan directamente a los paquetes y sus firmas', () => {
  for (const locale of languages) {
    const text = source('installation', locale)
    const links = Array.from(text.matchAll(/\]\((https:\/\/github\.com\/[^)]+)\)/g), match => match[1])
    const version = readFileSync(new URL('README.md', help), 'utf8').match(/\d+\.\d+\.\d+/)[0]
   const base = 'https://github.com/sloaiza86/modulinkr/releases/download/v' + version + '/'
   for (const name of ['modulinkr-gateway_' + version + '_amd64.deb', 'modulinkr-gateway_' + version + '_arm64.deb', 'compose-amd64.tar.gz', 'compose-arm64.tar.gz', 'modulinkr-gateway.img.xz', 'imager.json', 'SHA256SUMS', 'SHA256SUMS.sig']) {
     assert.ok(links.includes(base + name), locale + ' ' + name)
   }
   assert.ok(readGuide(text).some(topic => topic.blocks.some(block => block.kind === 'table')), locale)
  }
})

test('cada imagen tiene su archivo y pie en la edición de la guía correspondiente', () => {
  for (const locale of languages) {
    for (const book of ['setup', 'manual']) {
      const topics = readGuide(source(book, locale))
      const media = topics.flatMap(t => t.blocks).filter(b => b.kind === 'screen' || b.kind === 'figure')
      assert.equal(media.filter(b => b.kind === 'screen').length, book === 'setup' ? 16 : 33)
      assert.equal(media.filter(b => b.kind === 'figure').length, book === 'setup' ? 1 : 19)
      assert.equal(new Set(media.map(b => b.id)).size, media.length)
      for (const { kind, id, caption } of media) {
        const path = kind === 'screen' ? 'screens/' + locale + '/' + id + '.png'
          : 'figures/' + book + '/' + id + (book === 'setup' ? '.' + locale : '') + '.svg'
        assert.ok(existsSync(new URL(path, help)), path)
        assert.ok(caption.trim(), path)
        if (book === 'manual' && kind === 'figure') {
          assert.doesNotMatch(caption, /^(?:Figur[ae] [0-9]+[A-Z]?|[0-9]+[A-Z]? irudia)[.] /, path)
        }
        for (const mobile of [false, true]) {
          const expected = mobile && kind === 'screen' ? path.replace('.png', '-mobile.png') : path
          assert.equal(mediaPath({ kind, id, caption }, locale, mobile), expected)
          const image = readFileSync(new URL(expected, help))
          const [width, height] = kind === 'screen' ? [image.readUInt32BE(16), image.readUInt32BE(20)]
            : ['width', 'height'].map(key => Number(new RegExp(key + '="(\\d+)"').exec(image.toString())[1]))
          assert.deepEqual(manualImageSize(id, locale, mobile), { width, height }, expected)
        }
      }
    }
  }
})

test('las referencias entre capítulos apuntan a capítulos completos de la edición abierta', () => {
  const links = text => Array.from(text.matchAll(/\]\((#.*?)\)/g), match => match[1])
  const chapters = links(source('manual', 'es'))
  assert.deepEqual(chapters.slice(0, 5), ['#chapter-6', '#chapter-7', '#chapter-8', '#chapter-6', '#chapter-9'])
  for (const locale of languages) {
    const manual = source('manual', locale)
    const topics = readGuide(manual)
    assert.deepEqual(links(manual), chapters, locale)
    const setup = readGuide(source('setup', locale))
   for (const href of links(source('setup', locale))) assert.ok(chapterTarget(setup, href))
    for (const href of chapters) {
      const target = chapterTarget(topics, href)
      assert.ok(target && !target.parent, locale + ' ' + href)
      assert.equal('#chapter-' + target.chapter, href)
    }
    for (const href of ['#chapter-0', '#chapter-1.1', '#chapter-999', '#chapter-6?x', '/?screen=help#chapter-1']) {
      assert.equal(chapterTarget(topics, href), undefined)
    }
    assert.ok(topics.every(item => !item.text.includes('#chapter-')), locale)
  }
})

test('el manual enlaza las pantallas y deja la elección del equipo en la aplicación', () => {
  for (const locale of languages) {
    const text = source('manual', locale)
    const overview = Array.from(text.matchAll(/\[([^\]]+)\]\(\/\?screen=overview\)/g), match => match[1])
    assert.ok(overview.length > 0)
    assert.equal(new Set(overview).size, 1, locale)
    assert.doesNotMatch(text, /[?&]detailNode=/)
    // BACnet/IP abre Servicio. Puntos se elige dentro de esa pantalla sin perder el borrador.
    assert.doesNotMatch(text, /section=bacnet&tab=/)
    for (const dest of ['/?screen=modbus&tab=manual', '/?screen=overview&panel=notifications',
      '/?screen=settings&section=ethernet', '/?screen=settings&section=bacnet']) {
      assert.ok(hrefs(text).includes(dest), locale + ' ' + dest)
    }
  }
  const es = source('manual', 'es')
  assert.match(es, /\*\*Ver detalle\*\*/)
  assert.doesNotMatch(es, /\[\*\*(?:Ver detalle|Guardar cambios|Añadir lectura|Enviar comando|Autorizar escrituras)\*\*\]\(/)
})

test('las figuras acompañan al texto del paso y se conserva la numeración al intercalar imágenes', () => {
  for (const locale of languages) {
    const guide = readGuide(source('manual', locale))
    for (const item of guide) {
      const groups = readingGroups(item.blocks)
      assert.deepEqual(groups.flatMap(g => [...g.body, ...g.media, ...g.after]), item.blocks, locale + ' ' + item.id)
      assert.ok(groups.every(g => g.body.length > 0), locale + ' ' + item.id)
    }
    const lastStep = (id, mediaId) => {
      const topic = guide.find(t => t.id === id)
      const group = readingGroups(topic.blocks).find(g => g.media.some(image => image.id === mediaId))
      const list = group.body.findLast(block => block.kind === 'ordered')
      return list.start + list.steps.length - 1
    }
    assert.equal(lastStep('6.1', '14'), 1)
    assert.equal(lastStep('6.1', 'manual-node-usb'), 3)
    assert.equal(lastStep('7.0', '11'), 6)
    assert.equal(lastStep('7.0', '12'), 7)
    assert.equal(lastStep('7.0', '13'), 8)
    for (const [id, count] of [['6.1', 5], ['7.0', 8], ['8.1', 6]]) {
      const steps = guide.find(t => t.id === id).blocks.filter(block => block.kind === 'ordered')
        .flatMap(block => block.steps.map((_, i) => block.start + i))
      assert.deepEqual(steps, Array.from({ length: count }, (_, i) => i + 1), locale + ' ' + id)
    }
  }
})

test('el manual distingue el par de datos, el común y las dos formas de alimentar el nodo', () => {
  for (const locale of languages) {
    const guide = readGuide(source('manual', locale))
    const entry = guide.find(t => t.id === '8.0')
    const bus = guide.find(t => t.id === '8.1')
    for (const mark of ['485B', '485A', '9-24V', 'GND']) assert.ok(entry.text.includes(mark), locale)
    const lists = bus.blocks.filter(block => block.kind === 'ordered')
    const steps = lists.flatMap(list => list.steps)
    assert.match(steps[0].text, /`GND`/, locale)
    const groups = readingGroups(bus.blocks)
    const [usb, base] = steps[2].children
    assert.match(usb, /USB-C/, locale)
    assert.match(usb, /5 V/, locale)
    for (const option of [usb, base]) {
      assert.match(option, /`GND`/, locale)
      assert.match(option, /`9-24V`/, locale)
    }
    assert.ok(steps[2].after, locale)
    const power = groups.find(group => group.media.some(image => image.id === '18'))
    assert.ok(power.body.includes(lists[1]) && lists[1].start === 3, locale)
    const probes = groups.find(group => group.media.some(image => image.id === '20'))
    assert.deepEqual(probes.media.map(image => image.id), ['20', '20B'], locale)
    const variants = probes.body.find(block => block.kind === 'unordered')
    assert.equal(variants.steps.length, 2, locale)
    assert.match(variants.steps[0].text, /`COM`/, locale)
    const network = groups.find(group => group.media.some(image => image.id === '21'))
    assert.ok(network.body.some(block => block.kind === 'paragraph' && block.text.includes('`PE`')), locale)
    const assembled = groups.find(group => group.media.some(image => image.id === '19'))
    assert.deepEqual(assembled.media.map(image => image.id), ['19', '22', '22B', '23'], locale)
    assert.equal(assembled.body.findLast(block => block.kind === 'ordered').start, 6, locale)
  }
})
