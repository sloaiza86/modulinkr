import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { gzipSync } from 'node:zlib'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { LoadingSymbol } from './src/components/ui/loading-symbol.ts'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { defineConfig, type Plugin } from 'vite'

const workspaceLanguages = ['es', 'en', 'ca', 'ca-valencia', 'eu', 'gl', 'oc-aranes']

// El instalador conserva recursos de compilaciones anteriores. Lirki necesita el manual de esta compilación.
const indexHelpManuals: Plugin = {
  name: 'index-help-manuals',
  apply: 'build',
  generateBundle(_options, bundle) {
    const manuals: Record<string, string> = {}
    for (const asset of Object.values(bundle)) {
      if (asset.type !== 'asset' || !asset.fileName.endsWith('.md')) continue
      for (const original of asset.originalFileNames) {
        const locale = /(?:^|\/)docs\/help\/manual\/([\w-]+)\.md$/.exec(original)?.[1]
        if (locale) manuals[locale] = asset.fileName.slice('assets/'.length)
      }
    }
    for (const locale of workspaceLanguages) {
      if (!manuals[locale]) this.error('Missing help manual for ' + locale)
    }
    this.emitFile({ type: 'asset', fileName: 'assets/help-manuals.json', source: JSON.stringify(manuals) })
  },
}

const compressGuiAssets: Plugin = {
  name: 'compress-gui-assets',
  apply: 'build',
  generateBundle: {
    order: 'post',
    handler(_options, bundle) {
      for (const file of Object.values(bundle)) {
        if (!/^assets\/.+\.(?:js|css)$/.test(file.fileName)) continue
        const source = file.type === 'chunk' ? file.code : file.source
        const compressed = gzipSync(source, { level: 9 })
        if (compressed.length < Buffer.byteLength(source)) {
          this.emitFile({ type: 'asset', fileName: file.fileName + '.gz', source: compressed })
        }
      }
    },
  },
}

const includeAssetLicenses: Plugin = {
  name: 'include-asset-licenses',
  apply: 'build',
  generateBundle() {
    const notices = [
      '@zxcvbn-ts/language-common/NOTICE.md',
      '@zxcvbn-ts/language-common/THIRD_PARTY_LICENSES.md',
      'fastest-levenshtein/LICENSE.md',
    ].map(file => file + '\n\n' + readFileSync(new URL(`./node_modules/${file}`, import.meta.url), 'utf8'))
    this.emitFile({ type: 'asset', fileName: 'assets/zxcvbn-NOTICE.txt', source: notices.join('\n\n') })
    for (const family of ['geist', 'inter', 'ibm-plex-sans', 'atkinson-hyperlegible-next', 'manrope', 'dm-sans', 'instrument-sans']) {
      const license = new URL(`./node_modules/@fontsource-variable/${family}/LICENSE`, import.meta.url)
      this.emitFile({ type: 'asset', fileName: `assets/${family}-OFL.txt`, source: readFileSync(license, 'utf8') })
    }
  },
}

export default defineConfig({
  plugins: [react(), tailwindcss(), compressGuiAssets, includeAssetLicenses, indexHelpManuals, { name: 'startup-loading', transformIndexHtml(html) {
    const texts = workspaceLanguages.map(lang => {
      const file = lang === 'es' ? 'es.json' : 'workspace/' + lang + '.json'
      const locale = JSON.parse(readFileSync(fileURLToPath(new URL('./src/locales/' + file, import.meta.url)), 'utf8'))
      return createElement('span', { key: lang, lang }, (lang === 'es' ? locale : locale.messages).common.loading)
    })
    const markup = renderToStaticMarkup(createElement('div', { role: 'status', className: 'workspace-loading' },
      createElement(LoadingSymbol),
      createElement('p', { className: 'startup-label' }, texts)))
    return html.replace('<div id="root"></div>', '<div id="root">' + markup + '</div>')
  } }, { name: 'component-licenses', generateBundle() { this.emitFile({ type: 'asset', fileName: 'assets/maplibre-LICENSE.txt', source: readFileSync(fileURLToPath(new URL('./node_modules/maplibre-gl/LICENSE.txt', import.meta.url)), 'utf8') }); this.emitFile({ type: 'asset', fileName: 'assets/reui-LICENSE.txt', source: readFileSync(fileURLToPath(new URL('./src/components/reui/LICENSE.txt', import.meta.url)), 'utf8') }); this.emitFile({ type: 'asset', fileName: 'assets/vibra-NOTICE.txt', source: readFileSync(fileURLToPath(new URL('./src/components/vibra/NOTICE.txt', import.meta.url)), 'utf8') }); this.emitFile({ type: 'asset', fileName: 'assets/dashboardblocks-LICENSE.txt', source: readFileSync(fileURLToPath(new URL('./src/components/dashboardblocks/LICENSE.txt', import.meta.url)), 'utf8') }); this.emitFile({ type: 'asset', fileName: 'assets/cnippet-LICENSE.txt', source: readFileSync(fileURLToPath(new URL('./src/components/identity/cnippet-LICENSE.txt', import.meta.url)), 'utf8') }); this.emitFile({ type: 'asset', fileName: 'assets/identity-NOTICE.txt', source: readFileSync(fileURLToPath(new URL('./src/components/identity/NOTICE.txt', import.meta.url)), 'utf8') }) } }],
  build: {
    rollupOptions: {
      input: { app: fileURLToPath(new URL('./index.html', import.meta.url)) },
      output: {
        assetFileNames: asset => asset.names.includes('maplibre-gl.mjs')
          ? 'assets/maplibre-gl-[hash].js'
          : 'assets/[name]-[hash][extname]',
      },
    },
  },
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
})
