// El lector admite el subconjunto de Markdown de los manuales revisados.
// Los comentarios de imagen son referencias locales. Nunca se interpreta HTML.
export type Book = 'setup' | 'manual'
export type Media = { kind: 'figure' | 'screen'; id: string; caption: string }
type Step = { text: string; children: string[]; after: string }
type List = { kind: 'ordered' | 'unordered'; start: number; steps: Step[] }
type Block = { kind: 'paragraph'; text: string } | { kind: 'command'; text: string } | List | Media
export type Topic = {
  id: string
  chapter: number
  title: string
  parent?: string
  blocks: Block[]
  text: string
}

export const inlineParts = /(\[[^\]\n]+\]\([^)]+\)|\*\*[^*\n]+\*\*|`[^`\n]+`)/g
export const linkPattern = /^\[([^\]]+)\]\(([^)]+)\)$/

function readable(text: string) {
  return text.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/\*\*|`/g, '')
}

function parseBlocks(body: string): Block[] {
  const blocks: Block[] = []
  const lines = body.trim().split('\n')
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (!line.trim()) continue
    const media = /^<!-- (screen|figure):([\w-]+) \| (.+) -->$/.exec(line)
    if (media) {
      blocks.push({ kind: media[1] as Media['kind'], id: media[2], caption: media[3] })
      continue
    }
    if (line.startsWith('```')) {
      const end = lines.indexOf('```', i + 1)
      if (end < 0) throw new Error('incomplete_help_command')
      blocks.push({ kind: 'command', text: lines.slice(i + 1, end).join('\n') })
      i = end
      continue
    }
    const item = /^(?:(\d+)\.|-) (.+)$/.exec(line)
    const previous = blocks.at(-1)
    if (item) {
      const kind = item[1] ? 'ordered' : 'unordered'
      const step: Step = { text: item[2], children: [], after: '' }
      if (previous?.kind === kind) previous.steps.push(step)
      else blocks.push({ kind, start: Number(item[1] ?? 1), steps: [step] })
    } else if (line.startsWith('   ') && previous?.kind === 'ordered') {
      const step = previous.steps.at(-1)!
      if (line.trim().startsWith('- ')) step.children.push(line.trim().slice(2))
      else step.after = line.trim()
    } else {
      blocks.push({ kind: 'paragraph', text: line })
    }
  }
  return blocks
}

