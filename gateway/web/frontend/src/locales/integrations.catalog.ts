import { localizedCatalog } from '../lib/locale.ts'
import es from './integrations.es.json' with { type: 'json' }
import en from './integrations.en.json' with { type: 'json' }
import ca from './integrations.ca.json' with { type: 'json' }
import ca_valencia from './integrations.ca-valencia.json' with { type: 'json' }
import eu from './integrations.eu.json' with { type: 'json' }
import gl from './integrations.gl.json' with { type: 'json' }
import oc_aranes from './integrations.oc-aranes.json' with { type: 'json' }

export default localizedCatalog({ es, en, ca, 'ca-valencia': ca_valencia, eu, gl, 'oc-aranes': oc_aranes })
