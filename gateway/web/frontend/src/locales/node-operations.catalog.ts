import { localizedCatalog } from '../lib/locale.ts'
import es from './node-operations.es.json' with { type: 'json' }
import en from './node-operations.en.json' with { type: 'json' }
import ca from './node-operations.ca.json' with { type: 'json' }
import ca_valencia from './node-operations.ca-valencia.json' with { type: 'json' }
import eu from './node-operations.eu.json' with { type: 'json' }
import gl from './node-operations.gl.json' with { type: 'json' }
import oc_aranes from './node-operations.oc-aranes.json' with { type: 'json' }

export default localizedCatalog({ es, en, ca, 'ca-valencia': ca_valencia, eu, gl, 'oc-aranes': oc_aranes })