export function readGuide(source: string): Topic[] {
  const [intro, ...chapters] = source.replaceAll('\r\n', '\n').trim().split(/^## /m)
  if (!chapters.length) throw new Error('invalid_help_chapter')
  const preface = intro.replace(/^# .+\n/, '').trim()
  return chapters.flatMap((chapter, i) => {
    const sections = chapter.split(/^### /m)
    const heading = sections[0].split('\n', 1)[0]
    const number = Number(/^(\d+)\.\s+/.exec(heading)?.[1])
    if (!number || number !== i + 1) throw new Error('invalid_help_chapter')
    return sections.map((section, j) => {
      const [title, ...lines] = section.split('\n')
      const body = (i === 0 && j === 0 ? preface + '\n\n' : '') + lines.join('\n')
      const text = readable(body.replace(/^<!-- (?:figure|screen):[\w-]+ \| (.*) -->$/gm, '$1')
        .replace(/^`{3}.*$|^\s*(?:\d+\.|-) /gm, '')).replace(/\s+/g, ' ').trim()
      return { id: number + '.' + j, chapter: number, title: j ? title : heading,
        parent: j ? heading : undefined, blocks: parseBlocks(body), text }
    })
  })
}

function fold(value: string) {
  return value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/[\u2019']/g, "'")
}

export function findTopics(topics: Topic[], query: string) {
  const phrase = fold(query.trim())
  if (!phrase) return topics.filter(item => !item.parent).map(item => ({ item, snippet: '', score: 0 }))
  const words = phrase.split(/\s+/)
  return topics.flatMap(item => {
    const title = fold(item.title).replace(/^\d+\.\s+/, '')
    const body = fold(item.text)
    if (!words.every(word => title.includes(word) || body.includes(word))) return []
    const score = title === phrase ? 0 : title.startsWith(phrase) ? 1 : title.includes(phrase) ? 2 :
      words.every(word => title.includes(word)) ? 3 : body.includes(phrase) ? 4 : 5
    const position = body.includes(phrase) ? body.indexOf(phrase) : body.indexOf(words.find(word => body.includes(word)) ?? '')
    const start = Math.max(0, position - 36)
    const snippet = (start ? '…' : '') + item.text.slice(start, start + 130) + (item.text.length > start + 130 ? '…' : '')
    return [{ item, snippet, score }]
  }).sort((a, b) => a.score - b.score)
}

// Los enlaces de capítulo solo se resuelven contra el índice del manual cargado.
export function chapterTarget(topics: Topic[], href: string) {
  const match = /^#chapter-([1-9]\d*)$/.exec(href)
  return match ? topics.find(topic => topic.id === match[1] + '.0') : undefined
}

// Se reserva el espacio del original para que la carga diferida no desplace el texto al volver.
const manualSizes: Record<string, [number, number]> = {
  '07': [2260, 1000],
  '08': [2950, 1140],
  '09': [1820, 1040],
  '10': [2400, 920],
  '11': [3120, 2730],
  '12': [2500, 1000],
  '13': [2180, 1610],
  '14': [2940, 1740],
  '15': [2260, 1300],
  '16': [3120, 1000],
  '17': [2460, 1140],
  '18': [4440, 2200],
  '19': [1710, 1560],
  '20': [2460, 2490],
  '20B': [2460, 2490],
  '21': [4320, 2250],
  '22': [2460, 2490],
  '22B': [2460, 3210],
  '23': [3635, 2830],
  '24': [1680, 1600],
}

// Cada captura tiene una vista de escritorio y otra de móvil. La altura puede variar con el idioma.
type Height = number | { default: number; [locale: string]: number }
const screenSizes: Record<string, [number, Height, Height]> = {
  'manual-alarm': [1370, 755, 915],
  'manual-backup': [1400, 865, 915],
  'manual-history': [1440, 915, 970],
  'manual-lirki': [1350, 920, 915],
  'manual-login': [1050, 760, 915],
  'manual-modbus': [1440, 1040, { default: 1590, en: 1608, eu: 1608, gl: 1609, 'oc-aranes': 1609 }],
  'manual-node-usb': [2280, 1488, 915],
  'manual-overview': [3080, { default: 2700, eu: 2748 }, { default: 2715, en: 2700 }],
  'manual-recovery': [1050, 650, 915],
  'manual-updates': [1330, 810, 1190],
  'manual-users': [1440, 825, 915],
  'setup-container': [992, 1140, { default: 1259, ca: 1278, es: 1278, 'oc-aranes': 1356 }],
  'setup-entry': [992, 582, 915],
  'setup-gateway': [992, 732, 915],
  'setup-link': [992, 925, 915],
  'setup-radio': [992, 990, { default: 1220, gl: 1278 }],
  'setup-ready': [992, 555, 915],
  'setup-recovery': [992, 850, 915],
  'setup-server': [992, 1150, { default: 1259, ca: 1278, es: 1278, 'oc-aranes': 1337 }],
  'setup-ssh': [992, 705, 932],
  'setup-two-factor': [992, 720, 915],
}

export function manualImageSize(id: string, locale: string, mobile = false) {
  const size = manualSizes[id]
  if (size) return { width: size[0], height: size[1] }
  const screen = screenSizes[id]
  if (!screen) return
  const width = mobile ? (id === 'setup-ssh' ? 430 : 412) : screen[0]
  const height = screen[mobile ? 2 : 1]
  return { width, height: typeof height === 'number' ? height : height[locale] ?? height.default }
}

export function mediaPath(media: Media, locale: string, mobile: boolean) {
  if (media.kind === 'screen') return 'screens/' + locale + '/' + media.id + (mobile ? '-mobile.png' : '.png')
  return media.id === '07' ? 'figures/setup/07.' + locale + '.svg' : 'figures/manual/' + media.id + '.svg'
}

export function readingGroups(blocks: Block[]) {
  const groups: { body: Block[]; media: Media[]; after: Block[] }[] = []
  for (const block of blocks) {
    const illustration = block.kind === 'screen' || block.kind === 'figure'
    let group = groups.at(-1)
    if (!group || (!illustration && group.media.length)) {
      group = { body: [], media: [], after: [] }
      groups.push(group)
    }
    if (illustration) group.media.push(block)
    else group.body.push(block)
  }
  // El texto que sigue a la última imagen aprovecha el espacio bajo el paso en escritorio.
  if (groups.length > 1 && !groups.at(-1)!.media.length) {
    const tail = groups.pop()!
    groups.at(-1)!.after = tail.body
  }
  return groups
}
