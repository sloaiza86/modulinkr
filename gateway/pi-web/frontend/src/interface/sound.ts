const key = 'modulinkr-muted'

export function soundEnabled() {
  try { return localStorage.getItem(key) !== '1' }
  catch { return true }
}

export function storeSound(enabled: boolean) {
  try { localStorage.setItem(key, enabled ? '0' : '1') }
  catch { /* Se mantiene la preferencia durante la sesión. */ }
}
