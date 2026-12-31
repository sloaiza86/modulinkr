import copy from '../locales/node-operations.catalog.ts'

type Job = Record<string, unknown>
export const channel = (route: unknown) => route === 'nbiot' ? 'NB-IoT' : route === 'lora' ? 'LoRa' : ''

export function transferTitle(read: boolean, route: unknown) {
  const name = channel(route)
  return name ? (read ? copy.reading : copy.writing).replace('{channel}', name) : copy.connecting
}

export function operationText(job: Job, read: boolean) {
  const states: Record<string, string> = {
    pending: copy.pending, transferring: read ? copy.receiving : copy.transferring, applied: copy.applied,
    received: copy.received, unconfirmed: copy.unconfirmed, rejected: copy.rejected, cancelled: copy.cancelled,
  }
  const action = job.code === 'invalid' ? copy.invalid : job.outcome === 'unconfirmed' ? (read ? copy.readMissing : copy.no_response)
    : job.outcome === 'rejected' ? (Object.hasOwn(copy, String(job.code)) ? copy[job.code as keyof typeof copy] : copy.failed) : ''
  const state = states[String(job.outcome)] ?? copy.unconfirmed
  const heading = [read ? copy.read : copy.write, channel(job.transport), state].filter(Boolean).join(' · ')
  return { heading, action, message: [heading, action].filter(Boolean).join('. ') }
}

export function configurationNotice(key: string) {
  const match = /^configuration\.(\d+)\.(read|write)\.(\d+)\.(lora|nbiot|network)\.(received|applied|rejected|unconfirmed)\.(\w+)$/.exec(key)
  if (!match) return null
  const [, origin, kind, id, transport, outcome, code] = match
  const result = operationText({ transport, outcome, code }, kind === 'read')
  return { ...result, origin, id, reference: copy.reference.replace('{id}', id), destination: 'node:' + origin + ':summary:' + kind + ':' + id }
}

export function configurationHistory(code: string, data: Job) {
  if (!/^node\.config\.(read\.)?(requested|state)$/.test(code)) return null
  const read = code.includes('.read.')
  const state = String(data.state)
  const outcome = state === 'done' ? (read ? 'received' : 'unconfirmed')
    : ['sending', 'reading', 'receiving', 'asking', 'committing'].includes(state) ? 'transferring'
    : state === 'failed' && data.reason ? 'rejected' : state
  const result = operationText({ ...data, outcome, code: data.reason }, read)
  return [result.message, data.operation_id && copy.reference.replace('{id}', String(data.operation_id))].filter(Boolean).join(' · ')
}
