import preview from './admin-copy.catalog.ts'
import copy from './live-copy.catalog.ts'

export const liveCopy = {
  ...preview,
  ...copy,
  node: { ...preview.node, ...copy.node },
  diagnostic: { ...preview.diagnostic, ...copy.diagnostic },
  quarantine: { ...preview.quarantine, ...copy.quarantine },
}
