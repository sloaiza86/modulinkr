import { localizedCatalog } from '../lib/locale.ts'
import es from './server-status.es.json' with { type: 'json' }
import en from './server-status.en.json' with { type: 'json' }
import ca from './server-status.ca.json' with { type: 'json' }
import ca_valencia from './server-status.ca-valencia.json' with { type: 'json' }
import eu from './server-status.eu.json' with { type: 'json' }
import gl from './server-status.gl.json' with { type: 'json' }
import oc_aranes from './server-status.oc-aranes.json' with { type: 'json' }

export default localizedCatalog({ es, en, ca, 'ca-valencia': ca_valencia, eu, gl, 'oc-aranes': oc_aranes })
