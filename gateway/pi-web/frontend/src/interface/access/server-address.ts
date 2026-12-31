export type ServerAddress = {
  host: string
  ssh: string | null
}

type Destination = { host: string; address: string }

export function serverAddress(saved?: Destination | null): ServerAddress {
  const host = saved?.host || saved?.address || ''
  const ssh = saved?.address && saved.address !== host ? saved.address : null
  return { host, ssh }
}

export function serverDestination(value: ServerAddress): Destination {
  return { host: value.host.trim(), address: (value.ssh ?? value.host).trim() }
}

export function destinationRows(labels: { serverHost: string; sshAddress: string }, target: Destination | null) {
  if (!target) return []
  const rows = [[labels.serverHost, target.host]]
  if (target.host !== target.address) rows.push([labels.sshAddress, target.address])
  return rows
}
