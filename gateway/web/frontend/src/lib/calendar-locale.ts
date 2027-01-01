import { ca, enGB, es, eu, gl, oc } from 'date-fns/locale'
import { localizedCatalog } from './locale.ts'

export const calendarLocale = localizedCatalog({ es, en: enGB, ca, 'ca-valencia': ca, eu, gl, 'oc-aranes': oc })
