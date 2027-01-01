import es from './admin-fields.es.json' with { type: 'json' }
import { workspaceCatalog } from '../lib/locale.ts'

const catalog = workspaceCatalog('admin-fields', es)
const maxTime = 2 ** 32 - 1
const ranges = {
  'f-freq': [150000000, 960000000], 'f-interval': [100, maxTime], 'f-acktimeout': [100, maxTime],
  'f-beacon': [10000, maxTime], 'f-hyst': [0, 255], 'f-missed': [1, 255], 'f-snwait': [200, maxTime],
  'f-gatewaywait': [1000, maxTime], 'f-relayqueue': [1, 128], 'device-pause': [0, 5000],
  'operation-address': [0, 65535], 'operation-count': [1, 125],
}
// Los límites numéricos del nodo son comunes a todos los idiomas.
for (const [key, [min, max]] of Object.entries(ranges)) {
  Object.assign(catalog.fields[key as keyof typeof ranges], { min: String(min), max: String(max), required: true })
}
export default catalog
