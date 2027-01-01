import { liveNetwork, unobservedNetwork } from '../../src/lib/network-api.ts'
import { observationUnavailable } from '../../src/lib/network-status.ts'

type Row = Record<string, unknown>
type Snapshot = { state: Row & { nodes: Row[]; generated_at: number }; catalogs: Row[]; latest: { nodes: Row[] } }
export type IconScenario = { id: string; label: string; group: string; payload: Snapshot; queryFailure?: boolean }
export type IconReport = { id: string; label: string; payload: Snapshot }
export type IconReview = { scenarios: IconScenario[]; reports: IconReport[] }

export function isIconReview(hostname: string, search: string) {
  return ['localhost', '127.0.0.1', '[::1]'].includes(hostname) && new URLSearchParams(search).get('scenario') === 'icon-states'
}

export function canReviewModbus(snapshot: Snapshot, origin: number) {
  return !observationUnavailable(snapshot.state) && snapshot.state.nodes.some((node) => node.origin === origin && node.delivery_online === true)
}

export function reviewNetwork(scenario: IconScenario, reports: IconReport[], selections: Record<number, string>, noData: string) {
  const snapshot = structuredClone(scenario.payload)
  for (const [id, selection] of Object.entries(selections)) {
    const origin = Number(id), report = reports.find((entry) => entry.id === selection)
    if (!report || scenario.queryFailure || !canReviewModbus(snapshot, origin)) continue
    const source = report.payload, delta = snapshot.state.generated_at - source.state.generated_at
    snapshot.latest.nodes = snapshot.latest.nodes.filter((node) => node.origin !== origin)
    const sample = source.latest.nodes.find((node) => node.origin === origin)
    if (sample) {
      const shifted = { ...sample }
      for (const field of ['captured_ts', 't_last']) if (typeof shifted[field] === 'number' && shifted[field] > 0) shifted[field] += delta
      snapshot.latest.nodes.push(shifted)
    }
    const catalog = source.catalogs.find((node) => node.origin === origin)
    snapshot.catalogs = snapshot.catalogs.filter((node) => node.origin !== origin)
    if (catalog) snapshot.catalogs.push(catalog)
  }
  const network = liveNetwork(snapshot, null, [], null, noData)
  return scenario.queryFailure ? unobservedNetwork(network, network.generatedAt) : network
}
