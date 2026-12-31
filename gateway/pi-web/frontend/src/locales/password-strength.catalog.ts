import { localizedCatalog } from '../lib/locale.ts'
import es from './password-strength.es.json' with { type: 'json' }
import en from './password-strength.en.json' with { type: 'json' }
import ca from './password-strength.ca.json' with { type: 'json' }
import ca_valencia from './password-strength.ca-valencia.json' with { type: 'json' }
import eu from './password-strength.eu.json' with { type: 'json' }
import gl from './password-strength.gl.json' with { type: 'json' }
import oc_aranes from './password-strength.oc-aranes.json' with { type: 'json' }

export default localizedCatalog({ es, en, ca, 'ca-valencia': ca_valencia, eu, gl, 'oc-aranes': oc_aranes })
