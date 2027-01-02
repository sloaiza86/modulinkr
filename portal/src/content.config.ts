import { readFileSync } from 'node:fs'
import { defineCollection } from 'astro:content'
import { docsSchema, i18nSchema } from '@astrojs/starlight/schema'
import { i18nLoader } from '@astrojs/starlight/loaders'

const docs = defineCollection({
  schema: docsSchema(),
  loader: {
    name: 'modulinkr-articles',
    async load({ store, parseData }) {
      store.clear()
      for (const { id, data: frontmatter, rendered } of JSON.parse(readFileSync('.astro/portal.json', 'utf8'))) {
        const data = await parseData({ id, data: frontmatter })
        store.set({ id, data, rendered })
      }
    },
  },
})

export const collections = { docs, i18n: defineCollection({ loader: i18nLoader(), schema: i18nSchema() }) }
