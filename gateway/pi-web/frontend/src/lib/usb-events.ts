import { operationUuid } from './operation-uuid.ts'
import { gatewayPost } from './workspace-api.ts'
import type { Data } from './settings-api.ts'

export async function usbEvent(code: string, identity: Data | null, data: Data, requestId = operationUuid()) {
  const uid = typeof identity?.device_uid === 'string' && /^[0-9a-f]{12}$/.test(identity.device_uid) ? identity.device_uid : null
  const candidate = Number(identity?.id ?? identity?.node_id)
  const origin = uid && Number.isInteger(candidate) && candidate > 0 && candidate < 255 ? candidate : 255
  let issue: unknown
  for (let attempt = 0; attempt < 3; attempt++) {
    try { return await gatewayPost('/api/logs/usb', { request_id: requestId, code, origin, device_uid: uid, data }, { 'X-Modulinkr-Events': '1' }) }
    catch (reason) { issue = reason }
  }
  throw issue
}
