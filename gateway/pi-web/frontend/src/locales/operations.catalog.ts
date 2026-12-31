import { activeLocale } from '../lib/locale'
import catalog from './operations.json' with { type: 'json' }

export const operationCopy: Record<keyof typeof catalog, typeof catalog.es> = catalog
export default operationCopy[activeLocale]
