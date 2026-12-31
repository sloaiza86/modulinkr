const streamType = 'application/vnd.modulinkr.csv-stream'
const footerBytes = 25

export async function fetchHistoryCsv(query: URLSearchParams) {
  const response = await fetch('/api/datos/csv?' + query, {
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { Accept: streamType },
  })
  if (response.status === 401) {
    location.assign('/login')
    return null
  }
  const type = response.headers.get('Content-Type')?.split(';', 1)[0].trim().toLowerCase()
  if (!response.ok || response.status !== 200 || type !== streamType) {
    await response.body?.cancel()
    throw new Error('history_download_failed')
  }

  // WebKit puede dar por completa una respuesta cortada, incluso al final de una fila.
  const body = await response.blob()
  const size = body.size - footerBytes
  const expected = '\x00MLCSV1:' + size.toString(16).padStart(16, '0') + '\x00'
  if (size < 0 || await body.slice(size).text() !== expected) throw new Error('history_download_failed')
  return body.slice(0, size, 'text/csv')
}
