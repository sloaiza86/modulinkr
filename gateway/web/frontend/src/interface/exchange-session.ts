const historyPrefix = 'modulinkr.raw.'

export function exchangeScope(deployment: string, actor: string | undefined) {
  return historyPrefix + JSON.stringify([deployment, actor])
}

export function forgetExchanges() {
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith(historyPrefix) || key === 'modulinkr-exchange-ids') sessionStorage.removeItem(key)
    }
  } catch { /* El navegador puede impedir el acceso al almacenamiento. */ }
}
