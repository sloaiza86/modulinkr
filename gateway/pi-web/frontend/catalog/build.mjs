import { readFile, writeFile } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import { inventory } from '../scripts/gui-review.mjs'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// El catálogo se abre sin servidor y se genera fuera de la distribución del Gateway.
const here = dirname(fileURLToPath(import.meta.url))
const output = resolve(process.argv[2] ?? '')
if (!output.endsWith('.html')) throw new Error('Expected an HTML output path')
const source = resolve(here, '..')
const text = path => readFile(join(source, path), 'utf8')
const { title, rules, views } = JSON.parse(await text('catalog/es.json'))
const licenses = await Promise.all(['node_modules/@fontsource-variable/geist/LICENSE', 'src/components/vibra/NOTICE.txt'].map(text))
const evidence = process.argv.find(arg => arg.startsWith('--review='))?.slice(9)
const review = evidence ? JSON.parse(await readFile(resolve(evidence),'utf8')) : {}
const { controls, catalogs } = inventory()
const samples = JSON.parse(await text('catalog/samples.es.json'))
const instances = controls.map(({ id, file, line, name, size, variant, fingerprint }) => {
  const sample = samples[id]
  if (!sample?.labels?.length || (sample.binding && !fingerprint.startsWith(sample.binding))) {
    throw new Error('Review the catalog sample for ' + id)
  }
  const item = review.instances?.[id]
  const action = ['Button','AlertDialogAction','AlertDialogCancel','SidebarMenuButton','ToggleGroup'].includes(name)
  const { usage, pending, failure, target } = item?.fingerprint === fingerprint ? item : {}
  return { usage, pending, failure, target, id, sample, label: sample.labels[0], file, line, name, size: action ? size : undefined,
    variant: action || ['Badge','Alert'].includes(name) ? variant : undefined }
})
const messages = Object.fromEntries(Object.entries(catalogs).map(([locale,catalog]) =>
  [locale,Object.entries(catalog).map(([id,text]) => {
    const item = review.messages?.[locale]?.[id]
    const kind = item?.text === text && ['data','sample','optional'].includes(item.decision) ? item.decision : 'copy'
    return { id, text, kind }
  })]))
process.chdir(source)
const images = process.argv.find(arg => arg.startsWith('--images='))?.slice(9) ?? 'controls'
async function render(entry) {
  const result = await build({
    configFile: false, publicDir: false, root: source,
    plugins: [react(), tailwindcss()],
    resolve: { alias: { '@': join(source, 'src') } },
    define: {
      '__GUI_IMAGES__': JSON.stringify(images),
      'process.env.NODE_ENV': JSON.stringify('production'),
      '__GUI_REVIEW__': JSON.stringify({ instances, messages }),
      'import.meta.env.CATALOG_REPORT': JSON.stringify(process.argv.includes('--report')),
    },
    build: {
      write: false,
      lib: { entry: join(here, entry), name: 'ModuLinkrCatalog', formats: ['iife'] },
    },
  })
  const files = (Array.isArray(result) ? result : [result]).flatMap(result => result.output)
  const scripts = files.filter(asset => asset.type === 'chunk')
  const styles = files.filter(asset => asset.fileName.endsWith('.css'))
  if (scripts.length !== 1 || !styles.length) throw new Error('Expected one script and inline styles')
  const css = styles.map(asset => asset.source).join('\n')
  const script = scripts[0].code.replace(/<\/script/gi, '<\\/script')
  return (pageTitle) => '<!doctype html><html lang="es"><head><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1"><title>' + pageTitle + '</title>' +
    '<style>' + css + '</style></head><body><div id="root"></div><script>' + script +
    '</script><!--\n' + licenses.join('\n').replaceAll('--', '- -') + '\n--></body></html>'
}
const catalog = await render('main.tsx')
await writeFile(output, catalog(title))
if (process.argv.includes('--report')) {
  const reference = await render('reference.tsx')
  await writeFile(join(dirname(output), 'rules.html'), reference(rules))
  await writeFile(join(dirname(output), 'views.html'), reference(views))
}
