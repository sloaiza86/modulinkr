import assert from 'node:assert/strict'
import { test } from 'node:test'
import { bacnetDraft, bacnetRequest } from '../src/review/bacnet-model.ts'

const points = [
  {key: 'temperature', direction: 'read', state: 'available', selected: true},
  {key: 'temperature-before-edit', direction: 'read', state: 'changed', selected: true},
  {key: 'unavailable-reading', direction: 'read', state: 'unavailable', selected: true},
  {key: 'setpoint', direction: 'write', state: 'available', selected: false},
]
const snapshot = {
  revision: 4, points,
  settings: {enabled: false, name: 'ModuLinkr Gateway', instance: null, udp_port: 47808, restrict_write_peers: true, write_peers: []},
}

test('publishes only selected points with a current eligible definition', () => {
  const draft = bacnetDraft(snapshot)
  assert.deepEqual(draft.selected, ['temperature'])
  const submitted = bacnetRequest({...draft, selected: points.slice(0, 3).map(point => point.key)}, 4, points)
  assert.deepEqual(submitted.body.selected, ['temperature'])
  assert.equal(submitted.body.revision, 4)
})

test('allows preparing a write while disabled but requires a peer when exposing it', () => {
  const draft = {...bacnetDraft(snapshot), instance: '42', selected: ['setpoint']}
  assert.deepEqual(bacnetRequest(draft, 4, points).body.selected, ['setpoint'])
  assert.deepEqual(bacnetRequest({...draft, enabled: true}, 4, points), {error: 'peersRequired'})
  const enabled = bacnetRequest({...draft, enabled: true, write_peers: '192.168.4.2, 192.168.4.3\n192.168.4.2'}, 4, points)
  assert.deepEqual(enabled.body.settings.write_peers, ['192.168.4.2', '192.168.4.3'])
  assert.equal(enabled.body.settings.restrict_write_peers, true)
  const unrestricted = bacnetRequest({...draft, enabled: true, restrict_write_peers: false}, 4, points)
  assert.equal(unrestricted.body.settings.restrict_write_peers, false)
  assert.deepEqual(unrestricted.body.settings.write_peers, [])
  assert.equal(enabled.body.settings.instance, 42)
})

test('enforces the BACnet instance, UDP port and IPv4 address limits', () => {
  const draft = bacnetDraft(snapshot)
  assert.deepEqual(bacnetRequest({...draft, enabled: true}, 4, points), {error: 'instance'})
  assert.deepEqual(bacnetRequest({...draft, instance: '4194303'}, 4, points), {error: 'instance'})
  assert.deepEqual(bacnetRequest({...draft, udp_port: '80'}, 4, points), {error: 'udp_port'})
  assert.deepEqual(bacnetRequest({...draft, write_peers: '192.168.4.300'}, 4, points), {error: 'write_peers'})
  const peers = Array.from({length: 17}, (_, index) => '192.168.4.' + (index + 1))
  assert.deepEqual(bacnetRequest({...draft, write_peers: peers.join(', ')}, 4, points), {error: 'write_peers'})
})

test('distinguishes automatic BACnet interfaces from a valid manual selection', () => {
  const draft = bacnetDraft(snapshot)
  assert.equal(draft.interfaces, null)
  assert.equal(bacnetRequest(draft, 4, points).body.settings.interfaces, null)
  const manual = bacnetDraft({...snapshot, settings: {...snapshot.settings, interfaces: ['wlan0', 'eth0']}})
  assert.deepEqual(manual.interfaces, ['eth0', 'wlan0'])
  assert.deepEqual(bacnetRequest(manual, 4, points).body.settings.interfaces, ['eth0', 'wlan0'])
  for (const interfaces of [[], ['lo'], ['eth0', 'eth0'], ['invalid interface']]) {
    assert.deepEqual(bacnetRequest({...draft, interfaces}, 4, points), {error: 'interfaces'})
  }
})
