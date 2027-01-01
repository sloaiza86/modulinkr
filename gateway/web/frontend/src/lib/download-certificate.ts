const certificateNames = {
  '/api/setup/gateway-authority': 'modulinkr-gateway-ca.pem',
  '/cert': 'modulinkr-gateway.pem',
} as const

export async function downloadCertificate(endpoint: keyof typeof certificateNames) {
  const response = await fetch(endpoint, { credentials: 'same-origin', cache: 'no-store', redirect: 'error' })
  if (!response.ok || response.headers.get('content-type')?.split(';')[0] !== 'application/x-pem-file') {
    throw new Error('viewer_certificate_download_failed')
  }
  const certificate = await response.blob()
  if (!certificate.size) throw new Error('viewer_certificate_download_failed')
  const url = URL.createObjectURL(certificate)
  const link = document.createElement('a')
  link.href = url
  link.download = certificateNames[endpoint]
  document.body.append(link)
  try {
    link.click()
  } finally {
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 30_000)
  }
}
