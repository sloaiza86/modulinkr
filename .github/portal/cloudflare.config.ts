import { defineConfig, triggers } from 'cf/config';

export default defineConfig({
  worker: {
    name: 'modulinkr-docs',
    compatibilityDate: '2027-01-02',
    assets: {
      htmlHandling: 'auto-trailing-slash',
      notFoundHandling: '404-page',
    },
    workersDev: false,
    previewUrls: false,
    triggers: [
      triggers.fetch({ pattern: 'modulinkr.com/docs/*', zone: 'modulinkr.com' }),
    ],
    observability: {
      enabled: true,
      redactQueryString: true,
      headSamplingRate: 0.01,
      traces: { enabled: true, headSamplingRate: 0.01 },
    },
  },
});
