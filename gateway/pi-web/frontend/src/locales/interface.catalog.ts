import { localizedCatalog } from '@/lib/locale'
import es from './interface.es.json' with { type: 'json' }
import en from './interface.en.json' with { type: 'json' }
import ca from './interface.ca.json' with { type: 'json' }
import cavalencia from './interface.ca-valencia.json' with { type: 'json' }
import gl from './interface.gl.json' with { type: 'json' }
import eu from './interface.eu.json' with { type: 'json' }
import ocaranes from './interface.oc-aranes.json' with { type: 'json' }

export default localizedCatalog({ es, en, ca, 'ca-valencia': cavalencia, gl, eu, 'oc-aranes': ocaranes })
