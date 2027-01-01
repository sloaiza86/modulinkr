import { localizedCatalog } from '../lib/locale.ts'
import es from './modbus-picker.es.json' with { type: 'json' }
import en from './modbus-picker.en.json' with { type: 'json' }
import ca from './modbus-picker.ca.json' with { type: 'json' }
import caValencia from './modbus-picker.ca-valencia.json' with { type: 'json' }
import eu from './modbus-picker.eu.json' with { type: 'json' }
import gl from './modbus-picker.gl.json' with { type: 'json' }
import ocAranes from './modbus-picker.oc-aranes.json' with { type: 'json' }

export default localizedCatalog({ es, en, ca, 'ca-valencia': caValencia, eu, gl, 'oc-aranes': ocAranes })
