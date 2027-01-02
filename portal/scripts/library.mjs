import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync, realpathSync } from 'node:fs'
import { dirname, relative, resolve, sep } from 'node:path'
import { createMarkdownProcessor } from '@astrojs/markdown-remark'
import { languages, sections, references, referenceLabels } from '../src/languages.mjs'

const identifier = /^[a-z0-9]+(?:-[a-z0-9]+)*$/
const locales = Object.entries(languages)
const translate = fn => Object.fromEntries(locales.map(([key, { lang }]) => [lang, fn(key, lang)]))
const label = translations => ({ label: translations.es, translations })

function source(root, name) {
  const path = resolve(root, name)
  if (!path.startsWith(root + sep) || realpathSync(path) !== path) throw Error('Invalid source: ' + name)
  return path
}

function readNavigation(root) {
  const file = resolve(root, 'docs/navigation.json')
  if (!existsSync(file)) {
    return JSON.parse(execFileSync('python3', ['-B', 'scripts/edition.py'], { maxBuffer: 16 * 1024 ** 2 }))
  }
  const navigation = JSON.parse(readFileSync(file, 'utf8'))
  for (const section of ['help', 'technical']) {
    const ids = new Set()
    for (const group of navigation[section]) {
      if (!group.id || !identifier.test(group.id) || !group.articles.length) throw Error('Invalid group: ' + group.id)
      for (const article of group.articles) {
        if (!article.id || !identifier.test(article.id) || ids.has(article.id)) throw Error('Invalid article: ' + article.id)
        ids.add(article.id)
        article.translations = translate((_, lang) => {
          const name = article.sources?.[lang] ?? article.source?.replace('{locale}', lang)
          if (!name) throw Error('Missing translation: ' + article.id + '/' + lang)
          const path = source(root, name)
          if (!path.endsWith('.md')) throw Error('Invalid Markdown path: ' + path)
          const match = /^# +(.+)\r?\n([\s\S]*)$/.exec(readFileSync(path, 'utf8').trim())
          if (!match || !match[2].trim()) throw Error('Missing title or content: ' + path)
          return { path, title: match[1].trim(), body: match[2] }
        })
      }
    }
  }
  return navigation
}

// Se resuelven enlaces sobre los originales y no sobre las rutas públicas.
function resolveLinks(tree, rewrite) {
  for (const [i, node] of (tree.children ?? []).entries()) {
    if (node.url) node.url = rewrite(node.url, node.type)
    if (node.type === 'image' && node.url.endsWith('.svg') && tree.type !== 'link') {
      tree.children[i] = { type: 'link', url: node.url, children: [node] }
    }
    if (node.children) resolveLinks(node, rewrite)
  }
}

function headings() {
  return tree => {
    let anchor
    for (const node of tree.children) {
      if (node.type === 'text' && !node.value.trim()) continue
      if (anchor) {
        if (!['h2', 'h3'].includes(node.tagName)) throw Error('Missing heading after anchor: ' + anchor)
        node.properties.id = anchor
        anchor = undefined
      }
      if (node.type === 'raw' && node.value.startsWith('<!-- anchor:')) {
        anchor = /^<!-- anchor:([a-z0-9-]+) -->$/.exec(node.value)?.[1]
        if (!anchor || !identifier.test(anchor)) throw Error('Invalid anchor: ' + node.value)
      }
    }
    if (anchor) throw Error('Unused anchor: ' + anchor)
  }
}

export async function buildLibrary(root) {
  const navigation = readNavigation(root)
  const media = new Map()
  function asset(name) {
    if (!/\.(?:png|webp|svg|jpe?g|avif|gif)$/i.test(name)) throw Error('Invalid media: ' + name)
    media.set(name, source(root, name))
    return '/docs/media/' + name.split('/').map(encodeURIComponent).join('/')
  }
  for (const name of navigation.media ?? []) asset('docs/help/' + name)
  const sidebar = [{ slug: 'index' }]
  const routes = new Map()
  const articles = []
  const homes = Object.fromEntries(locales.map(([key]) => [key, []]))
  for (const [section, index] of [['help', 1], ['technical', 2]]) {
    if (!navigation[section].length) continue
    const items = []
    sidebar.push({ ...label(translate(key => sections[key][index])), items })
    for (const group of navigation[section]) {
      const slugs = []
      items.push({ ...label(group.labels), collapsed: true, items: slugs })
      for (const [key, { lang }] of locales) {
        if (!group.labels[lang]?.trim()) throw Error('Missing group label: ' + lang)
        const home = homes[key]
        if (group === navigation[section][0]) home.push('<!-- anchor:' + section + ' -->\n## ' + sections[key][index])
        home.push('<!-- anchor:' + section + '-' + group.id + ' -->\n### ' + group.labels[lang])
        const links = []
        for (const { id, translations } of group.articles) {
          const slug = section + '/' + id
          if (key === 'es') slugs.push({ slug })
          const article = translations[lang]
          const route = key + '/' + slug
          if (article.path) {
            if (routes.has(article.path)) throw Error('Duplicate source: ' + article.path)
            routes.set(article.path, route)
          }
          articles.push({ ...article, id: route, slug })
          links.push('- [' + article.title + '](/docs/' + route + '/)')
        }
        home.push(links.join('\n'))
      }
    }
  }
  for (const [key] of locales) {
    homes[key].push('<!-- anchor:reference -->\n## ' + sections[key][3], references.map((name, i) =>
      '- [' + referenceLabels[i] + '](/docs/reference/' + name + '/?lang=' + key + ')').join('\n'))
    articles.push({ id: key, title: sections[key][0], body: homes[key].join('\n\n') })
  }
  const markdown = await createMarkdownProcessor({
    smartypants: false, syntaxHighlight: false,
    remarkPlugins: [() => (tree, file) => {
      const { path } = file.data.astro.frontmatter
      if (!path) return
      resolveLinks(tree, (href, type) => {
        if (href.startsWith('#') || href.startsWith('/docs/') || /^(https?:|mailto:)/.test(href)) return href
        const [name, fragment] = href.split('#')
        const target = resolve(dirname(path), decodeURIComponent(name))
        const article = routes.get(target)
        if (article) return '/docs/' + article + '/' + (fragment ? '#' + fragment : '')
        if (type !== 'image' && !/\.(png|svg|webp|jpe?g|avif|gif)$/i.test(name)) {
          throw Error('Unknown link in ' + path + ': ' + href)
        }
        return asset(relative(root, target))
      })
    }],
    rehypePlugins: [headings],
  })
  const pages = []
  const anchors = new Map()
  for (const { id, title, path, body, slug, prev, next } of articles) {
    const { code, metadata } = await markdown.render(body, { frontmatter: { path } })
    const ids = metadata.headings.map(h => h.slug)
    if (new Set(ids).size !== ids.length) throw Error('Duplicate heading in ' + id)
    if (path) {
      const stable = [...body.matchAll(/^<!-- anchor:([a-z0-9-]+) -->$/gm)].map(m => m[1]).sort()
      if (stable.some(anchor => !ids.includes(anchor)) || (anchors.has(slug) && anchors.get(slug) !== stable.join())) {
        throw Error('Inconsistent anchors: ' + id)
      }
      anchors.set(slug, stable.join())
    }
    const data = { title, prev, next }
    pages.push({ id, data, rendered: { html: code, metadata: { headings: metadata.headings } } })
  }
  return { sidebar, media, pages }
}
