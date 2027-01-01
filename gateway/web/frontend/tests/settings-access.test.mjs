import assert from 'node:assert/strict'
import test from 'node:test'
import { settingsAccess, networkPageAvailable } from '../src/review/settings-access.ts'
import copy from '../src/review/admin-copy.es.json' with { type: 'json' }
import { integrationPages } from '../src/review/integration-model.ts'

const pages = [...copy.pages, ...integrationPages].map(page => page.id)
const account = ['account', 'ai', 'appearance', 'about']
const viewerGrants = ['readings.view', 'diagnostics.view', 'alarms.view', 'data.export',
  'integrations.bacnet.view', 'integrations.mqtt.view', 'integrations.mcp.view', 'integrations.database.view']
const monitoring = ['updates', 'system', 'logs', 'diagnostic', 'quarantine', 'alarms', 'bacnet', 'external-mqtt', 'external-mcp', 'external-database']
const adminOnly = ['smtp', 'users']
const profile = (...permissions) => settingsAccess({canManage: false, permissions})
const visible = access => pages.filter(access.canOpen).sort()

test('solo aparecen los adaptadores presentes, también sin enlace y nunca si los gestiona el anfitrión', () => {
  for (const kind of ['wifi', 'ethernet']) {
    for (const connected of [false, true]) {
      const snapshot = { interfaces: [{kind, connected}] }
      assert.equal(networkPageAvailable(kind, snapshot), true)
      assert.equal(networkPageAvailable(kind === 'wifi' ? 'ethernet' : 'wifi', snapshot), false)
      assert.equal(networkPageAvailable(kind, {...snapshot, management: 'host'}), false)
      assert.equal(networkPageAvailable(kind, null), false)
      assert.equal(networkPageAvailable('timezone', snapshot), true)
    }
  }
})

test('a pending identity and a manual-only account cannot see privileged settings', () => {
  assert.deepEqual(visible(settingsAccess(null)), account.toSorted())
  assert.deepEqual(visible(profile()), account.toSorted())
  assert.equal(profile().canOpen('unknown'), false)
})

test('viewer and operator inherit only their permitted settings and maintenance actions', () => {
  const viewer = profile(...viewerGrants)
  assert.deepEqual(visible(viewer), [...account, ...monitoring].sort())
  const operator = profile(...viewerGrants, 'controls.write', 'notifications.confirm', 'nodes.restart')
  assert.deepEqual(visible(operator), [...account, ...monitoring, 'maintenance'].sort())
  assert.equal(operator.nodeMaintenance, true)
  assert.equal(operator.gatewayMaintenance, false)
  assert.equal(operator.allowed('data.manage'), false)
  const data = profile('readings.view', 'data.manage')
  assert.equal(data.canOpen('maintenance'), true)
  assert.equal(data.allowed('nodes.restart'), false)
  assert.equal(data.gatewayMaintenance, false)
})

test('grants are independent of role names and never imply administrator access', () => {
  const access = profile(...viewerGrants, 'backups.create', 'gateway.configure', 'gateway.restart', 'firmware.install',
    'nodes.configure', 'lora.configure', 'users.manage')
  for (const id of pages) assert.equal(access.canOpen(id), !adminOnly.includes(id), id)
  assert.equal(access.nodeMaintenance, false)
  assert.equal(access.gatewayMaintenance, true)
  assert.equal(profile('gateway.configure').canOpen('firmware'), false)
  assert.equal(profile('firmware.install').canOpen('radio'), false)
  assert.equal(profile('nodes.configure').canOpen('mesh'), true)
  assert.equal(profile('nodes.configure').allowed('lora.configure'), false)
  assert.equal(profile('lora.configure').canOpen('mesh'), false)
  assert.equal(profile('nodes.configure').canOpen('nodes'), false)
})

test('all catalogued pages are available to managers and in the offline preview', () => {
  assert.deepEqual(visible(settingsAccess({canManage:true, permissions:[]})), pages.toSorted())
  assert.deepEqual(visible(settingsAccess(null, false)), pages.toSorted())
})
