import { localizedCatalog } from '../lib/locale.ts'
import es from './node-radio.es.json' with { type: 'json' }
import en from './node-radio.en.json' with { type: 'json' }
import ca from './node-radio.ca.json' with { type: 'json' }
import ca_valencia from './node-radio.ca-valencia.json' with { type: 'json' }
import eu from './node-radio.eu.json' with { type: 'json' }
import gl from './node-radio.gl.json' with { type: 'json' }
import oc_aranes from './node-radio.oc-aranes.json' with { type: 'json' }

export default localizedCatalog({ es, en, ca, 'ca-valencia': ca_valencia, eu, gl, 'oc-aranes': oc_aranes })
