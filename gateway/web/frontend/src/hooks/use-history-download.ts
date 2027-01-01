import { useId, useState, useSyncExternalStore } from 'react'
import { fetchHistoryCsv } from '../lib/history-csv.ts'

// El histórico y las respuestas de Lirki pueden estar abiertos al mismo tiempo.
let owner: string | null = null
const listeners = new Set<() => void>()
function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
function setOwner(id: string | null) {
  owner = id
  listeners.forEach(listener => listener())
}
const currentOwner = () => owner

export function useHistoryDownload(query: URLSearchParams | null) {
  const id = useId()
  const active = useSyncExternalStore(subscribe, currentOwner, currentOwner)
  const [exportFailed, setExportFailed] = useState(false)

  async function download() {
    if (!query || owner !== null) return
    setOwner(id)
    setExportFailed(false)
    try {
      const csv = await fetchHistoryCsv(query)
      if (!csv) return
      const url = URL.createObjectURL(csv)
      try {
        const link = document.createElement('a')
        link.download = 'modulinkr.csv'
        link.href = url
        link.click()
      } finally {
        setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch {
      setExportFailed(true)
    } finally {
      setOwner(null)
    }
  }

  return { download, exportFailed, exporting: active !== null, busy: active === id }
}
