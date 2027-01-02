import { readFileSync, readdirSync } from 'node:fs'
import { resolve, sep } from 'node:path'
import { parse } from 'parse5'
import { languages, references } from '../src/languages.mjs'

const root = resolve('dist')
const assembled = process.argv.includes('--assembled')
const files = new Set(readdirSync(root, { recursive: true, withFileTypes: true })
  .filter(entry => entry.isFile())
  .map(entry => resolve(entry.parentPath, entry.name).slice(root.length + 1).split(sep).join('/')))
const locales = Object.keys(languages)
const languagesIndex = JSON.parse(readFileSync('dist/pagefind/pagefind-entry.json')).languages
const pages = new Map()
const links = []
const errors = new Set()
const entries = references.map(key => 'reference/' + key + '/index.html')
const site = 'https://modulinkr.com'
const shell = ['/docs-shell/header.js', '/docs-shell/header.css']

function inspect(name) {
  const ids = new Set()
  const lang = name.split('/')[0]
  const localized = locales.includes(lang)
  const base = site + '/docs/' + name.replace(/(^|\/)index\.html$/, '$1')
  let header = 0, style = 0, script = 0
  function visit(node) {
    if (node.attrs) {
      const attr = Object.fromEntries(node.attrs.map(a => [a.name, a.value]))
      if (attr.id) ids.add(attr.id)
      if (node.tagName === 'a' && attr.name) ids.add(attr.name)
      if (attr.id === 'modulinkr-site-header') {
        header++
        if (localized) {
          const targets = JSON.parse(attr['data-languages'])
          for (const key of locales) {
            const expected = '/docs/' + key + name.slice(lang.length).replace(/(^|\/)index\.html$/, '$1')
            if (targets[key] !== expected) errors.add(name + ': ' + key)
            links.push([base, expected])
          }
          if (attr['data-lang'] !== lang) errors.add(name + ': data-lang')
        }
      }
      if (localized && node.tagName === 'html' && attr.lang !== languages[lang].lang) errors.add(name + ': lang')
      if (attr.rel === 'stylesheet' && attr.href === shell[1]) style++
      if (attr.type === 'module' && attr.src === shell[0]) script++
      if (node.tagName === 'img' && !name.startsWith('reference/') && !attr.alt?.trim()) errors.add(name + ': alt')
      for (const href of [attr.href, attr.src, attr.srcset]) {
        if (href && !shell.includes(href) && !href.startsWith('data:')) links.push([base, href])
      }
    }
    node.childNodes?.forEach(visit)
  }
  visit(parse(readFileSync(resolve(root, name), 'utf8')))
  if ((localized || entries.includes(name)) && (header !== 1 || style !== 1 || script !== 1)) errors.add(name + ': header')
  pages.set(name, ids)
}

for (const name of files) {
  if (name.endsWith('.html') && (assembled || !name.startsWith('reference/'))) inspect(name)
}
for (const [base, href] of links) {
  const url = new URL(href, base)
  if (url.origin !== site || !url.pathname.startsWith('/docs/')) continue
  const path = decodeURIComponent(url.pathname.slice(6))
  const file = path.endsWith('/') || !path ? path + 'index.html' : path
  if (!assembled && entries.includes(file)) continue
  if (!files.has(file) || (url.hash && pages.has(file) && !pages.get(file).has(decodeURIComponent(url.hash.slice(1))))) {
    errors.add(base.slice(site.length) + ' : ' + href)
  }
}
for (const lang of locales) {
  const pagesInLanguage = [...pages.keys()].filter(name => name.startsWith(lang + '/')).length
  if (!pagesInLanguage || languagesIndex[languages[lang].lang]?.page_count !== pagesInLanguage) errors.add('Pagefind: ' + lang)
  for (const platform of ['raspberry-pi', 'linux', 'docker-compose']) {
    const install = lang + '/help/install-' + platform + '/index.html'
    if (!pages.has(install)) errors.add(install)
  }
}
if (assembled) for (const file of entries) if (!pages.has(file)) errors.add(file)
console.log(JSON.stringify({ assembled, pages: pages.size, files: files.size, links: links.length, errors: errors.size }))
if (errors.size) {
  console.error([...errors].slice(0, 30).join('\n'))
  process.exitCode = 1
}
