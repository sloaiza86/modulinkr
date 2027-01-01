// Web Crypto genera y exporta la clave. Solo la parte pública se serializa para OpenSSH.
function sshField(bytes: Uint8Array) {
  const field = new Uint8Array(4 + bytes.length)
  new DataView(field.buffer).setUint32(0, bytes.length)
  field.set(bytes, 4)
  return field
}

function positiveInteger(value: string) {
  const bytes = Uint8Array.from(atob(value.replaceAll('-', '+').replaceAll('_', '/')), c => c.charCodeAt(0))
  // OpenSSH utiliza enteros con signo. Un primer bit a uno requiere un cero inicial.
  return sshField(bytes[0] & 0x80 ? Uint8Array.of(0, ...bytes) : bytes)
}

export async function generateDatabaseKey() {
  const pair = await crypto.subtle.generateKey({
    name: 'RSASSA-PKCS1-v1_5', modulusLength: 3072,
    publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256',
  }, true, ['sign', 'verify'])
  const { e, n } = await crypto.subtle.exportKey('jwk', pair.publicKey)
  if (!e || !n) throw new Error('ssh_public_key_unavailable')
  const algorithm = sshField(new TextEncoder().encode('ssh-rsa'))
  const blob = String.fromCharCode(...algorithm, ...positiveInteger(e), ...positiveInteger(n))
  return {
    privateKey: pair.privateKey,
    publicKey: 'ssh-rsa ' + btoa(blob),
    filename: 'modulinkr-db-' + crypto.randomUUID().slice(0, 8) + '.pem',
  }
}

export async function saveDatabaseKey(key: Awaited<ReturnType<typeof generateDatabaseKey>>) {
  const link = document.createElement('a')
  if (!('download' in link)) throw new Error('download_unavailable')
  const bytes = new Uint8Array(await crypto.subtle.exportKey('pkcs8', key.privateKey))
  try {
    const lines = btoa(String.fromCharCode(...bytes)).match(/.{1,64}/g)
    const pem = ['-----BEGIN PRIVATE KEY-----', ...lines!, '-----END PRIVATE KEY-----', ''].join('\n')
    const url = URL.createObjectURL(new Blob([pem], { type: 'application/octet-stream' }))
    try {
      link.href = url
      link.download = key.filename
      link.click()
    } finally {
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    }
  } finally {
    bytes.fill(0)
  }
}

export function publicKeyLine(text: string) {
  // Se descarta el comentario local, que puede contener el nombre de usuario o del equipo.
  const fields = /^(ssh-(?:ed25519|rsa))[ \t]+([A-Za-z0-9+/]{32,}={0,2})(?:[ \t]+[^\r\n]*)?$/.exec(text.trim())
  return fields ? fields[1] + ' ' + fields[2] : ''
}

export const latestMeasurements = `SELECT measured_at, node_id, channel_id, value, quality
FROM measurements
ORDER BY measured_at DESC, sample_id DESC, channel_id
LIMIT 20;`
