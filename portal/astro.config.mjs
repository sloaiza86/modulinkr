import { defineConfig } from 'astro/config'
import starlight from '@astrojs/starlight'
import { copyFileSync, mkdirSync, writeFileSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { buildLibrary } from './scripts/library.mjs'
import { languages } from './src/languages.mjs'

const { pages, sidebar, media } = await buildLibrary(resolve('..'))
mkdirSync('.astro', { recursive: true })
writeFileSync('.astro/portal.json', JSON.stringify(pages))

export default defineConfig({
  site: 'https://modulinkr.com',
  base: '/docs/',
  trailingSlash: 'always',
  devToolbar: { enabled: false },
  integrations: [
    starlight({
      title: 'ModuLinkr',
      credits: false,
      defaultLocale: 'es',
      locales: languages,
      sidebar,
      routeMiddleware: './src/references.mjs',
      customCss: ['./src/portal.css'],
      components: {
        Header: './src/components/Header.astro',
        MobileMenuToggle: './src/components/MobileMenuToggle.astro',
        MobileMenuFooter: './src/components/Preferences.astro',
      },
      head: [{ tag: 'link', attrs: { rel: 'stylesheet', href: '/docs-shell/header.css' } }],
    }),
    {
      name: 'modulinkr-media',
      hooks: {
        'astro:build:done': ({ dir }) => {
          copyFileSync('../gateway/web/frontend/src/assets/favicon.svg', new URL('favicon.svg', dir))
          for (const [name, path] of media) {
            const target = resolve(fileURLToPath(dir), 'media', name)
            mkdirSync(dirname(target), { recursive: true })
            copyFileSync(path, target)
          }
        },
      },
    },
  ],
})
