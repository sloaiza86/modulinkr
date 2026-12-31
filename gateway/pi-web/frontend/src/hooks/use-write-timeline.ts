import { useGatewayResource } from './use-gateway-resource'
import { gatewayRequest } from '../lib/workspace-api'
import { collectWrites, writePath, type WritePage } from '../lib/write-history'
import type { ViewPeriod } from '../review/history-model'

function loadTimeline(path: string, signal: AbortSignal) {
  return collectWrites(path, page => gatewayRequest<WritePage>(page, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]),
  }))
}

export function useWriteTimeline(period: ViewPeriod, selected: readonly string[]) {
  return useGatewayResource(selected.length ? writePath(period, null, 500, selected) : null, 0, loadTimeline)
}
